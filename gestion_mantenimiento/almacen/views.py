from io import BytesIO
from decimal import Decimal, ROUND_HALF_UP

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, DecimalField, F, Prefetch, Q, Sum, When
from django.db.models.functions import Coalesce
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST

from .forms import (
    BodegaForm,
    ConteoFisicoForm,
    HerramientaAsignacionForm,
    HerramientaCreacionForm,
    HerramientaDevolucionForm,
    HerramientaEdicionForm,
    HerramientaEstadoForm,
    MovimientoInventarioForm,
    ProductoForm,
    ProductoHerramientaRapidaForm,
    ProductoRapidoForm,
    ProveedorForm,
    RecepcionCompraForm,
    TransferenciaBodegaForm,
)
from .models import (
    Bodega,
    CategoriaProducto,
    ConteoFisico,
    DetalleConteoFisico,
    HerramientaUnidad,
    HistorialHerramienta,
    MovimientoInventario,
    Producto,
    Proveedor,
    RecepcionCompra,
    TransferenciaBodega,
)
from .services import (
    aplicar_conteo_fisico,
    asegurar_maletin_tecnico,
    asignar_herramienta_servicio,
    cambiar_estado_mantenimiento_herramienta,
    devolver_herramienta_servicio,
    procesar_recepcion_compra,
    procesar_transferencia_bodega,
    sincronizar_material_desde_producto,
)
from gestion_mantenimiento.notificaciones.models import Notificacion
from gestion_mantenimiento.notificaciones.utils import notificar_administradores


def _puede_gestionar_catalogo(user):
    return (
        user.is_staff
        or user.is_superuser
        or user.groups.filter(name__in=['Admin', 'Supervisor']).exists()
    )


def _es_cliente_sin_permisos(user):
    return (
        user.groups.filter(name='Cliente').exists()
        and not user.is_staff
        and not user.is_superuser
    )


def _denegar_cliente(request):
    if _es_cliente_sin_permisos(request.user):
        return HttpResponseForbidden('El acceso al módulo de almacén no está permitido.')
    return None


def _denegar_si_no_admin(request):
    if _denegar_cliente(request):
        return HttpResponseForbidden('El acceso al módulo de almacén no está permitido.')
    if not _puede_gestionar_catalogo(request.user):
        return HttpResponseForbidden('No tienes permiso para gestionar el almacén.')
    return None


def _es_peticion_ajax(request):
    return request.headers.get('x-requested-with') == 'XMLHttpRequest'


def _errores_formulario(form):
    return {
        'errors': form.errors.get_json_data(),
    }


def _stock_expression(bodega_id=None, **bodega_filters):
    filtros_bodega = dict(bodega_filters)
    if bodega_id:
        filtros_bodega['movimientos__bodega_id'] = bodega_id
    return Sum(
        Case(
            When(
                movimientos__tipo=MovimientoInventario.ENTRADA,
                **filtros_bodega,
                then=F('movimientos__cantidad'),
            ),
            When(
                movimientos__tipo=MovimientoInventario.SALIDA,
                **filtros_bodega,
                then=-F('movimientos__cantidad'),
            ),
            When(
                movimientos__tipo=MovimientoInventario.AJUSTE,
                **filtros_bodega,
                then=F('movimientos__cantidad'),
            ),
            output_field=DecimalField(max_digits=15, decimal_places=3),
        ),
        output_field=DecimalField(max_digits=15, decimal_places=3),
    )


def _saldo_movimientos_expression():
    return Sum(
        Case(
            When(tipo=MovimientoInventario.ENTRADA, then=F('cantidad')),
            When(tipo=MovimientoInventario.SALIDA, then=-F('cantidad')),
            When(tipo=MovimientoInventario.AJUSTE, then=F('cantidad')),
            output_field=DecimalField(max_digits=15, decimal_places=3),
        ),
        output_field=DecimalField(max_digits=15, decimal_places=3),
    )


def _bodegas_visibles(request):
    bodegas = Bodega.objects.filter(activa=True)
    if (
        request.user.groups.filter(name='Tecnico').exists()
        and not _puede_gestionar_catalogo(request.user)
    ):
        bodegas = bodegas.filter(
            Q(es_principal=True)
            | Q(tipo=Bodega.MALETIN_TECNICO, responsable=request.user),
        )
    return bodegas.order_by('tipo', 'nombre', 'codigo')


def _costos_promedio_por_producto(producto_ids):
    ids = set(producto_ids)
    saldos = {
        producto_id: {'cantidad': Decimal('0'), 'valor': Decimal('0')}
        for producto_id in ids
    }
    movimientos = MovimientoInventario.objects.filter(
        producto_id__in=ids,
    ).order_by('producto_id', 'fecha', 'pk').values_list(
        'producto_id',
        'tipo',
        'cantidad',
        'costo_unitario',
    )
    for producto_id, tipo, cantidad, costo in movimientos:
        saldo = saldos[producto_id]
        if tipo == MovimientoInventario.ENTRADA:
            saldo['valor'] += cantidad * costo
            saldo['cantidad'] += cantidad
        elif tipo == MovimientoInventario.SALIDA:
            costo_salida = (
                saldo['valor'] / saldo['cantidad']
                if saldo['cantidad'] > 0
                else Decimal('0')
            )
            saldo['valor'] -= cantidad * costo_salida
            saldo['cantidad'] -= cantidad
        elif tipo == MovimientoInventario.AJUSTE:
            if cantidad > 0:
                costo_ajuste = costo
                if saldo['cantidad'] > 0 and costo_ajuste == 0:
                    costo_ajuste = saldo['valor'] / saldo['cantidad']
                saldo['valor'] += cantidad * costo_ajuste
            else:
                costo_ajuste = (
                    saldo['valor'] / saldo['cantidad']
                    if saldo['cantidad'] > 0
                    else Decimal('0')
                )
                saldo['valor'] += cantidad * costo_ajuste
            saldo['cantidad'] += cantidad

        if saldo['cantidad'] <= 0:
            saldo['cantidad'] = Decimal('0')
            saldo['valor'] = Decimal('0')

    return {
        producto_id: (
            (saldo['valor'] / saldo['cantidad']).quantize(
                Decimal('0.01'),
                rounding=ROUND_HALF_UP,
            )
            if saldo['cantidad'] > 0
            else Decimal('0.00')
        )
        for producto_id, saldo in saldos.items()
    }


def _items_con_saldo_por_bodega():
    saldos = MovimientoInventario.objects.values(
        'bodega_id',
        'producto_id',
    ).annotate(
        stock=_saldo_movimientos_expression(),
    ).filter(stock__gt=0)
    cantidades = {}
    for saldo in saldos:
        cantidades[saldo['bodega_id']] = cantidades.get(saldo['bodega_id'], 0) + 1
    return cantidades


def _stock_por_bodega_producto():
    return {
        (fila['bodega_id'], fila['producto_id']): fila['stock']
        for fila in MovimientoInventario.objects.values(
            'bodega_id',
            'producto_id',
        ).annotate(
            stock=_saldo_movimientos_expression(),
        )
    }


def _lineas_desde_post(request, incluir_costo):
    productos = request.POST.getlist('producto')
    cantidades = request.POST.getlist('cantidad')
    costos = request.POST.getlist('costo_unitario') if incluir_costo else []
    if not productos or len(productos) != len(cantidades):
        raise ValidationError('Agrega al menos una línea completa de producto.')
    if incluir_costo and len(productos) != len(costos):
        raise ValidationError('Completa el costo unitario de cada producto.')

    detalles = []
    for index, producto_id in enumerate(productos):
        cantidad = cantidades[index].strip()
        costo = costos[index].strip() if incluir_costo else None
        if not producto_id.strip() and not cantidad and (not incluir_costo or not costo):
            continue
        if not producto_id.strip() or not cantidad:
            raise ValidationError(
                f'Completa producto y cantidad en la línea {index + 1}.',
            )
        try:
            producto_id = int(producto_id)
        except ValueError:
            raise ValidationError(f'El producto de la línea {index + 1} no es válido.')
        detalle = {'producto': producto_id, 'cantidad': cantidad}
        if incluir_costo:
            if not costo:
                raise ValidationError(
                    f'Completa el costo unitario de la línea {index + 1}.',
                )
            detalle['costo_unitario'] = costo
        detalles.append(detalle)
    if not detalles:
        raise ValidationError('Agrega al menos un producto.')
    return detalles


@login_required
def lista_productos(request):
    denegado = _denegar_cliente(request)
    if denegado:
        return denegado
    if not (
        request.user.is_staff
        or request.user.is_superuser
        or (
            request.session.get('tipo_cuenta') == 'administrador'
            and not request.user.groups.filter(name='Cliente').exists()
        )
        or request.user.groups.filter(
            name__in=[
                'Admin',
                'Supervisor',
                'Jefe de Área',
                'Jefe de Area',
                'Tecnico',
            ],
        ).exists()
    ):
        return HttpResponseForbidden()

    busqueda = request.GET.get('q', '').strip()
    bodegas = _bodegas_visibles(request)
    bodega_id = request.GET.get('bodega', '').strip()
    bodega = None
    if bodega_id:
        try:
            bodega_id = int(bodega_id)
        except ValueError:
            return HttpResponseBadRequest('El filtro de bodega debe ser un ID numérico.')
        bodega = get_object_or_404(bodegas, pk=bodega_id)

    productos = Producto.objects.select_related(
        'categoria',
        'material_asociado',
    ).filter(activo=True)
    if busqueda:
        productos = productos.filter(
            Q(codigo__icontains=busqueda)
            | Q(nombre__icontains=busqueda)
            | Q(categoria__nombre__icontains=busqueda)
            | Q(marca__icontains=busqueda)
            | Q(modelo_referencia__icontains=busqueda)
            | Q(ubicacion_estante__icontains=busqueda)
            | Q(material_asociado__codigo__icontains=busqueda)
            | Q(material_asociado__nombre__icontains=busqueda)
            | Q(material_asociado__nombre__icontains=busqueda)
        )
    categoria = request.GET.get('categoria', '').strip()
    tipo_producto = request.GET.get('tipo_producto', '').strip()
    estado_stock = request.GET.get('estado_stock', '').strip()
    if categoria:
        try:
            categoria = str(int(categoria))
        except ValueError:
            return HttpResponseBadRequest('El filtro de categoría no es válido.')
        productos = productos.filter(categoria_id=categoria)
    if tipo_producto in dict(Producto.TIPO_PRODUCTO_CHOICES):
        productos = productos.filter(tipo_producto=tipo_producto)
    elif tipo_producto:
        return HttpResponseBadRequest('El filtro de tipo de producto no es válido.')

    productos = productos.annotate(
        stock_actual=Coalesce(
            _stock_expression(bodega.pk if bodega else None),
            Decimal('0'),
            output_field=DecimalField(max_digits=15, decimal_places=3),
        ),
    )
    if estado_stock == 'agotado':
        productos = productos.filter(stock_actual__lte=0)
    elif estado_stock == 'bajo':
        productos = productos.filter(
            stock_actual__gt=0,
            stock_actual__lte=F('stock_minimo'),
            stock_minimo__gt=0,
        )
    elif estado_stock == 'con_stock':
        productos = productos.filter(stock_actual__gt=0)
    elif estado_stock:
        return HttpResponseBadRequest('El filtro de estado de stock no es válido.')

    productos = list(productos.order_by('nombre', 'codigo'))
    costos = _costos_promedio_por_producto(producto.pk for producto in productos)
    for producto in productos:
        producto.costo_promedio_lista = costos[producto.pk]
        producto.valor_total_lista = (
            producto.stock_actual * producto.costo_promedio_lista
        )
    return render(request, 'almacen/lista_productos.html', {
        'productos': productos,
        'busqueda': busqueda,
        'bodegas': bodegas,
        'bodega_seleccionada': bodega.pk if bodega else '',
        'categorias': CategoriaProducto.objects.order_by('nombre'),
        'tipos_producto': Producto.TIPO_PRODUCTO_CHOICES,
        'categoria_seleccionada': categoria,
        'tipo_producto_seleccionado': tipo_producto,
        'estado_stock_seleccionado': estado_stock,
        'puede_editar_catalogo': _puede_gestionar_catalogo(request.user),
    })


@login_required
@require_http_methods(['GET', 'POST'])
def editar_producto(request, producto_id):
    denegado = _denegar_cliente(request)
    if denegado:
        return denegado
    if not _puede_gestionar_catalogo(request.user):
        raise PermissionDenied

    producto = get_object_or_404(Producto, pk=producto_id)
    if request.method == 'POST':
        try:
            with transaction.atomic():
                producto = get_object_or_404(
                    Producto.objects.select_for_update(),
                    pk=producto_id,
                )
                form = ProductoForm(request.POST, instance=producto)
                if form.is_valid():
                    producto = form.save(commit=False)
                    material = form.cleaned_data['material_asociado']
                    producto.material_asociado = material
                    producto.save()
                    if material:
                        material.nombre = form.cleaned_data['nombre_material']
                        material.costo_base = form.cleaned_data['costo_base']
                        material.precio_venta_sugerido = form.cleaned_data[
                            'precio_venta_sugerido'
                        ]
                        material.save(update_fields=[
                            'nombre',
                            'costo_base',
                            'precio_venta_sugerido',
                        ])
                    if producto.tipo_producto == Producto.REPUESTO:
                        material_sincronizado = sincronizar_material_desde_producto(
                            producto,
                        )
                        if (
                            material
                            and producto.stock <= 0
                        ):
                            material_sincronizado.nombre = form.cleaned_data[
                                'nombre_material'
                            ]
                            material_sincronizado.costo_base = form.cleaned_data[
                                'costo_base'
                            ]
                            material_sincronizado.precio_venta_sugerido = (
                                form.cleaned_data['precio_venta_sugerido']
                            )
                            material_sincronizado.save(update_fields=[
                                'nombre',
                                'costo_base',
                                'precio_venta_sugerido',
                            ])
                    messages.success(request, 'Producto y material asociado actualizados.')
                    return redirect('almacen:lista_productos')
        except IntegrityError:
            messages.error(
                request,
                'No se pudo guardar: el código del producto o la asociación del material ya está en uso.',
            )
            return redirect('almacen:editar_producto', producto_id=producto_id)
    else:
        form = ProductoForm(instance=producto)

    return render(request, 'almacen/editar_producto.html', {
        'form': form,
        'producto': producto,
        'titulo': 'Editar producto',
        'texto_boton': 'Guardar cambios',
    })


def _queryset_herramientas(request):
    estado = request.GET.get('estado', '').strip()
    tipo = request.GET.get('tipo', '').strip()
    tipo_producto = request.GET.get('tipo_producto', '').strip()
    tecnico_id = request.GET.get('tecnico', '').strip()
    bodega_id = request.GET.get('bodega', '').strip()
    modalidad = request.GET.get('modalidad', '').strip()
    condicion = request.GET.get('condicion', '').strip()
    vencidas = request.GET.get('vencidas', '').strip()
    q = request.GET.get('q', '').strip()

    estados_permitidos = {choice[0] for choice in HerramientaUnidad.ESTADO_CHOICES}
    if estado and estado not in estados_permitidos:
        raise ValueError('El filtro de estado no es válido.')
    if tipo not in {'', Producto.HERRAMIENTA}:
        raise ValueError('El filtro de tipo de producto no es válido.')
    if tipo_producto not in {'', Producto.HERRAMIENTA}:
        raise ValueError('El filtro de tipo de producto no es válido.')
    if tipo and tipo_producto and tipo != tipo_producto:
        raise ValueError('Los filtros de tipo no coinciden.')
    if modalidad and modalidad not in dict(HerramientaUnidad.MODALIDAD_CHOICES):
        raise ValueError('El filtro de modalidad no es válido.')
    if condicion and condicion not in dict(HerramientaUnidad.CONDICION_CHOICES):
        raise ValueError('El filtro de condición no es válido.')
    if vencidas not in {'', '1'}:
        raise ValueError('El filtro de préstamos vencidos no es válido.')

    herramientas = HerramientaUnidad.objects.select_related(
        'producto',
        'producto__categoria',
        'tecnico_asignado',
        'ultimo_tecnico',
        'bodega',
        'orden_trabajo_activa',
    ).prefetch_related(
        Prefetch(
            'historial',
            queryset=HistorialHerramienta.objects.select_related(
                'tecnico',
                'orden_trabajo',
                'entregado_por',
                'recibido_por',
            ),
        ),
    )
    if estado:
        herramientas = herramientas.filter(estado=estado)
    if tipo or tipo_producto:
        herramientas = herramientas.filter(producto__tipo_producto=Producto.HERRAMIENTA)
    if tecnico_id:
        try:
            tecnico_id = int(tecnico_id)
        except ValueError as exc:
            raise ValueError('El filtro de técnico debe ser un ID numérico.') from exc
        herramientas = herramientas.filter(tecnico_asignado_id=tecnico_id)
    if bodega_id:
        try:
            bodega_id = int(bodega_id)
        except ValueError as exc:
            raise ValueError('El filtro de bodega debe ser un ID numérico.') from exc
        if not Bodega.objects.filter(pk=bodega_id).exists():
            raise ValueError('La bodega seleccionada no existe.')
        herramientas = herramientas.filter(bodega_id=bodega_id)
    if modalidad:
        herramientas = herramientas.filter(modalidad_uso=modalidad)
    if condicion:
        herramientas = herramientas.filter(condicion_fisica=condicion)
    if vencidas == '1':
        herramientas = herramientas.filter(
            estado=HerramientaUnidad.ASIGNADA,
            modalidad_uso=HerramientaUnidad.PRESTAMO_TEMPORAL,
            fecha_compromiso_devolucion__lt=timezone.localdate(),
        )
    if q:
        herramientas = herramientas.filter(
            Q(identificador_unico__icontains=q)
            | Q(producto__codigo__icontains=q)
            | Q(producto__nombre__icontains=q)
            | Q(marca__icontains=q)
            | Q(modelo__icontains=q)
            | Q(numero_serie__icontains=q)
            | Q(ubicacion_estante__icontains=q)
        )
    return herramientas, {
        'estado': estado,
        'tipo_producto': tipo or tipo_producto,
        'tecnico': tecnico_id,
        'bodega': bodega_id,
        'modalidad': modalidad,
        'condicion': condicion,
        'vencidas': vencidas,
        'q': q,
    }


def _resumen_herramientas():
    resumen = HerramientaUnidad.objects.aggregate(
        total=Count('pk'),
        disponibles=Count(
            'pk',
            filter=Q(estado=HerramientaUnidad.DISPONIBLE),
        ),
        en_uso=Count('pk', filter=Q(estado=HerramientaUnidad.ASIGNADA)),
        dotacion=Count(
            'pk',
            filter=Q(
                estado=HerramientaUnidad.ASIGNADA,
                modalidad_uso=HerramientaUnidad.DOTACION_PERMANENTE,
            ),
        ),
        prestamos=Count(
            'pk',
            filter=Q(
                estado=HerramientaUnidad.ASIGNADA,
                modalidad_uso=HerramientaUnidad.PRESTAMO_TEMPORAL,
            ),
        ),
        valor_total=Coalesce(
            Sum('costo_adquisicion'),
            Decimal('0.00'),
            output_field=DecimalField(max_digits=16, decimal_places=2),
        ),
    )
    resumen['vencidas'] = HerramientaUnidad.objects.filter(
        estado=HerramientaUnidad.ASIGNADA,
        modalidad_uso=HerramientaUnidad.PRESTAMO_TEMPORAL,
        fecha_compromiso_devolucion__lt=timezone.localdate(),
    ).count()
    resumen['mantenimiento'] = HerramientaUnidad.objects.filter(
        Q(estado=HerramientaUnidad.EN_REPARACION)
        | Q(condicion_fisica=HerramientaUnidad.REQUIERE_MANTENIMIENTO),
    ).count()
    return resumen


@login_required
def lista_herramientas(request):
    denegado = _denegar_cliente(request)
    if denegado:
        return denegado

    try:
        herramientas, filtros = _queryset_herramientas(request)
    except ValueError as exc:
        return HttpResponseBadRequest(str(exc))

    for herramienta in herramientas:
        if herramienta.estado == HerramientaUnidad.DISPONIBLE:
            herramienta.asignacion_form = HerramientaAsignacionForm()
        elif herramienta.estado == HerramientaUnidad.ASIGNADA:
            herramienta.devolucion_form = HerramientaDevolucionForm()

    return render(request, 'almacen/lista_herramientas.html', {
        'herramientas': herramientas,
        'productos': Producto.objects.filter(
            Q(tipo_producto=Producto.HERRAMIENTA)
            | Q(herramientas_unidad__isnull=False),
        ).select_related('categoria').distinct().order_by('nombre', 'codigo'),
        'herramienta_form': HerramientaCreacionForm(),
        'estados': HerramientaUnidad.ESTADO_CHOICES,
        'modalidades': HerramientaUnidad.MODALIDAD_CHOICES,
        'condiciones': HerramientaUnidad.CONDICION_CHOICES,
        'bodegas': Bodega.objects.filter(activa=True).order_by('tipo', 'nombre'),
        'estado_seleccionado': filtros['estado'],
        'tipo_producto_seleccionado': filtros['tipo_producto'],
        'tecnicos': get_user_model().objects.order_by(
            'first_name',
            'last_name',
            'username',
        ).filter(is_active=True),
        'tecnico_seleccionado': filtros['tecnico'],
        'filtros': filtros,
        'resumen_herramientas': _resumen_herramientas(),
        'puede_gestionar_herramientas': _puede_gestionar_catalogo(request.user),
    })


@login_required
@require_POST
def crear_herramienta(request):
    denegado = _denegar_cliente(request)
    if denegado:
        return denegado

    form = HerramientaCreacionForm(request.POST)
    if not form.is_valid():
        if _es_peticion_ajax(request):
            return JsonResponse(_errores_formulario(form), status=400)
        messages.error(request, 'Revisa los datos de la herramienta.')
        return redirect('almacen:lista_herramientas')

    try:
        with transaction.atomic():
            herramienta = form.save()
    except IntegrityError:
        form.add_error(
            'identificador_unico',
            'Ya existe una herramienta con este identificador.',
        )
        if _es_peticion_ajax(request):
            return JsonResponse(_errores_formulario(form), status=400)
        messages.error(request, 'El identificador único ya está registrado.')
        return redirect('almacen:lista_herramientas')

    if _es_peticion_ajax(request):
        return JsonResponse({
            'id': herramienta.pk,
            'producto_id': herramienta.producto_id,
            'producto_label': (
                f'{herramienta.producto.codigo} — {herramienta.producto.nombre}'
            ),
            'identificador_unico': herramienta.identificador_unico,
            'estado': herramienta.get_estado_display(),
            'message': 'Herramienta creada correctamente.',
        }, status=201)

    messages.success(request, 'Herramienta creada correctamente.')
    return redirect('almacen:lista_herramientas')


@login_required
@require_POST
def asignar_herramienta(request, herramienta_id):
    denegado = _denegar_cliente(request)
    if denegado:
        return denegado

    form = HerramientaAsignacionForm(request.POST)
    if not form.is_valid():
        errores = '; '.join(
            error
            for errores_campo in form.errors.values()
            for error in errores_campo
        )
        messages.error(request, f'No se pudo asignar la herramienta: {errores}')
        return redirect('almacen:lista_herramientas')

    try:
        asignar_herramienta_servicio(
            herramienta_id,
            form.cleaned_data['tecnico'],
            request.user,
            modalidad_entrega=form.cleaned_data.get('modalidad_entrega') or None,
            orden_trabajo=form.cleaned_data.get('orden_trabajo'),
            fecha_compromiso_devolucion=form.cleaned_data.get(
                'fecha_compromiso_devolucion',
            ),
            condicion_entrega=form.cleaned_data.get('condicion_entrega') or None,
            observaciones=form.cleaned_data['observaciones'],
        )
    except (IntegrityError, ValidationError) as exc:
        errores = (
            '; '.join(exc.messages)
            if isinstance(exc, ValidationError)
            else 'ya tiene una asignación activa'
        )
        messages.error(
            request,
            f'No se pudo asignar la herramienta: {errores}',
        )
        return redirect('almacen:lista_herramientas')

    messages.success(request, 'Herramienta asignada correctamente.')
    return redirect('almacen:lista_herramientas')


@login_required
@require_POST
def devolver_herramienta(request, herramienta_id):
    denegado = _denegar_cliente(request)
    if denegado:
        return denegado

    form = HerramientaDevolucionForm(request.POST)
    if not form.is_valid():
        errores = '; '.join(
            error
            for errores_campo in form.errors.values()
            for error in errores_campo
        )
        messages.error(request, f'No se pudo devolver la herramienta: {errores}')
        return redirect('almacen:lista_herramientas')

    try:
        devolver_herramienta_servicio(
            herramienta_id,
            request.user,
            condicion_devolucion=form.cleaned_data.get('condicion_devolucion') or None,
            bodega_destino=form.cleaned_data.get('bodega_destino'),
            enviar_a_reparacion=form.cleaned_data.get('enviar_a_reparacion', False),
            observaciones=form.cleaned_data['observaciones'],
        )
    except ValidationError as exc:
        messages.error(
            request,
            f'No se pudo devolver la herramienta: {"; ".join(exc.messages)}',
        )
        return redirect('almacen:lista_herramientas')

    messages.success(
        request,
        'Herramienta recibida correctamente.'
        if form.cleaned_data.get('enviar_a_reparacion')
        else 'Herramienta devuelta al almacén.',
    )
    return redirect('almacen:lista_herramientas')


@login_required
@require_http_methods(['GET', 'POST'])
def editar_herramienta(request, herramienta_id):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado

    herramienta = get_object_or_404(
        HerramientaUnidad.objects.select_related('producto', 'bodega'),
        pk=herramienta_id,
    )
    form = HerramientaEdicionForm(
        request.POST or None,
        instance=herramienta,
    )
    if request.method == 'POST' and form.is_valid():
        try:
            form.save()
        except IntegrityError:
            form.add_error(
                None,
                'No se pudo guardar la herramienta. Verifica los datos ingresados.',
            )
        else:
            messages.success(request, 'Herramienta actualizada correctamente.')
            return redirect('almacen:detalle_herramienta', herramienta_id=herramienta.pk)
    return render(request, 'almacen/editar_herramienta.html', {
        'form': form,
        'herramienta': herramienta,
    })


@login_required
def detalle_herramienta(request, herramienta_id):
    denegado = _denegar_cliente(request)
    if denegado:
        return denegado
    herramienta = get_object_or_404(
        HerramientaUnidad.objects.select_related(
            'producto',
            'producto__categoria',
            'tecnico_asignado',
            'ultimo_tecnico',
            'bodega',
            'orden_trabajo_activa',
        ).prefetch_related(
            Prefetch(
                'historial',
                queryset=HistorialHerramienta.objects.select_related(
                    'tecnico',
                    'orden_trabajo',
                    'entregado_por',
                    'recibido_por',
                ),
            ),
        ),
        pk=herramienta_id,
    )
    historial = list(herramienta.historial.all())
    modalidades = dict(HerramientaUnidad.MODALIDAD_CHOICES)
    condiciones = dict(HerramientaUnidad.CONDICION_CHOICES)
    for registro in historial:
        registro.modalidad_label = modalidades.get(
            registro.modalidad_entrega,
            registro.modalidad_entrega,
        )
        registro.condicion_entrega_label = condiciones.get(
            registro.condicion_entrega,
            registro.condicion_entrega,
        )
        registro.condicion_devolucion_label = condiciones.get(
            registro.condicion_devolucion,
            registro.condicion_devolucion,
        )
    return render(request, 'almacen/detalle_herramienta.html', {
        'herramienta': herramienta,
        'historial': historial,
        'puede_gestionar_herramientas': _puede_gestionar_catalogo(request.user),
        'estado_form': HerramientaEstadoForm(),
    })


@login_required
@require_POST
def cambiar_estado_herramienta(request, herramienta_id):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado
    herramienta = get_object_or_404(
        HerramientaUnidad.objects.select_related('producto'),
        pk=herramienta_id,
    )
    form = HerramientaEstadoForm(request.POST)
    if not form.is_valid():
        messages.error(request, f'No se pudo cambiar el estado: {form.errors.as_text()}')
        return redirect('almacen:detalle_herramienta', herramienta_id=herramienta.pk)

    estado = form.cleaned_data['estado']
    transiciones = {
        HerramientaUnidad.DISPONIBLE: {HerramientaUnidad.EN_REPARACION, HerramientaUnidad.BAJA},
        HerramientaUnidad.EN_REPARACION: {HerramientaUnidad.DISPONIBLE, HerramientaUnidad.BAJA},
    }
    if estado not in transiciones.get(herramienta.estado, set()):
        messages.error(request, 'La transición de estado solicitada no está permitida.')
        return redirect('almacen:detalle_herramienta', herramienta_id=herramienta.pk)

    condicion = form.cleaned_data.get('condicion_fisica') or None
    if estado == HerramientaUnidad.EN_REPARACION and not condicion:
        condicion = HerramientaUnidad.REQUIERE_MANTENIMIENTO
    if estado == HerramientaUnidad.DISPONIBLE and not condicion:
        messages.error(request, 'Selecciona la condición física al reincorporar la herramienta.')
        return redirect('almacen:detalle_herramienta', herramienta_id=herramienta.pk)
    observaciones = '\n'.join(filter(None, [
        form.cleaned_data.get('motivo', '').strip(),
        form.cleaned_data.get('observaciones', '').strip(),
    ]))
    try:
        cambiar_estado_mantenimiento_herramienta(
            herramienta,
            estado,
            request.user,
            condicion_fisica=condicion,
            observaciones=observaciones,
        )
    except ValidationError as exc:
        messages.error(request, f'No se pudo cambiar el estado: {"; ".join(exc.messages)}')
        return redirect('almacen:detalle_herramienta', herramienta_id=herramienta.pk)
    messages.success(request, 'Estado de la herramienta actualizado.')
    return redirect('almacen:detalle_herramienta', herramienta_id=herramienta.pk)


@login_required
def exportar_herramientas_excel(request):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado
    try:
        herramientas, _ = _queryset_herramientas(request)
    except ValueError as exc:
        return HttpResponseBadRequest(str(exc))

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Herramientas'
    encabezados = [
        'Código',
        'Herramienta',
        'ID único',
        'Marca',
        'Modelo',
        'Número de serie',
        'Bodega',
        'Estante',
        'Modalidad',
        'Condición física',
        'Estado',
        'Custodia actual',
        'OT activa',
        'Fecha compromiso',
        'Último responsable',
        'Fecha último uso',
        'Costo adquisición (COP)',
        'Observaciones',
    ]
    sheet.append(encabezados)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='1E3A5F')

    for herramienta in herramientas:
        sheet.append([
            herramienta.producto.codigo,
            herramienta.producto.nombre,
            herramienta.identificador_unico,
            herramienta.marca,
            herramienta.modelo,
            herramienta.numero_serie,
            herramienta.bodega.nombre,
            herramienta.ubicacion_estante,
            herramienta.get_modalidad_uso_display(),
            herramienta.get_condicion_fisica_display(),
            herramienta.get_estado_display(),
            (
                herramienta.tecnico_asignado.get_full_name()
                or herramienta.tecnico_asignado.username
                if herramienta.tecnico_asignado
                else ''
            ),
            str(herramienta.orden_trabajo_activa or ''),
            (
                herramienta.fecha_compromiso_devolucion.isoformat()
                if herramienta.fecha_compromiso_devolucion
                else ''
            ),
            (
                herramienta.ultimo_tecnico.get_full_name()
                or herramienta.ultimo_tecnico.username
                if herramienta.ultimo_tecnico
                else ''
            ),
            (
                herramienta.fecha_ultimo_uso.isoformat()
                if herramienta.fecha_ultimo_uso
                else ''
            ),
            herramienta.costo_adquisicion,
            herramienta.observaciones,
        ])
    sheet.freeze_panes = 'A2'
    sheet.auto_filter.ref = sheet.dimensions
    for column in sheet.columns:
        column_letter = column[0].column_letter
        sheet.column_dimensions[column_letter].width = min(
            max(max(len(str(cell.value or '')) for cell in column) + 2, 12),
            42,
        )
    for row in sheet.iter_rows(min_row=2, min_col=17, max_col=17):
        row[0].number_format = '#,##0.00'

    output = BytesIO()
    workbook.save(output)
    response = HttpResponse(
        output.getvalue(),
        content_type=(
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        ),
    )
    response['Content-Disposition'] = 'attachment; filename="herramientas.xlsx"'
    return response


@login_required
def lista_movimientos(request):
    denegado = _denegar_cliente(request)
    if denegado:
        return denegado

    movimientos = MovimientoInventario.objects.select_related(
        'producto',
        'producto__categoria',
        'usuario',
        'bodega',
    )
    producto_id = request.GET.get('producto', '').strip()
    producto = None

    if producto_id:
        try:
            producto_id = int(producto_id)
        except ValueError:
            return HttpResponseBadRequest('El filtro de producto debe ser un ID numérico.')
        producto = get_object_or_404(Producto, pk=producto_id)
        movimientos = movimientos.filter(producto=producto)

    bodegas = _bodegas_visibles(request)
    bodega_id = request.GET.get('bodega', '').strip()
    bodega = None
    if bodega_id:
        try:
            bodega_id = int(bodega_id)
        except ValueError:
            return HttpResponseBadRequest('El filtro de bodega debe ser un ID numérico.')
        bodega = get_object_or_404(bodegas, pk=bodega_id)
        movimientos = movimientos.filter(bodega=bodega)

    tipo = request.GET.get('tipo', '').strip()
    if tipo:
        if tipo not in dict(MovimientoInventario.TIPO_CHOICES):
            return HttpResponseBadRequest('El filtro de tipo no es válido.')
        movimientos = movimientos.filter(tipo=tipo)

    origen = request.GET.get('origen', '').strip()
    if origen:
        if origen not in dict(MovimientoInventario.ORIGEN_CHOICES):
            return HttpResponseBadRequest('El filtro de origen no es válido.')
        movimientos = movimientos.filter(origen_operacion=origen)

    return render(request, 'almacen/lista_movimientos.html', {
        'movimientos': movimientos.order_by('-fecha', '-pk'),
        'producto_filtrado': producto,
        'bodegas': bodegas,
        'bodega_seleccionada': bodega.pk if bodega else '',
        'tipo_seleccionado': tipo,
        'origen_seleccionado': origen,
        'tipos_movimiento': MovimientoInventario.TIPO_CHOICES,
        'origenes_movimiento': MovimientoInventario.ORIGEN_CHOICES,
        'puede_gestionar_catalogo': _puede_gestionar_catalogo(request.user),
    })


@login_required
@require_http_methods(['GET', 'POST'])
def registrar_movimiento(request, tipo):
    denegado = _denegar_cliente(request)
    if denegado:
        return denegado

    tipos_permitidos = {
        'entrada': MovimientoInventario.ENTRADA,
        'salida': MovimientoInventario.SALIDA,
    }
    tipo_movimiento = tipos_permitidos.get(tipo)
    if tipo_movimiento is None:
        return HttpResponseBadRequest('Tipo de movimiento no válido.')

    if request.method == 'POST':
        form = MovimientoInventarioForm(request.POST, tipo=tipo_movimiento)
        if form.is_valid():
            with transaction.atomic():
                producto = get_object_or_404(
                    Producto.objects.select_for_update(),
                    pk=form.cleaned_data['producto'].pk,
                )
                cantidad = form.cleaned_data['cantidad']

                if (
                    tipo_movimiento == MovimientoInventario.SALIDA
                    and producto.stock < cantidad
                ):
                    form.add_error(
                        'cantidad',
                        f'Stock insuficiente. Disponible: {producto.stock} '
                        f'{producto.unidad_medida}.',
                    )
                else:
                    stock_anterior = producto.stock
                    movimiento = form.save(commit=False)
                    movimiento.producto = producto
                    movimiento.tipo = tipo_movimiento
                    movimiento.usuario = request.user
                    if movimiento.costo_unitario is None:
                        movimiento.costo_unitario = Decimal('0')
                    movimiento.save()
                    stock_actual = producto.stock
                    if (
                        tipo_movimiento == MovimientoInventario.SALIDA
                        and producto.stock_minimo > 0
                        and stock_anterior >= producto.stock_minimo
                        and stock_actual < producto.stock_minimo
                    ):
                        notificar_administradores(
                            Notificacion.STOCK_BAJO,
                            'Stock bajo',
                            (
                                f'El producto {producto.nombre} tiene stock bajo. '
                                f'Actual: {stock_actual}, '
                                f'mínimo: {producto.stock_minimo}.'
                            ),
                            reverse('almacen:lista_productos'),
                        )

            if not form.errors:
                messages.success(request, 'Movimiento de inventario registrado.')
                return redirect(
                    f"{reverse('almacen:lista_movimientos')}?"
                    f"{urlencode({'producto': movimiento.producto_id})}"
                )
    else:
        form = MovimientoInventarioForm(tipo=tipo_movimiento)

    selected_product = form.cleaned_data.get('producto') if form.is_bound else None
    return render(request, 'almacen/formulario_movimiento.html', {
        'form': form,
        'productos': Producto.objects.select_related('categoria').order_by(
            'nombre',
            'codigo',
        ),
        'selected_product': selected_product,
        'producto_form': ProductoRapidoForm(),
        'tipo_movimiento': tipo_movimiento,
        'es_entrada': tipo_movimiento == MovimientoInventario.ENTRADA,
    })


@login_required
@require_POST
def crear_producto_rapido(request):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado

    form = ProductoRapidoForm(request.POST)
    if not form.is_valid():
        if _es_peticion_ajax(request):
            return JsonResponse(_errores_formulario(form), status=400)
        messages.error(request, 'Revisa los datos del producto.')
        return redirect('almacen:registrar_entrada')

    try:
        with transaction.atomic():
            producto = form.save()
            if producto.tipo_producto == Producto.REPUESTO:
                sincronizar_material_desde_producto(producto)
    except IntegrityError:
        form.add_error(
            None,
            'No fue posible generar un código único para el producto. Intenta de nuevo.',
        )
        if _es_peticion_ajax(request):
            return JsonResponse(_errores_formulario(form), status=400)
        messages.error(request, 'No fue posible generar un código único para el producto.')
        return redirect('almacen:registrar_entrada')

    if _es_peticion_ajax(request):
        return JsonResponse({
            'id': producto.pk,
            'codigo': producto.codigo,
            'nombre': producto.nombre,
            'label': f'{producto.codigo} — {producto.nombre}',
            'message': 'Producto creado correctamente.',
        }, status=201)

    messages.success(request, 'Producto creado correctamente.')
    destino = request.POST.get('next', '')
    if not url_has_allowed_host_and_scheme(
        destino,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        destino = reverse('almacen:registrar_entrada')
    return redirect(destino)


@login_required
@require_POST
def crear_producto_herramienta_rapido(request):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado

    form = ProductoHerramientaRapidaForm(request.POST)
    if not form.is_valid():
        return JsonResponse(_errores_formulario(form), status=400)

    try:
        with transaction.atomic():
            producto = form.save()
    except IntegrityError:
        form.add_error(
            None,
            'No se pudo generar un código único para el producto. Intenta de nuevo.',
        )
        return JsonResponse(_errores_formulario(form), status=400)

    return JsonResponse({
        'id': producto.pk,
        'codigo': producto.codigo,
        'nombre': producto.nombre,
        'label': f'{producto.codigo} — {producto.nombre}',
        'message': 'Producto creado y seleccionado correctamente.',
    }, status=201)


@login_required
def panel_almacen(request):
    denegado = _denegar_cliente(request)
    if denegado:
        return denegado

    productos = list(
        Producto.objects.filter(
            activo=True,
            tipo_producto=Producto.REPUESTO,
        ).annotate(
            stock_total=Coalesce(
                _stock_expression(),
                Decimal('0'),
                output_field=DecimalField(max_digits=15, decimal_places=3),
            ),
            stock_principal=Coalesce(
                _stock_expression(movimientos__bodega__es_principal=True),
                Decimal('0'),
                output_field=DecimalField(max_digits=15, decimal_places=3),
            ),
            stock_maletines=Coalesce(
                _stock_expression(
                    movimientos__bodega__tipo=Bodega.MALETIN_TECNICO,
                    movimientos__bodega__activa=True,
                ),
                Decimal('0'),
                output_field=DecimalField(max_digits=15, decimal_places=3),
            ),
        ).order_by('nombre', 'codigo')
    )
    costos = _costos_promedio_por_producto(producto.pk for producto in productos)
    valor_total = Decimal('0')
    valor_principal = Decimal('0')
    valor_maletines = Decimal('0')
    productos_criticos = []
    agotados = 0
    for producto in productos:
        costo = costos[producto.pk]
        producto.costo_promedio_lista = costo
        producto.valor_total_lista = producto.stock_total * costo
        valor_total += producto.valor_total_lista
        valor_principal += producto.stock_principal * costo
        valor_maletines += producto.stock_maletines * costo
        if producto.stock_total <= 0:
            agotados += 1
        elif (
            producto.stock_minimo > 0
            and producto.stock_total <= producto.stock_minimo
        ):
            productos_criticos.append(producto)

    items_por_bodega = _items_con_saldo_por_bodega()
    bodegas = list(_bodegas_visibles(request).select_related('responsable'))
    for bodega in bodegas:
        bodega.items_con_saldo = items_por_bodega.get(bodega.pk, 0)

    return render(request, 'almacen/panel_almacen.html', {
        'valor_total': valor_total,
        'valor_principal': valor_principal,
        'valor_maletines': valor_maletines,
        'referencias_activas': len(productos),
        'referencias_criticas': len(productos_criticos),
        'referencias_agotadas': agotados,
        'productos_criticos': productos_criticos[:10],
        'bodegas': bodegas,
        'ultimos_movimientos': MovimientoInventario.objects.select_related(
            'producto',
            'bodega',
            'usuario',
        )[:10],
        'puede_gestionar_catalogo': _puede_gestionar_catalogo(request.user),
    })


@login_required
@require_http_methods(['GET', 'POST'])
def crear_producto(request):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado

    form = ProductoForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                producto = form.save()
                if producto.tipo_producto == Producto.REPUESTO:
                    material = sincronizar_material_desde_producto(producto)
                    if material and form.cleaned_data.get('material_asociado'):
                        material.nombre = form.cleaned_data['nombre_material']
                        material.costo_base = form.cleaned_data['costo_base']
                        material.precio_venta_sugerido = form.cleaned_data[
                            'precio_venta_sugerido'
                        ]
                        material.save(update_fields=[
                            'nombre',
                            'costo_base',
                            'precio_venta_sugerido',
                        ])
        except IntegrityError:
            form.add_error(
                'codigo',
                'El código o la asociación del material ya está en uso.',
            )
        else:
            messages.success(request, 'Producto creado correctamente.')
            return redirect('almacen:lista_productos')

    return render(request, 'almacen/editar_producto.html', {
        'form': form,
        'titulo': 'Crear producto',
        'texto_boton': 'Crear producto',
        'titulo': 'Crear producto',
        'texto_boton': 'Crear producto',
    })


@login_required
@require_http_methods(['GET', 'POST'])
def lista_bodegas(request):
    denegado = _denegar_cliente(request)
    if denegado:
        return denegado
    puede_gestionar = _puede_gestionar_catalogo(request.user)
    if request.method == 'POST':
        denegado = _denegar_si_no_admin(request)
        if denegado:
            return denegado
        accion = request.POST.get('accion', '')
        if accion == 'crear_maletin':
            tecnico_id = request.POST.get('tecnico_id', '').strip()
            try:
                tecnico_id = int(tecnico_id)
            except ValueError:
                messages.error(request, 'Selecciona un técnico válido.')
                return redirect('almacen:lista_bodegas')
            tecnico = get_object_or_404(
                get_user_model().objects.filter(
                    is_active=True,
                    groups__name='Tecnico',
                ).distinct(),
                pk=tecnico_id,
            )
            maletin = asegurar_maletin_tecnico(tecnico)
            messages.success(request, f'Maletín listo: {maletin.nombre}.')
            return redirect('almacen:lista_bodegas')

        form = BodegaForm(request.POST)
        if form.is_valid():
            bodega = form.save(commit=False)
            bodega.tipo = Bodega.SATELITE
            bodega.es_principal = False
            bodega.save()
            messages.success(request, 'Bodega satélite creada.')
            return redirect('almacen:lista_bodegas')
    else:
        form = BodegaForm()

    bodegas = list(_bodegas_visibles(request).select_related('responsable'))
    items_por_bodega = _items_con_saldo_por_bodega()
    stock_por_bodega_producto = _stock_por_bodega_producto()
    bodega_ids = {bodega.pk for bodega in bodegas}
    stocks_por_bodega = {bodega_id: {} for bodega_id in bodega_ids}
    for (bodega_id, producto_id), stock in stock_por_bodega_producto.items():
        if bodega_id in stocks_por_bodega and stock > 0:
            stocks_por_bodega[bodega_id][producto_id] = stock
    costos = _costos_promedio_por_producto(
        producto_id
        for stocks in stocks_por_bodega.values()
        for producto_id in stocks
    )
    for bodega in bodegas:
        bodega.items_con_saldo = items_por_bodega.get(bodega.pk, 0)
        stocks = stocks_por_bodega[bodega.pk]
        bodega.valor_inventario = sum(
            (stock * costos[producto_id] for producto_id, stock in stocks.items()),
            Decimal('0'),
        )

    tecnicos = get_user_model().objects.filter(
        is_active=True,
        groups__name='Tecnico',
    ).distinct().order_by('first_name', 'last_name', 'username')
    return render(request, 'almacen/lista_bodegas.html', {
        'bodegas': bodegas,
        'form': form,
        'tecnicos': tecnicos if puede_gestionar else (),
        'puede_gestionar_catalogo': puede_gestionar,
    })


@login_required
@require_http_methods(['GET', 'POST'])
def editar_bodega(request, bodega_id):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado
    bodega = get_object_or_404(Bodega, pk=bodega_id)
    if bodega.es_principal or bodega.tipo == Bodega.MALETIN_TECNICO:
        return HttpResponseForbidden('Esta bodega no se puede editar desde este formulario.')

    form = BodegaForm(request.POST or None, instance=bodega)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Bodega actualizada.')
        return redirect('almacen:lista_bodegas')
    return render(request, 'almacen/editar_bodega.html', {
        'form': form,
        'bodega': bodega,
        'titulo': 'Editar bodega',
    })


@login_required
@require_http_methods(['GET', 'POST'])
def lista_proveedores(request):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado
    busqueda = request.GET.get('q', '').strip()
    proveedores = Proveedor.objects.all()
    if busqueda:
        proveedores = proveedores.filter(
            Q(nombre__icontains=busqueda)
            | Q(nit__icontains=busqueda)
            | Q(contacto_nombre__icontains=busqueda)
            | Q(ciudad__icontains=busqueda)
        )
    form = ProveedorForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Proveedor creado correctamente.')
        return redirect('almacen:lista_proveedores')
    return render(request, 'almacen/lista_proveedores.html', {
        'proveedores': proveedores.order_by('nombre', 'pk'),
        'busqueda': busqueda,
        'form': form,
    })


@login_required
@require_http_methods(['GET', 'POST'])
def editar_proveedor(request, proveedor_id):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado
    proveedor = get_object_or_404(Proveedor, pk=proveedor_id)
    form = ProveedorForm(request.POST or None, instance=proveedor)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Proveedor actualizado.')
        return redirect('almacen:lista_proveedores')
    return render(request, 'almacen/editar_proveedor.html', {
        'form': form,
        'proveedor': proveedor,
        'titulo': 'Editar proveedor',
    })


@login_required
def lista_recepciones(request):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado
    recepciones = list(
        RecepcionCompra.objects.select_related(
            'proveedor',
            'bodega_destino',
            'registrado_por',
        ).prefetch_related('detalles').order_by('-fecha_compra', '-pk')
    )
    for recepcion in recepciones:
        recepcion.total_compra = sum(
            (
                detalle.cantidad * detalle.costo_unitario
                for detalle in recepcion.detalles.all()
            ),
            Decimal('0'),
        )
    return render(request, 'almacen/lista_recepciones.html', {
        'recepciones': recepciones,
    })


@login_required
def detalle_recepcion(request, recepcion_id):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado
    recepcion = get_object_or_404(
        RecepcionCompra.objects.select_related(
            'proveedor',
            'bodega_destino',
            'registrado_por',
        ).prefetch_related('detalles__producto'),
        pk=recepcion_id,
    )
    detalles = list(recepcion.detalles.all())
    for detalle in detalles:
        detalle.subtotal = detalle.cantidad * detalle.costo_unitario
    total_compra = sum(
        (detalle.subtotal for detalle in detalles),
        Decimal('0'),
    )
    return render(request, 'almacen/detalle_recepcion.html', {
        'recepcion': recepcion,
        'detalles': detalles,
        'total_compra': total_compra,
    })


@login_required
@require_http_methods(['GET', 'POST'])
def crear_recepcion(request):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado
    form = RecepcionCompraForm(
        request.POST or None,
        request.FILES or None,
    )
    if request.method == 'POST' and form.is_valid():
        try:
            detalles = _lineas_desde_post(request, incluir_costo=True)
            recepcion = procesar_recepcion_compra(
                bodega_destino=form.cleaned_data['bodega_destino'],
                detalles=detalles,
                usuario=request.user,
                proveedor=form.cleaned_data['proveedor'],
                numero_factura=form.cleaned_data['numero_factura'],
                fecha_compra=form.cleaned_data['fecha_compra'],
                archivo_soporte=form.cleaned_data['archivo_soporte'],
                observaciones=form.cleaned_data['observaciones'],
            )
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
        else:
            messages.success(request, f'Recepción {recepcion.consecutivo} registrada.')
            return redirect('almacen:detalle_recepcion', recepcion_id=recepcion.pk)

    productos = Producto.objects.filter(
        activo=True,
        tipo_producto=Producto.REPUESTO,
    ).order_by('nombre', 'codigo')
    return render(request, 'almacen/crear_recepcion.html', {
        'form': form,
        'productos': productos,
    })


@login_required
def lista_transferencias(request):
    denegado = _denegar_cliente(request)
    if denegado:
        return denegado
    transferencias = TransferenciaBodega.objects.select_related(
        'bodega_origen',
        'bodega_destino',
        'responsable_recibe',
        'registrado_por',
    ).prefetch_related('detalles__producto')
    if (
        request.user.groups.filter(name='Tecnico').exists()
        and not _puede_gestionar_catalogo(request.user)
    ):
        bodegas_ids = _bodegas_visibles(request).values_list('pk', flat=True)
        transferencias = transferencias.filter(
            Q(bodega_origen_id__in=bodegas_ids)
            | Q(bodega_destino_id__in=bodegas_ids),
        )
    return render(request, 'almacen/lista_transferencias.html', {
        'transferencias': transferencias.order_by('-fecha', '-pk'),
        'puede_gestionar_catalogo': _puede_gestionar_catalogo(request.user),
    })


@login_required
@require_http_methods(['GET', 'POST'])
def crear_transferencia(request):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado
    initial = {}
    destino_id = request.GET.get('destino', '').strip()
    if destino_id:
        try:
            destino_id = int(destino_id)
        except ValueError:
            return HttpResponseBadRequest('El destino debe ser un ID numérico.')
        initial['bodega_destino'] = get_object_or_404(
            Bodega.objects.filter(activa=True),
            pk=destino_id,
        )

    form = TransferenciaBodegaForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        try:
            detalles = _lineas_desde_post(request, incluir_costo=False)
            transferencia = procesar_transferencia_bodega(
                bodega_origen=form.cleaned_data['bodega_origen'],
                bodega_destino=form.cleaned_data['bodega_destino'],
                detalles=detalles,
                usuario=request.user,
                responsable_recibe=form.cleaned_data['responsable_recibe'],
                observaciones=form.cleaned_data['observaciones'],
            )
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
        else:
            messages.success(
                request,
                f'Transferencia {transferencia.consecutivo} registrada.',
            )
            return redirect('almacen:lista_transferencias')

    bodegas = list(Bodega.objects.filter(activa=True).order_by('nombre'))
    productos = list(Producto.objects.filter(
        activo=True,
        tipo_producto=Producto.REPUESTO,
    ).order_by('nombre', 'codigo'))
    stock_map = _stock_por_bodega_producto()
    catalogo = [
        {
            'id': producto.pk,
            'label': f'{producto.codigo} — {producto.nombre}',
            'unidad': producto.unidad_medida,
            'stock': {
                str(bodega.pk): str(
                    stock_map.get((bodega.pk, producto.pk), Decimal('0')),
                )
                for bodega in bodegas
            },
        }
        for producto in productos
    ]
    return render(request, 'almacen/crear_transferencia.html', {
        'form': form,
        'bodegas': bodegas,
        'productos': productos,
        'catalogo_productos': catalogo,
    })


@login_required
def lista_conteos(request):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado
    return render(request, 'almacen/lista_conteos.html', {
        'conteos': ConteoFisico.objects.select_related(
            'bodega',
            'creado_por',
            'aplicado_por',
        ).order_by('-creado_en', '-pk'),
    })


@login_required
@require_http_methods(['GET', 'POST'])
def crear_conteo(request):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado
    form = ConteoFisicoForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        bodega = form.cleaned_data['bodega']
        productos = list(Producto.objects.filter(
            activo=True,
            tipo_producto=Producto.REPUESTO,
        ).order_by('ubicacion_estante', 'nombre', 'codigo'))
        stock_map = _stock_por_bodega_producto()
        costos = _costos_promedio_por_producto(producto.pk for producto in productos)
        with transaction.atomic():
            conteo = form.save(commit=False)
            conteo.creado_por = request.user
            conteo.save()
            DetalleConteoFisico.objects.bulk_create([
                DetalleConteoFisico(
                    conteo=conteo,
                    producto=producto,
                    stock_sistema=stock_map.get(
                        (bodega.pk, producto.pk),
                        Decimal('0'),
                    ),
                    stock_fisico=Decimal('0'),
                    diferencia=Decimal('0'),
                    costo_unitario=costos[producto.pk],
                    contado=False,
                )
                for producto in productos
            ])
        messages.success(request, f'Conteo {conteo.consecutivo} iniciado.')
        return redirect('almacen:detalle_conteo', conteo_id=conteo.pk)
    return render(request, 'almacen/crear_conteo.html', {'form': form})


@login_required
@require_http_methods(['GET', 'POST'])
def detalle_conteo(request, conteo_id):
    denegado = _denegar_si_no_admin(request)
    if denegado:
        return denegado
    conteo = get_object_or_404(
        ConteoFisico.objects.select_related('bodega', 'creado_por', 'aplicado_por'),
        pk=conteo_id,
    )
    if request.method == 'POST':
        if conteo.estado != ConteoFisico.BORRADOR:
            messages.error(request, 'El acta está cerrada y es de solo lectura.')
            return redirect('almacen:detalle_conteo', conteo_id=conteo.pk)
        try:
            with transaction.atomic():
                conteo = ConteoFisico.objects.select_for_update().get(pk=conteo.pk)
                detalles = list(
                    DetalleConteoFisico.objects.select_for_update().filter(
                        conteo=conteo,
                    ).order_by('producto__ubicacion_estante', 'producto__nombre')
                )
                for detalle in detalles:
                    raw_value = request.POST.get(
                        f'stock_fisico_{detalle.pk}',
                        '',
                    ).strip()
                    if not raw_value:
                        detalle.stock_fisico = Decimal('0')
                        detalle.contado = False
                    else:
                        try:
                            stock_fisico = Decimal(raw_value)
                        except (TypeError, ValueError):
                            raise ValidationError(
                                f'La cantidad física de {detalle.producto} no es válida.',
                            )
                        if not stock_fisico.is_finite() or stock_fisico < 0:
                            raise ValidationError(
                                f'La cantidad física de {detalle.producto} debe ser un número no negativo.',
                            )
                        detalle.stock_fisico = stock_fisico
                        detalle.contado = True
                    detalle.save(update_fields=['stock_fisico', 'contado'])

                if request.POST.get('accion') == 'aplicar':
                    aplicar_conteo_fisico(conteo, request.user)
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
        else:
            if request.POST.get('accion') == 'aplicar':
                messages.success(request, 'Conteo aplicado al Kardex y acta cerrada.')
            else:
                messages.success(request, 'Avance del conteo guardado.')
            return redirect('almacen:detalle_conteo', conteo_id=conteo.pk)

    detalles = list(conteo.detalles.select_related('producto').order_by(
        'producto__ubicacion_estante',
        'producto__nombre',
    ))
    for detalle in detalles:
        detalle.diferencia_borrador = (
            detalle.stock_fisico - detalle.stock_sistema
            if detalle.contado
            else None
        )
        detalle.impacto_estimado = (
            detalle.diferencia_borrador * detalle.costo_unitario
            if detalle.diferencia_borrador is not None
            else None
        )
    conteo_completo = bool(detalles) and all(
        detalle.contado for detalle in detalles
    )
    return render(request, 'almacen/detalle_conteo.html', {
        'conteo': conteo,
        'detalles': detalles,
        'conteo_completo': conteo_completo,
        'puede_gestionar_catalogo': _puede_gestionar_catalogo(request.user),
    })
