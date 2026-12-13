from decimal import Decimal, ROUND_HALF_UP
import hashlib
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import IntegrityError, models, transaction
from django.db.models import Case, DecimalField, F, Sum, When
from django.utils import timezone
from django.utils.text import slugify

from gestion_mantenimiento.Gestion_ot.storage import GoogleDriveMediaStorage


class Bodega(models.Model):
    PRINCIPAL = 'PRINCIPAL'
    MALETIN_TECNICO = 'MALETIN_TECNICO'
    SATELITE = 'SATELITE'

    TIPO_CHOICES = [
        (PRINCIPAL, 'Bodega Principal'),
        (MALETIN_TECNICO, 'Maletín / Vehículo Técnico'),
        (SATELITE, 'Bodega Satélite'),
    ]

    codigo = models.CharField(max_length=50, unique=True, blank=True)
    nombre = models.CharField(max_length=150)
    tipo = models.CharField(max_length=20, choices=TIPO_CHOICES, db_index=True)
    responsable = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='bodegas_asignadas',
    )
    ubicacion_fisica = models.CharField(max_length=200, blank=True)
    es_principal = models.BooleanField(default=False)
    activa = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['tipo', 'nombre', 'codigo']
        constraints = [
            models.UniqueConstraint(
                fields=['es_principal'],
                condition=models.Q(es_principal=True),
                name='almacen_una_bodega_principal',
            ),
            models.UniqueConstraint(
                fields=['responsable'],
                condition=models.Q(
                    tipo='MALETIN_TECNICO',
                    activa=True,
                    responsable__isnull=False,
                ),
                name='almacen_un_maletin_activo_por_tecnico',
            ),
        ]
        verbose_name = 'bodega'
        verbose_name_plural = 'bodegas'

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        if not self.codigo:
            if self.es_principal:
                self.codigo = 'BOD-PRINCIPAL'
            elif self.tipo == self.MALETIN_TECNICO and self.responsable_id:
                username = self.responsable.get_username()
                slug = slugify(username) or 'tecnico'
                if len(slug) > 46:
                    suffix = hashlib.sha256(username.encode('utf-8')).hexdigest()[:8]
                    slug = f'{slug[:37]}-{suffix}'
                self.codigo = f'MAL-{slug}'
            else:
                prefijo = 'BOD-'
                codigos = type(self).objects.filter(
                    codigo__startswith=prefijo,
                ).values_list('codigo', flat=True)
                consecutivo = max(
                    (
                        int(codigo[len(prefijo):])
                        for codigo in codigos
                        if codigo[len(prefijo):].isdigit()
                    ),
                    default=0,
                ) + 1
                self.codigo = f'{prefijo}{consecutivo:03d}'
                while type(self).objects.filter(codigo=self.codigo).exists():
                    consecutivo += 1
                    self.codigo = f'{prefijo}{consecutivo:03d}'

        update_fields = kwargs.get('update_fields')
        if update_fields is not None and not self.pk:
            kwargs['update_fields'] = set(update_fields) | {'codigo'}
        super().save(*args, **kwargs)

    @classmethod
    def obtener_principal(cls):
        principal = cls.objects.filter(es_principal=True).first()
        if principal:
            return principal

        try:
            with transaction.atomic():
                principal = cls.objects.filter(es_principal=True).first()
                if principal:
                    return principal

                principal = cls.objects.filter(codigo='BOD-PRINCIPAL').first()
                if principal:
                    principal.tipo = cls.PRINCIPAL
                    principal.es_principal = True
                    principal.save(update_fields=['tipo', 'es_principal'])
                    return principal

                return cls.objects.create(
                    codigo='BOD-PRINCIPAL',
                    nombre='Bodega Principal',
                    tipo=cls.PRINCIPAL,
                    es_principal=True,
                )
        except IntegrityError:
            principal = cls.objects.filter(es_principal=True).first()
            if principal:
                return principal
            raise


class CategoriaProducto(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'categoría de producto'
        verbose_name_plural = 'categorías de productos'

    def __str__(self):
        return self.nombre


class Producto(models.Model):
    REPUESTO = 'REPUESTO'
    HERRAMIENTA = 'HERRAMIENTA'
    TIPO_PRODUCTO_CHOICES = [
        (REPUESTO, 'Repuesto'),
        (HERRAMIENTA, 'Herramienta'),
    ]

    codigo = models.CharField(max_length=50, unique=True, blank=True)
    nombre = models.CharField(max_length=200)
    tipo_producto = models.CharField(
        max_length=15,
        choices=TIPO_PRODUCTO_CHOICES,
        default=REPUESTO,
        db_index=True,
    )
    material_asociado = models.OneToOneField(
        'Gestion_ot.Material',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='producto_almacen',
    )
    categoria = models.ForeignKey(
        CategoriaProducto,
        on_delete=models.PROTECT,
        related_name='productos',
    )
    unidad_medida = models.CharField(
        max_length=30,
        help_text='Por ejemplo: Unidad, Metro o Litro.',
    )
    stock_minimo = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        default=Decimal('0'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    marca = models.CharField(max_length=100, blank=True)
    modelo_referencia = models.CharField(max_length=120, blank=True)
    ubicacion_estante = models.CharField(max_length=100, blank=True)
    stock_maximo = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0'))],
    )
    notas_tecnicas = models.TextField(blank=True)
    activo = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ['nombre', 'codigo']

    def __str__(self):
        return f'{self.codigo} - {self.nombre}'

    def save(self, *args, **kwargs):
        if not self.codigo:
            prefijo = 'HER-' if self.tipo_producto == self.HERRAMIENTA else 'REP-'
            codigos = self.__class__.objects.filter(
                codigo__startswith=prefijo,
            ).values_list('codigo', flat=True)
            consecutivo = max(
                (
                    int(codigo[len(prefijo):])
                    for codigo in codigos
                    if codigo[len(prefijo):].isdigit()
                ),
                default=0,
            ) + 1
            self.codigo = f'{prefijo}{consecutivo:03d}'
            while self.__class__.objects.filter(codigo=self.codigo).exists():
                consecutivo += 1
                self.codigo = f'{prefijo}{consecutivo:03d}'

            update_fields = kwargs.get('update_fields')
            if update_fields is not None:
                kwargs['update_fields'] = set(update_fields) | {'codigo'}

        super().save(*args, **kwargs)

    @property
    def stock(self):
        if self.pk is None:
            return Decimal('0')

        saldo = MovimientoInventario.objects.filter(producto_id=self.pk).aggregate(
            stock=Sum(
                Case(
                    When(tipo=MovimientoInventario.ENTRADA, then=F('cantidad')),
                    When(tipo=MovimientoInventario.SALIDA, then=-F('cantidad')),
                    When(tipo=MovimientoInventario.AJUSTE, then=F('cantidad')),
                    output_field=DecimalField(max_digits=15, decimal_places=3),
                ),
                output_field=DecimalField(max_digits=15, decimal_places=3),
            ),
        )['stock']
        return saldo if saldo is not None else Decimal('0')

    def stock_en_bodega(self, bodega):
        if self.pk is None:
            return Decimal('0')
        bodega_id = getattr(bodega, 'pk', bodega)
        if bodega_id is None:
            raise ValueError('Debe especificarse una bodega para consultar el stock.')

        saldo = MovimientoInventario.objects.filter(
            producto_id=self.pk,
            bodega_id=bodega_id,
        ).aggregate(
            stock=Sum(
                Case(
                    When(tipo=MovimientoInventario.ENTRADA, then=F('cantidad')),
                    When(tipo=MovimientoInventario.SALIDA, then=-F('cantidad')),
                    When(tipo=MovimientoInventario.AJUSTE, then=F('cantidad')),
                    output_field=DecimalField(max_digits=15, decimal_places=3),
                ),
                output_field=DecimalField(max_digits=15, decimal_places=3),
            ),
        )['stock']
        return saldo if saldo is not None else Decimal('0')

    @property
    def costo_promedio_actual(self):
        if self.pk is None:
            return Decimal('0.00')

        cantidad_actual = Decimal('0')
        valor_actual = Decimal('0')
        movimientos = self.movimientos.order_by('fecha', 'pk').values_list(
            'tipo',
            'cantidad',
            'costo_unitario',
        )

        for tipo, cantidad, costo_unitario in movimientos:
            if tipo == MovimientoInventario.ENTRADA:
                valor_actual += cantidad * costo_unitario
                cantidad_actual += cantidad
            elif tipo == MovimientoInventario.SALIDA:
                costo_salida = (
                    valor_actual / cantidad_actual
                    if cantidad_actual > 0
                    else Decimal('0')
                )
                valor_actual -= cantidad * costo_salida
                cantidad_actual -= cantidad
            elif tipo == MovimientoInventario.AJUSTE:
                if cantidad > 0:
                    costo_ajuste = costo_unitario
                    if cantidad_actual > 0 and costo_ajuste == 0:
                        costo_ajuste = valor_actual / cantidad_actual
                    valor_actual += cantidad * costo_ajuste
                else:
                    costo_ajuste = (
                        valor_actual / cantidad_actual
                        if cantidad_actual > 0
                        else Decimal('0')
                    )
                    valor_actual += cantidad * costo_ajuste
                cantidad_actual += cantidad

            if cantidad_actual <= 0:
                cantidad_actual = Decimal('0')
                valor_actual = Decimal('0')

        if cantidad_actual == 0:
            return Decimal('0.00')
        return (valor_actual / cantidad_actual).quantize(
            Decimal('0.01'),
            rounding=ROUND_HALF_UP,
        )


class HerramientaUnidad(models.Model):
    DISPONIBLE = 'DISPONIBLE'
    ASIGNADA = 'ASIGNADA'
    EN_REPARACION = 'EN_REPARACION'
    BAJA = 'BAJA'

    DOTACION_PERMANENTE = 'DOTACION_PERMANENTE'
    PRESTAMO_TEMPORAL = 'PRESTAMO_TEMPORAL'
    MODALIDAD_CHOICES = [
        (DOTACION_PERMANENTE, 'Dotación permanente'),
        (PRESTAMO_TEMPORAL, 'Préstamo temporal / Equipo especial'),
    ]

    OPTIMA = 'OPTIMA'
    BUENA = 'BUENA'
    DESGASTE = 'DESGASTE'
    REQUIERE_MANTENIMIENTO = 'REQUIERE_MANTENIMIENTO'
    DANADA = 'DANADA'
    CONDICION_CHOICES = [
        (OPTIMA, 'Óptima'),
        (BUENA, 'Buena'),
        (DESGASTE, 'Con desgaste'),
        (REQUIERE_MANTENIMIENTO, 'Requiere mantenimiento'),
        (DANADA, 'Dañada'),
    ]

    ESTADO_CHOICES = [
        (DISPONIBLE, 'Disponible'),
        (ASIGNADA, 'Asignada'),
        (EN_REPARACION, 'En reparación'),
        (BAJA, 'Baja'),
    ]

    producto = models.ForeignKey(
        Producto,
        on_delete=models.PROTECT,
        related_name='herramientas_unidad',
    )
    identificador_unico = models.CharField(max_length=100, unique=True)
    estado = models.CharField(
        max_length=20,
        choices=ESTADO_CHOICES,
        default=DISPONIBLE,
        db_index=True,
    )
    tecnico_asignado = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='herramientas_asignadas',
    )
    marca = models.CharField(max_length=100, blank=True)
    modelo = models.CharField(max_length=100, blank=True)
    numero_serie = models.CharField(max_length=100, blank=True, db_index=True)
    bodega = models.ForeignKey(
        Bodega,
        on_delete=models.PROTECT,
        related_name='herramientas',
    )
    ubicacion_estante = models.CharField(max_length=100, blank=True)
    modalidad_uso = models.CharField(
        max_length=25,
        choices=MODALIDAD_CHOICES,
        default=DOTACION_PERMANENTE,
        db_index=True,
    )
    condicion_fisica = models.CharField(
        max_length=25,
        choices=CONDICION_CHOICES,
        default=OPTIMA,
        db_index=True,
    )
    costo_adquisicion = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0'),
        validators=[MinValueValidator(Decimal('0'))],
    )
    fecha_compra = models.DateField(null=True, blank=True)
    orden_trabajo_activa = models.ForeignKey(
        'Gestion_ot.OrdenTrabajo',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='herramientas_en_uso',
    )
    fecha_compromiso_devolucion = models.DateField(null=True, blank=True)
    ultimo_tecnico = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='ultimas_herramientas_usadas',
    )
    fecha_ultimo_uso = models.DateTimeField(null=True, blank=True)
    fecha_asignacion = models.DateTimeField(null=True, blank=True)
    observaciones = models.TextField(blank=True)

    class Meta:
        ordering = ['producto__nombre', 'identificador_unico']
        constraints = [
            models.CheckConstraint(
                check=(
                    models.Q(
                        estado='ASIGNADA',
                        tecnico_asignado__isnull=False,
                        fecha_asignacion__isnull=False,
                    )
                    | models.Q(
                        estado__in=['DISPONIBLE', 'EN_REPARACION', 'BAJA'],
                        tecnico_asignado__isnull=True,
                        fecha_asignacion__isnull=True,
                    )
                ),
                name='almacen_herramienta_estado_asignacion_valido',
            ),
        ]
        verbose_name = 'herramienta individual'
        verbose_name_plural = 'herramientas individuales'

    def __str__(self):
        return f'{self.producto} — {self.identificador_unico}'

    @property
    def prestamo_vencido(self):
        return (
            self.estado == self.ASIGNADA
            and self.fecha_compromiso_devolucion is not None
            and self.fecha_compromiso_devolucion < timezone.localdate()
        )

    def save(self, *args, **kwargs):
        if self._state.adding and self.bodega_id is None:
            self.bodega = Bodega.obtener_principal()
        super().save(*args, **kwargs)


class HistorialHerramienta(models.Model):
    herramienta = models.ForeignKey(
        HerramientaUnidad,
        on_delete=models.PROTECT,
        related_name='historial',
    )
    tecnico = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='historial_herramientas',
    )
    fecha_asignacion = models.DateTimeField(auto_now_add=True)
    fecha_devolucion = models.DateTimeField(null=True, blank=True)
    observaciones = models.TextField(blank=True)
    modalidad_entrega = models.CharField(
        max_length=25,
        default=HerramientaUnidad.DOTACION_PERMANENTE,
    )
    orden_trabajo = models.ForeignKey(
        'Gestion_ot.OrdenTrabajo',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    fecha_compromiso_devolucion = models.DateField(null=True, blank=True)
    condicion_entrega = models.CharField(
        max_length=25,
        default=HerramientaUnidad.OPTIMA,
    )
    condicion_devolucion = models.CharField(max_length=25, blank=True)
    entregado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='herramientas_entregadas',
    )
    recibido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='herramientas_recibidas',
    )

    class Meta:
        ordering = ['-fecha_asignacion', '-pk']
        constraints = [
            models.UniqueConstraint(
                fields=['herramienta'],
                condition=models.Q(fecha_devolucion__isnull=True),
                name='almacen_herramienta_una_asignacion_abierta',
            ),
        ]
        verbose_name = 'historial de herramienta'
        verbose_name_plural = 'historial de herramientas'

    def __str__(self):
        return f'{self.herramienta} — {self.tecnico}'


class MovimientoInventarioQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError('Los movimientos de inventario son inmutables.')

    def delete(self):
        raise ValidationError('Los movimientos de inventario no se pueden eliminar.')


class MovimientoInventario(models.Model):
    ENTRADA = 'ENTRADA'
    SALIDA = 'SALIDA'
    AJUSTE = 'AJUSTE'

    MANUAL = 'MANUAL'
    COMPRA = 'COMPRA'
    COMPRA_CAMPO = 'COMPRA_CAMPO'
    TRANSFERENCIA = 'TRANSFERENCIA'
    CONSUMO_OT = 'CONSUMO_OT'
    REINTEGRO_OT = 'REINTEGRO_OT'
    CONTEO_FISICO = 'CONTEO_FISICO'

    TIPO_CHOICES = [
        (ENTRADA, 'Entrada'),
        (SALIDA, 'Salida'),
        (AJUSTE, 'Ajuste'),
    ]

    ORIGEN_CHOICES = [
        (MANUAL, 'Manual'),
        (COMPRA, 'Compra'),
        (COMPRA_CAMPO, 'Compra en campo'),
        (TRANSFERENCIA, 'Transferencia'),
        (CONSUMO_OT, 'Consumo en OT'),
        (REINTEGRO_OT, 'Reintegro de OT'),
        (CONTEO_FISICO, 'Conteo físico'),
    ]

    producto = models.ForeignKey(
        Producto,
        on_delete=models.PROTECT,
        related_name='movimientos',
    )
    bodega = models.ForeignKey(
        Bodega,
        on_delete=models.PROTECT,
        related_name='movimientos',
    )
    tipo = models.CharField(max_length=10, choices=TIPO_CHOICES, db_index=True)
    origen_operacion = models.CharField(
        max_length=25,
        choices=ORIGEN_CHOICES,
        default=MANUAL,
        db_index=True,
    )
    cantidad = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        help_text='Las entradas/salidas deben ser positivas; el ajuste es una diferencia firmada.',
    )
    costo_unitario = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0'))],
    )
    fecha = models.DateTimeField(default=timezone.now, db_index=True)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='movimientos_inventario',
    )
    proveedor = models.ForeignKey(
        'almacen.Proveedor',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='movimientos',
    )
    orden_trabajo = models.ForeignKey(
        'Gestion_ot.OrdenTrabajo',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='movimientos_inventario',
    )
    recepcion = models.ForeignKey(
        'almacen.RecepcionCompra',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='movimientos',
    )
    transferencia = models.ForeignKey(
        'almacen.TransferenciaBodega',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='movimientos',
    )
    conteo_fisico = models.ForeignKey(
        'almacen.ConteoFisico',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='movimientos',
    )
    documento_referencia = models.CharField(max_length=150, blank=True)
    observaciones = models.TextField(blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    objects = MovimientoInventarioQuerySet.as_manager()

    class Meta:
        ordering = ['-fecha', '-pk']
        constraints = [
            models.CheckConstraint(
                check=models.Q(tipo__in=['ENTRADA', 'SALIDA', 'AJUSTE']),
                name='almacen_movimiento_tipo_valido',
            ),
            models.CheckConstraint(
                check=(
                    models.Q(tipo='AJUSTE', cantidad__gt=0)
                    | models.Q(tipo='AJUSTE', cantidad__lt=0)
                    | models.Q(tipo__in=['ENTRADA', 'SALIDA'], cantidad__gt=0)
                ),
                name='almacen_movimiento_cantidad_valida',
            ),
            models.CheckConstraint(
                check=models.Q(costo_unitario__gte=0),
                name='almacen_movimiento_costo_no_negativo',
            ),
        ]
        verbose_name = 'movimiento de inventario'
        verbose_name_plural = 'movimientos de inventario'

    def __str__(self):
        return f'{self.get_tipo_display()} {self.cantidad} {self.producto.unidad_medida} - {self.producto}'

    def clean(self):
        super().clean()
        if self._state.adding and self.bodega_id is None:
            self.bodega = Bodega.obtener_principal()
        errors = {}
        if (
            self.cantidad is not None
            and self.tipo in (self.ENTRADA, self.SALIDA)
            and self.cantidad <= 0
        ):
            errors['cantidad'] = 'La cantidad de una entrada o salida debe ser mayor que cero.'
        elif (
            self.cantidad is not None
            and self.tipo == self.AJUSTE
            and self.cantidad == 0
        ):
            errors['cantidad'] = 'Un ajuste debe representar una diferencia distinta de cero.'
        if self.costo_unitario is not None and self.costo_unitario < 0:
            errors['costo_unitario'] = 'El costo unitario no puede ser negativo.'
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError('Los movimientos de inventario son inmutables; registre un movimiento inverso para corregirlos.')
        if self.bodega_id is None:
            self.bodega = Bodega.obtener_principal()
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Los movimientos de inventario no se pueden eliminar; registre un movimiento inverso para corregirlos.')


class Proveedor(models.Model):
    nombre = models.CharField(max_length=180)
    nit = models.CharField(max_length=40, blank=True, db_index=True)
    contacto_nombre = models.CharField(max_length=120, blank=True)
    telefono = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    ciudad = models.CharField(max_length=80, blank=True)
    categoria_suministro = models.CharField(max_length=80, blank=True)
    notas = models.TextField(blank=True)
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['nombre', 'pk']

    def __str__(self):
        return self.nombre


class RecepcionCompra(models.Model):
    consecutivo = models.CharField(max_length=40, unique=True, blank=True)
    proveedor = models.ForeignKey(
        Proveedor,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='recepciones',
    )
    bodega_destino = models.ForeignKey(
        Bodega,
        on_delete=models.PROTECT,
        related_name='recepciones',
    )
    numero_factura = models.CharField(max_length=100, blank=True)
    fecha_compra = models.DateField(default=timezone.localdate)
    archivo_soporte = models.FileField(
        upload_to='almacen/facturas/',
        storage=GoogleDriveMediaStorage(),
        blank=True,
        null=True,
        validators=[
            FileExtensionValidator(
                allowed_extensions=('jpg', 'jpeg', 'png', 'pdf'),
            ),
        ],
    )
    es_compra_campo = models.BooleanField(default=False)
    orden_trabajo = models.ForeignKey(
        'Gestion_ot.OrdenTrabajo',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='compras_almacen',
    )
    observaciones = models.TextField(blank=True)
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='recepciones_registradas',
    )
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-fecha_compra', '-pk']

    def __str__(self):
        return self.consecutivo

    def save(self, *args, **kwargs):
        if not self.consecutivo:
            prefijo = 'REC-'
            consecutivos = type(self).objects.filter(
                consecutivo__startswith=prefijo,
            ).values_list('consecutivo', flat=True)
            consecutivo = max(
                (
                    int(valor[len(prefijo):])
                    for valor in consecutivos
                    if valor[len(prefijo):].isdigit()
                ),
                default=0,
            ) + 1
            self.consecutivo = f'{prefijo}{consecutivo:04d}'
            while type(self).objects.filter(consecutivo=self.consecutivo).exists():
                consecutivo += 1
                self.consecutivo = f'{prefijo}{consecutivo:04d}'
        super().save(*args, **kwargs)


class DetalleRecepcionCompra(models.Model):
    recepcion = models.ForeignKey(
        RecepcionCompra,
        on_delete=models.CASCADE,
        related_name='detalles',
    )
    producto = models.ForeignKey(Producto, on_delete=models.PROTECT)
    cantidad = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        validators=[MinValueValidator(Decimal('0.001'))],
    )
    costo_unitario = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0'))],
    )

    class Meta:
        ordering = ['pk']


class TransferenciaBodega(models.Model):
    consecutivo = models.CharField(max_length=40, unique=True, blank=True)
    bodega_origen = models.ForeignKey(
        Bodega,
        on_delete=models.PROTECT,
        related_name='transferencias_origen',
    )
    bodega_destino = models.ForeignKey(
        Bodega,
        on_delete=models.PROTECT,
        related_name='transferencias_destino',
    )
    responsable_recibe = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='transferencias_recibidas',
    )
    observaciones = models.TextField(blank=True)
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='transferencias_registradas',
    )
    fecha = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-fecha', '-pk']

    def __str__(self):
        return self.consecutivo

    def clean(self):
        super().clean()
        if (
            self.bodega_origen_id is not None
            and self.bodega_origen_id == self.bodega_destino_id
        ):
            raise ValidationError({
                'bodega_destino': 'La bodega de destino debe ser diferente a la de origen.',
            })

    def save(self, *args, **kwargs):
        self.full_clean()
        if not self.consecutivo:
            prefijo = 'TRF-'
            consecutivos = type(self).objects.filter(
                consecutivo__startswith=prefijo,
            ).values_list('consecutivo', flat=True)
            consecutivo = max(
                (
                    int(valor[len(prefijo):])
                    for valor in consecutivos
                    if valor[len(prefijo):].isdigit()
                ),
                default=0,
            ) + 1
            self.consecutivo = f'{prefijo}{consecutivo:04d}'
            while type(self).objects.filter(consecutivo=self.consecutivo).exists():
                consecutivo += 1
                self.consecutivo = f'{prefijo}{consecutivo:04d}'
        super().save(*args, **kwargs)


class DetalleTransferenciaBodega(models.Model):
    transferencia = models.ForeignKey(
        TransferenciaBodega,
        on_delete=models.CASCADE,
        related_name='detalles',
    )
    producto = models.ForeignKey(Producto, on_delete=models.PROTECT)
    cantidad = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        validators=[MinValueValidator(Decimal('0.001'))],
    )
    costo_unitario_aplicado = models.DecimalField(
        max_digits=14,
        decimal_places=2,
    )

    class Meta:
        ordering = ['pk']


class ConteoFisico(models.Model):
    BORRADOR = 'BORRADOR'
    APLICADO = 'APLICADO'
    ANULADO = 'ANULADO'
    ESTADO_CHOICES = [
        (BORRADOR, 'Borrador'),
        (APLICADO, 'Aplicado'),
        (ANULADO, 'Anulado'),
    ]

    consecutivo = models.CharField(max_length=40, unique=True, blank=True)
    bodega = models.ForeignKey(
        Bodega,
        on_delete=models.PROTECT,
        related_name='conteos_fisicos',
    )
    estado = models.CharField(
        max_length=15,
        choices=ESTADO_CHOICES,
        default=BORRADOR,
        db_index=True,
    )
    motivo = models.CharField(max_length=200)
    observaciones = models.TextField(blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='conteos_fisicos_creados',
    )
    aplicado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='conteos_fisicos_aplicados',
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    aplicado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-creado_en', '-pk']

    def __str__(self):
        return self.consecutivo

    def save(self, *args, **kwargs):
        if not self.consecutivo:
            prefijo = 'CNT-'
            consecutivos = type(self).objects.filter(
                consecutivo__startswith=prefijo,
            ).values_list('consecutivo', flat=True)
            consecutivo = max(
                (
                    int(valor[len(prefijo):])
                    for valor in consecutivos
                    if valor[len(prefijo):].isdigit()
                ),
                default=0,
            ) + 1
            self.consecutivo = f'{prefijo}{consecutivo:04d}'
            while type(self).objects.filter(consecutivo=self.consecutivo).exists():
                consecutivo += 1
                self.consecutivo = f'{prefijo}{consecutivo:04d}'
        super().save(*args, **kwargs)


class DetalleConteoFisico(models.Model):
    conteo = models.ForeignKey(
        ConteoFisico,
        on_delete=models.CASCADE,
        related_name='detalles',
    )
    producto = models.ForeignKey(Producto, on_delete=models.PROTECT)
    stock_sistema = models.DecimalField(max_digits=14, decimal_places=3)
    stock_fisico = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        validators=[MinValueValidator(Decimal('0'))],
    )
    contado = models.BooleanField(default=False)
    diferencia = models.DecimalField(max_digits=14, decimal_places=3)
    costo_unitario = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        ordering = ['pk']
        constraints = [
            models.UniqueConstraint(
                fields=['conteo', 'producto'],
                name='almacen_producto_unico_por_conteo',
            ),
        ]
