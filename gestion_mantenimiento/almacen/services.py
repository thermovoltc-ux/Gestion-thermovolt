from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from gestion_mantenimiento.Gestion_ot.models import Material, MaterialOT, OrdenTrabajo
from gestion_mantenimiento.Gestion_ot.pricing import precio_venta_desde_costo

from .models import (
    Bodega,
    CategoriaProducto,
    ConteoFisico,
    DetalleConteoFisico,
    DetalleRecepcionCompra,
    DetalleTransferenciaBodega,
    HerramientaUnidad,
    HistorialHerramienta,
    MovimientoInventario,
    Producto,
    RecepcionCompra,
    TransferenciaBodega,
)


def _decimal(value, field_name):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({field_name: 'Ingresa un valor decimal válido.'})
    if not result.is_finite():
        raise ValidationError({field_name: 'El valor debe ser un número finito.'})
    return result


def _producto_id(detalle):
    value = detalle.get('producto')
    return getattr(value, 'pk', value)


def _normalizar_detalles(detalles, requiere_costo=True):
    lineas = list(detalles)
    if not lineas:
        raise ValidationError('Agrega al menos un producto.')

    normalizadas = []
    for linea in lineas:
        producto_id = _producto_id(linea)
        cantidad = _decimal(linea.get('cantidad'), 'cantidad')
        costo = (
            _decimal(linea.get('costo_unitario'), 'costo_unitario')
            if requiere_costo
            else None
        )
        if cantidad <= 0:
            raise ValidationError({'cantidad': 'La cantidad debe ser mayor que cero.'})
        if costo is not None and costo < 0:
            raise ValidationError({
                'costo_unitario': 'El costo unitario no puede ser negativo.',
            })
        normalizadas.append({
            'producto_id': producto_id,
            'cantidad': cantidad,
            'costo_unitario': costo,
        })

    producto_ids = sorted({linea['producto_id'] for linea in normalizadas})
    productos = {
        producto.pk: producto
        for producto in Producto.objects.select_for_update().filter(
            pk__in=producto_ids,
        ).order_by('pk')
    }
    if len(productos) != len(producto_ids):
        raise ValidationError('Uno o más productos ya no existen.')

    for linea in normalizadas:
        linea['producto'] = productos[linea['producto_id']]
    return normalizadas


def _bodega_bloqueada(bodega):
    bodega_id = getattr(bodega, 'pk', bodega)
    if bodega_id is None:
        raise ValidationError('Debe seleccionarse una bodega.')
    return Bodega.objects.select_for_update().get(pk=bodega_id)


@transaction.atomic
def sincronizar_material_desde_producto(producto, actualizar_precios=False):
    producto_id = getattr(producto, 'pk', producto)
    producto = Producto.objects.select_for_update(of=('self',)).select_related(
        'material_asociado',
    ).get(pk=producto_id)
    if producto.tipo_producto != Producto.REPUESTO:
        return None

    costo_base = producto.costo_promedio_actual
    material = producto.material_asociado
    if material is None:
        material = Material.objects.select_for_update().filter(
            categoria='repuestos',
            nombre__iexact=producto.nombre,
            producto_almacen__isnull=True,
        ).order_by('pk').first()
        if material is None:
            material = Material(
                categoria='repuestos',
                nombre=producto.nombre,
                costo_base=costo_base,
                precio_venta_sugerido=precio_venta_desde_costo(
                    costo_base,
                    'repuestos',
                ),
            )
            material.save()

        producto.material_asociado = material
        producto.save(update_fields=['material_asociado'])

    material.costo_base = costo_base
    update_fields = ['costo_base']
    if actualizar_precios:
        material.precio_venta_sugerido = precio_venta_desde_costo(
            costo_base,
            material.categoria,
        )
        update_fields.append('precio_venta_sugerido')
    material.save(update_fields=update_fields)
    return material


@transaction.atomic
def asegurar_producto_desde_material(material):
    material_id = getattr(material, 'pk', material)
    material = Material.objects.select_for_update().get(pk=material_id)

    producto = Producto.objects.select_for_update().filter(
        material_asociado_id=material.pk,
    ).first()
    if producto:
        return producto

    categoria, _ = CategoriaProducto.objects.get_or_create(
        nombre='Repuestos',
        defaults={
            'descripcion': 'Productos importados del catálogo de materiales.',
        },
    )
    categoria = CategoriaProducto.objects.select_for_update().get(pk=categoria.pk)

    producto = Producto.objects.select_for_update().filter(
        tipo_producto=Producto.REPUESTO,
        material_asociado__isnull=True,
        nombre__iexact=material.nombre,
    ).order_by('pk').first()
    if producto:
        producto.material_asociado = material
        producto.save(update_fields=['material_asociado'])
        return producto

    codigo = (material.codigo or '').strip()
    if not codigo or Producto.objects.filter(codigo=codigo).exists():
        codigo = ''

    return Producto.objects.create(
        codigo=codigo,
        nombre=material.nombre,
        tipo_producto=Producto.REPUESTO,
        material_asociado=material,
        categoria=categoria,
        unidad_medida='Unidad',
        activo=True,
    )


@transaction.atomic
def asegurar_maletin_tecnico(tecnico_user):
    user_id = getattr(tecnico_user, 'pk', tecnico_user)
    user = get_user_model().objects.select_for_update().get(pk=user_id)
    maletin = Bodega.objects.select_for_update().filter(
        tipo=Bodega.MALETIN_TECNICO,
        responsable=user,
        activa=True,
    ).first()
    if maletin:
        return maletin

    nombre = user.get_full_name().strip() or user.get_username()
    try:
        with transaction.atomic():
            return Bodega.objects.create(
                nombre=f'Maletín / Vehículo — {nombre}',
                tipo=Bodega.MALETIN_TECNICO,
                responsable=user,
            )
    except IntegrityError:
        return Bodega.objects.select_for_update().get(
            tipo=Bodega.MALETIN_TECNICO,
            responsable=user,
            activa=True,
        )


@transaction.atomic
def procesar_recepcion_compra(
    *,
    bodega_destino,
    detalles,
    usuario,
    proveedor=None,
    numero_factura='',
    fecha_compra=None,
    archivo_soporte=None,
    es_compra_campo=False,
    orden_trabajo=None,
    observaciones='',
):
    lineas = _normalizar_detalles(detalles)
    bodega = _bodega_bloqueada(bodega_destino)
    if not bodega.activa:
        raise ValidationError('No se puede recibir inventario en una bodega inactiva.')

    recepcion = RecepcionCompra.objects.create(
        proveedor=proveedor,
        bodega_destino=bodega,
        numero_factura=numero_factura,
        fecha_compra=fecha_compra or timezone.localdate(),
        archivo_soporte=archivo_soporte,
        es_compra_campo=es_compra_campo,
        orden_trabajo=orden_trabajo,
        observaciones=observaciones,
        registrado_por=usuario,
    )
    origen = (
        MovimientoInventario.COMPRA_CAMPO
        if es_compra_campo
        else MovimientoInventario.COMPRA
    )
    for linea in lineas:
        DetalleRecepcionCompra.objects.create(
            recepcion=recepcion,
            producto=linea['producto'],
            cantidad=linea['cantidad'],
            costo_unitario=linea['costo_unitario'],
        )
        MovimientoInventario.objects.create(
            producto=linea['producto'],
            bodega=bodega,
            tipo=MovimientoInventario.ENTRADA,
            origen_operacion=origen,
            cantidad=linea['cantidad'],
            costo_unitario=linea['costo_unitario'],
            usuario=usuario,
            proveedor=proveedor,
            orden_trabajo=orden_trabajo,
            recepcion=recepcion,
            documento_referencia=numero_factura,
            observaciones=observaciones,
        )

    for producto in {linea['producto'].pk: linea['producto'] for linea in lineas}.values():
        sincronizar_material_desde_producto(
            producto,
            actualizar_precios=True,
        )
    return recepcion


@transaction.atomic
def procesar_transferencia_bodega(
    *,
    bodega_origen,
    bodega_destino,
    detalles,
    usuario,
    responsable_recibe=None,
    observaciones='',
):
    lineas = _normalizar_detalles(detalles, requiere_costo=False)
    origen_id = getattr(bodega_origen, 'pk', bodega_origen)
    destino_id = getattr(bodega_destino, 'pk', bodega_destino)
    bodegas = {
        bodega.pk: bodega
        for bodega in Bodega.objects.select_for_update().filter(
            pk__in=sorted({origen_id, destino_id}),
        ).order_by('pk')
    }
    if len(bodegas) != len({origen_id, destino_id}):
        raise ValidationError('Una o ambas bodegas no existen.')
    origen = bodegas[origen_id]
    destino = bodegas[destino_id]
    if not origen.activa or not destino.activa:
        raise ValidationError('Las bodegas de la transferencia deben estar activas.')

    transferencia = TransferenciaBodega(
        bodega_origen=origen,
        bodega_destino=destino,
        responsable_recibe=responsable_recibe,
        observaciones=observaciones,
        registrado_por=usuario,
    )
    transferencia.full_clean()
    transferencia.save()

    cantidades_por_producto = {}
    for linea in lineas:
        producto = linea['producto']
        cantidades_por_producto[producto.pk] = (
            cantidades_por_producto.get(producto.pk, Decimal('0'))
            + linea['cantidad']
        )
    for producto_id, cantidad_total in cantidades_por_producto.items():
        producto = next(
            linea['producto']
            for linea in lineas
            if linea['producto'].pk == producto_id
        )
        disponible = producto.stock_en_bodega(origen)
        if disponible < cantidad_total:
            raise ValidationError(
                f'Stock insuficiente de {producto} en {origen}. '
                f'Disponible: {disponible} {producto.unidad_medida}.',
            )

    costos = {
        producto_id: next(
            linea['producto'].costo_promedio_actual
            for linea in lineas
            if linea['producto'].pk == producto_id
        )
        for producto_id in cantidades_por_producto
    }
    for linea in lineas:
        producto = linea['producto']
        costo = costos[producto.pk]
        DetalleTransferenciaBodega.objects.create(
            transferencia=transferencia,
            producto=producto,
            cantidad=linea['cantidad'],
            costo_unitario_aplicado=costo,
        )
        for bodega, tipo in (
            (origen, MovimientoInventario.SALIDA),
            (destino, MovimientoInventario.ENTRADA),
        ):
            MovimientoInventario.objects.create(
                producto=producto,
                bodega=bodega,
                tipo=tipo,
                origen_operacion=MovimientoInventario.TRANSFERENCIA,
                cantidad=linea['cantidad'],
                costo_unitario=costo,
                usuario=usuario,
                transferencia=transferencia,
                documento_referencia=transferencia.consecutivo,
                observaciones=observaciones,
            )
    return transferencia


@transaction.atomic
def aplicar_conteo_fisico(conteo, usuario):
    conteo_id = getattr(conteo, 'pk', conteo)
    conteo = ConteoFisico.objects.select_for_update().get(pk=conteo_id)
    if conteo.estado != ConteoFisico.BORRADOR:
        raise ValidationError('Solo se pueden aplicar conteos en estado borrador.')

    detalles = list(
        DetalleConteoFisico.objects.select_for_update().filter(
            conteo=conteo,
        ).order_by('producto_id', 'pk')
    )
    if not detalles:
        raise ValidationError('El conteo no tiene productos para aplicar.')
    if any(not detalle.contado for detalle in detalles):
        raise ValidationError(
            'Completa el conteo físico de todos los productos antes de aplicarlo.',
        )

    productos = {
        producto.pk: producto
        for producto in Producto.objects.select_for_update().filter(
            pk__in=sorted({detalle.producto_id for detalle in detalles}),
        ).order_by('pk')
    }
    for detalle in detalles:
        producto = productos[detalle.producto_id]
        if detalle.stock_fisico < 0:
            raise ValidationError({
                'stock_fisico': 'El conteo físico no puede ser negativo.',
            })

        stock_sistema = producto.stock_en_bodega(conteo.bodega)
        diferencia = detalle.stock_fisico - stock_sistema
        costo = producto.costo_promedio_actual
        detalle.stock_sistema = stock_sistema
        detalle.diferencia = diferencia
        detalle.costo_unitario = costo
        detalle.save(update_fields=[
            'stock_sistema',
            'diferencia',
            'costo_unitario',
        ])

        if diferencia:
            MovimientoInventario.objects.create(
                producto=producto,
                bodega=conteo.bodega,
                tipo=MovimientoInventario.AJUSTE,
                origen_operacion=MovimientoInventario.CONTEO_FISICO,
                cantidad=diferencia,
                costo_unitario=costo,
                usuario=usuario,
                conteo_fisico=conteo,
                documento_referencia=conteo.consecutivo,
                observaciones=conteo.motivo,
            )

    conteo.estado = ConteoFisico.APLICADO
    conteo.aplicado_por = usuario
    conteo.aplicado_en = timezone.now()
    conteo.save(update_fields=['estado', 'aplicado_por', 'aplicado_en'])
    return conteo


@transaction.atomic
def asignar_herramienta_servicio(
    herramienta,
    tecnico,
    usuario,
    modalidad_entrega=None,
    orden_trabajo=None,
    fecha_compromiso_devolucion=None,
    condicion_entrega=None,
    observaciones='',
):
    herramienta_id = getattr(herramienta, 'pk', herramienta)
    tecnico_id = getattr(tecnico, 'pk', tecnico)
    herramienta = HerramientaUnidad.objects.select_for_update().get(
        pk=herramienta_id,
    )
    tecnico = get_user_model().objects.get(pk=tecnico_id)
    if herramienta.estado != HerramientaUnidad.DISPONIBLE:
        raise ValidationError('La herramienta no está disponible para asignación.')
    if not tecnico.is_active:
        raise ValidationError('No se puede asignar la herramienta a un usuario inactivo.')

    modalidad = modalidad_entrega or herramienta.modalidad_uso
    condicion = condicion_entrega or herramienta.condicion_fisica
    if modalidad not in dict(HerramientaUnidad.MODALIDAD_CHOICES):
        raise ValidationError({'modalidad_entrega': 'La modalidad no es válida.'})
    if condicion not in dict(HerramientaUnidad.CONDICION_CHOICES):
        raise ValidationError({'condicion_entrega': 'La condición de entrega no es válida.'})

    ahora = timezone.now()
    herramienta.estado = HerramientaUnidad.ASIGNADA
    herramienta.tecnico_asignado = tecnico
    herramienta.fecha_asignacion = ahora
    herramienta.modalidad_uso = modalidad
    herramienta.condicion_fisica = condicion
    herramienta.orden_trabajo_activa = orden_trabajo
    herramienta.fecha_compromiso_devolucion = fecha_compromiso_devolucion
    herramienta.ultimo_tecnico = tecnico
    herramienta.fecha_ultimo_uso = ahora
    herramienta.save(update_fields=[
        'estado',
        'tecnico_asignado',
        'fecha_asignacion',
        'modalidad_uso',
        'condicion_fisica',
        'orden_trabajo_activa',
        'fecha_compromiso_devolucion',
        'ultimo_tecnico',
        'fecha_ultimo_uso',
    ])
    historial = HistorialHerramienta.objects.create(
        herramienta=herramienta,
        tecnico=tecnico,
        observaciones=observaciones,
        modalidad_entrega=modalidad,
        orden_trabajo=orden_trabajo,
        fecha_compromiso_devolucion=fecha_compromiso_devolucion,
        condicion_entrega=condicion,
        entregado_por=usuario,
    )
    return herramienta, historial


@transaction.atomic
def devolver_herramienta_servicio(
    herramienta,
    usuario,
    condicion_devolucion=None,
    bodega_destino=None,
    enviar_a_reparacion=False,
    observaciones='',
):
    herramienta_id = getattr(herramienta, 'pk', herramienta)
    herramienta = HerramientaUnidad.objects.select_for_update().get(
        pk=herramienta_id,
    )
    if herramienta.estado != HerramientaUnidad.ASIGNADA:
        raise ValidationError('La herramienta no tiene una asignación activa.')

    historial = HistorialHerramienta.objects.select_for_update().filter(
        herramienta=herramienta,
        fecha_devolucion__isnull=True,
    ).order_by('-fecha_asignacion', '-pk').first()
    if historial is None:
        raise ValidationError('No se encontró el historial activo de la herramienta.')

    if (
        condicion_devolucion
        and condicion_devolucion not in dict(HerramientaUnidad.CONDICION_CHOICES)
    ):
        raise ValidationError({'condicion_devolucion': 'La condición de devolución no es válida.'})

    ahora = timezone.now()
    if bodega_destino is not None:
        bodega_destino = _bodega_bloqueada(bodega_destino)
        if not bodega_destino.activa:
            raise ValidationError('La bodega de destino no está activa.')

    historial.fecha_devolucion = ahora
    historial.recibido_por = usuario
    if condicion_devolucion:
        historial.condicion_devolucion = condicion_devolucion
        herramienta.condicion_fisica = condicion_devolucion
    elif enviar_a_reparacion:
        herramienta.condicion_fisica = HerramientaUnidad.REQUIERE_MANTENIMIENTO
    if observaciones:
        historial.observaciones = '\n'.join(filter(
            None,
            [historial.observaciones, f'Devolución: {observaciones}'],
        ))
    historial.save(update_fields=[
        'fecha_devolucion',
        'recibido_por',
        'condicion_devolucion',
        'observaciones',
    ])
    herramienta.estado = (
        HerramientaUnidad.EN_REPARACION
        if enviar_a_reparacion
        else HerramientaUnidad.DISPONIBLE
    )
    herramienta.tecnico_asignado = None
    herramienta.fecha_asignacion = None
    herramienta.orden_trabajo_activa = None
    herramienta.fecha_compromiso_devolucion = None
    herramienta.ultimo_tecnico = historial.tecnico
    herramienta.fecha_ultimo_uso = ahora
    if bodega_destino is not None:
        herramienta.bodega = bodega_destino
    herramienta.save(update_fields=[
        'estado',
        'tecnico_asignado',
        'fecha_asignacion',
        'orden_trabajo_activa',
        'fecha_compromiso_devolucion',
        'condicion_fisica',
        'ultimo_tecnico',
        'fecha_ultimo_uso',
        'bodega',
    ])
    return herramienta, historial


@transaction.atomic
def cambiar_estado_mantenimiento_herramienta(
    herramienta,
    estado,
    usuario,
    condicion_fisica=None,
    observaciones='',
):
    estados_permitidos = {
        HerramientaUnidad.DISPONIBLE,
        HerramientaUnidad.EN_REPARACION,
        HerramientaUnidad.BAJA,
    }
    if estado not in estados_permitidos:
        raise ValidationError({'estado': 'El estado de mantenimiento no es válido.'})
    if (
        condicion_fisica
        and condicion_fisica not in dict(HerramientaUnidad.CONDICION_CHOICES)
    ):
        raise ValidationError({'condicion_fisica': 'La condición física no es válida.'})

    herramienta_id = getattr(herramienta, 'pk', herramienta)
    herramienta = HerramientaUnidad.objects.select_for_update().get(
        pk=herramienta_id,
    )
    historial = None
    if herramienta.estado == HerramientaUnidad.ASIGNADA:
        historial = HistorialHerramienta.objects.select_for_update().filter(
            herramienta=herramienta,
            fecha_devolucion__isnull=True,
        ).order_by('-fecha_asignacion', '-pk').first()
        if historial is None:
            raise ValidationError('No se encontró el historial activo de la herramienta.')
        historial.fecha_devolucion = timezone.now()
        historial.recibido_por = usuario
        historial.condicion_devolucion = (
            condicion_fisica or HerramientaUnidad.REQUIERE_MANTENIMIENTO
        )
        if observaciones:
            historial.observaciones = '\n'.join(filter(
                None,
                [historial.observaciones, f'Mantenimiento: {observaciones}'],
            ))
        historial.save(update_fields=[
            'fecha_devolucion',
            'recibido_por',
            'condicion_devolucion',
            'observaciones',
        ])
        herramienta.tecnico_asignado = None
        herramienta.fecha_asignacion = None
        herramienta.orden_trabajo_activa = None
        herramienta.fecha_compromiso_devolucion = None

    herramienta.estado = estado
    if condicion_fisica:
        herramienta.condicion_fisica = condicion_fisica
    elif estado == HerramientaUnidad.EN_REPARACION:
        herramienta.condicion_fisica = HerramientaUnidad.REQUIERE_MANTENIMIENTO
    elif estado == HerramientaUnidad.BAJA:
        herramienta.condicion_fisica = HerramientaUnidad.DANADA
    herramienta.save(update_fields=[
        'estado',
        'condicion_fisica',
        'tecnico_asignado',
        'fecha_asignacion',
        'orden_trabajo_activa',
        'fecha_compromiso_devolucion',
    ])

    if historial is None:
        historial = HistorialHerramienta.objects.select_for_update().filter(
            herramienta=herramienta,
        ).order_by('-fecha_asignacion', '-pk').first()
        if historial and observaciones:
            historial.observaciones = '\n'.join(filter(
                None,
                [historial.observaciones, f'Estado {estado}: {observaciones}'],
            ))
            historial.save(update_fields=['observaciones'])
    return herramienta


@transaction.atomic
def registrar_compra_rapida_campo_ot(
    *,
    orden_trabajo,
    producto,
    cantidad,
    costo_unitario,
    usuario,
    bodega=None,
    proveedor=None,
    numero_factura='',
    archivo_soporte=None,
    observaciones='',
    aplicar_margen=True,
):
    cantidad = _decimal(cantidad, 'cantidad')
    costo_unitario = _decimal(costo_unitario, 'costo_unitario')
    if cantidad <= 0:
        raise ValidationError({'cantidad': 'La cantidad debe ser mayor que cero.'})
    if cantidad.quantize(Decimal('0.01')) != cantidad:
        raise ValidationError({
            'cantidad': 'La cantidad debe tener como máximo dos decimales para la línea de OT.',
        })
    if costo_unitario < 0:
        raise ValidationError({
            'costo_unitario': 'El costo unitario no puede ser negativo.',
        })

    ot_id = getattr(orden_trabajo, 'pk', orden_trabajo)
    ot = OrdenTrabajo.objects.select_for_update().get(pk=ot_id)
    producto_id = getattr(producto, 'pk', producto)
    producto = Producto.objects.select_for_update().get(pk=producto_id)
    if producto.tipo_producto != Producto.REPUESTO:
        raise ValidationError('La compra rápida de campo requiere un producto tipo repuesto.')

    if bodega is None:
        tecnico = get_user_model().objects.filter(
            username=ot.tecnico_asignado,
        ).first()
        bodega = (
            asegurar_maletin_tecnico(tecnico)
            if tecnico is not None
            else Bodega.obtener_principal()
        )
    else:
        bodega = _bodega_bloqueada(bodega)
    if not bodega.activa:
        raise ValidationError('No se puede registrar una compra en una bodega inactiva.')

    recepcion = RecepcionCompra.objects.create(
        proveedor=proveedor,
        bodega_destino=bodega,
        numero_factura=numero_factura or '',
        archivo_soporte=archivo_soporte,
        es_compra_campo=True,
        orden_trabajo=ot,
        observaciones=observaciones or '',
        registrado_por=usuario,
    )
    DetalleRecepcionCompra.objects.create(
        recepcion=recepcion,
        producto=producto,
        cantidad=cantidad,
        costo_unitario=costo_unitario,
    )
    MovimientoInventario.objects.create(
        producto=producto,
        bodega=bodega,
        tipo=MovimientoInventario.ENTRADA,
        origen_operacion=MovimientoInventario.COMPRA_CAMPO,
        cantidad=cantidad,
        costo_unitario=costo_unitario,
        usuario=usuario,
        proveedor=proveedor,
        orden_trabajo=ot,
        recepcion=recepcion,
        documento_referencia=numero_factura or '',
        observaciones=observaciones or '',
    )

    material = sincronizar_material_desde_producto(
        producto,
        actualizar_precios=True,
    )
    if material is None:
        raise ValidationError('No se pudo asociar el producto con el catálogo de materiales.')

    material_ot = MaterialOT.objects.create(
        orden_trabajo=ot,
        material=material,
        producto_almacen=producto,
        bodega_origen=bodega,
        cantidad=cantidad,
        costo_real=costo_unitario,
        foto_factura=(
            recepcion.archivo_soporte.name
            if recepcion.archivo_soporte
            else ''
        ),
        precio_venta_aplicado=(
            precio_venta_desde_costo(costo_unitario, material.categoria)
            if aplicar_margen
            else costo_unitario
        ),
        observaciones=observaciones or '',
    )
    costo_salida = producto.costo_promedio_actual
    MovimientoInventario.objects.create(
        producto=producto,
        bodega=bodega,
        tipo=MovimientoInventario.SALIDA,
        origen_operacion=MovimientoInventario.CONSUMO_OT,
        cantidad=cantidad,
        costo_unitario=costo_salida,
        usuario=usuario,
        proveedor=proveedor,
        orden_trabajo=ot,
        recepcion=recepcion,
        documento_referencia=f'OT-{ot.pk}',
        observaciones=f'Compra de campo asignada a MaterialOT #{material_ot.pk}.',
    )
    return material_ot, recepcion
