from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import IntegrityError, models, transaction
from django.utils import timezone
from django.contrib.auth.models import User
from mptt.models import MPTTModel, TreeForeignKey
from datetime import timedelta
from decimal import Decimal
from dateutil.relativedelta import relativedelta
import re
import unicodedata
import uuid
from .storage import GoogleDriveMediaStorage

MATERIALOT_FACTURA_ALLOWED_EXTENSIONS = ('jpg', 'jpeg', 'png', 'pdf')

# Modelo de Estado
class Estado(models.Model):
    ESTADO_CHOICES = [
        ('solicitado', 'Solicitado'),
        ('en proceso', 'OT en Proceso'),
        ('en revision', 'OT en Revisión'),
        ('finalizada', 'OT Finalizada')
    ]
    nombre = models.CharField(max_length=20, choices=ESTADO_CHOICES, unique=True)

    def __str__(self):
        return self.nombre


# Modelo de OrdenTrabajo
class OrdenTrabajo(models.Model):
    solicitud = models.OneToOneField('solicitudes.Solicitud', on_delete=models.CASCADE, related_name='orden_trabajo', default=1)
    tecnico_asignado = models.CharField(max_length=100)
    fecha_actividad = models.DateTimeField(blank=True, null=True)
    estado = models.ForeignKey(Estado, on_delete=models.SET_NULL, null=True, default=1)  # Referencia al modelo Estado


    def __str__(self):
        return f"OT-{self.solicitud.consecutivo} - {self.tecnico_asignado}"

    @property
    def tecnico_display(self):
        if self.tecnico_asignado:
            return self.tecnico_asignado
        try:
            if self.cierreot.nombre_tecnico:
                return self.cierreot.nombre_tecnico
        except CierreOt.DoesNotExist:
            pass
        return ''

class CierreOt(models.Model):
    ESTADO_FACTURACION_CHOICES = [
        ('sin_prefactura', 'Sin prefactura'),
        ('pendiente', 'Prefactura'),
        ('facturada', 'Facturada'),
    ]

    orden_trabajo = models.OneToOneField(OrdenTrabajo, on_delete=models.CASCADE)
    estado = models.ForeignKey(Estado, on_delete=models.SET_NULL, null=True, default=1)
    estado_facturacion = models.CharField(
        max_length=20,
        choices=ESTADO_FACTURACION_CHOICES,
        default='sin_prefactura',
        db_index=True,
    )
    factura_dian_drive_id = models.CharField(
        max_length=255,
        blank=True,
        null=True,
    )
    tipo_mantenimiento = models.CharField(max_length=255, null=True, blank=True)
    materiales_utilizados = models.TextField(null=True, blank=True)
    correo_tecnico = models.EmailField(null=True, blank=True)
    descripcion_falla = models.TextField(null=True, blank=True)
    fecha_inicio_actividad = models.DateTimeField(null=True, blank=True)
    valor_mano_obra = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
        help_text='Valor total cobrado por servicios prestados / mano de obra.',
    )
    observaciones = models.TextField(null=True, blank=True)
    nombre_tecnico = models.CharField(max_length=255, null=True, blank=True)
    firma_tecnico = models.TextField(null=True, blank=True)  # Firma del técnico en base64
    firma_receptor = models.TextField(null=True, blank=True)  # Firma de la persona que recibe
    nombre_receptor = models.CharField(max_length=255, null=True, blank=True)  # Nombre de la persona que recibe
    documento_receptor = models.CharField(max_length=20, null=True, blank=True)  # Número de documento de la persona que recibe
    causa_falla = models.TextField(null=True, blank=True)
    hora_inicio = models.TimeField(null=True, blank=True)
    hora_fin = models.TimeField(null=True, blank=True)
    documento_tecnico = models.CharField(max_length=20, null=True, blank=True)  # Número de documento del técnico
    tipo_intervencion = models.CharField(max_length=100, null=True, blank=True)
    firma_digital = models.TextField(null=True, blank=True)  # Firma como data URL (base64)
    se_soluciono = models.BooleanField(default=False)  # Si se solucionó la falla

    def clean(self):
        super().clean()
        if self.estado_facturacion == 'facturada' and not self.factura_dian_drive_id:
            raise ValidationError({
                'estado_facturacion': (
                    'No se puede marcar como Facturada sin adjuntar el PDF de la DIAN.'
                )
            })

    def __str__(self):
        return f"OT-{self.orden_trabajo.solicitud.consecutivo} - {self.nombre_tecnico} "


class CierreOtActividad(models.Model):
    cierre_ot = models.ForeignKey(CierreOt, on_delete=models.CASCADE, related_name='actividades_cierre')
    actividad = models.ForeignKey('ActividadMantenimiento', on_delete=models.CASCADE)
    realizada = models.BooleanField(default=False)
    comentario = models.CharField(max_length=255, blank=True, null=True)

    class Meta:
        ordering = ['actividad__orden']

    def __str__(self):
        estado = 'Realizada' if self.realizada else 'Pendiente'
        return f"{self.actividad.nombre} - {estado}"


# Modelo para imágenes asociadas a CierreOt
class ImagenCierreOt(models.Model):
    TIPO_CHOICES = (
        ("antes", "Antes"),
        ("despues", "Después"),
    )
    cierre_ot = models.ForeignKey(CierreOt, on_delete=models.CASCADE, related_name="imagenes")
    imagen = models.ImageField(
        upload_to="cierre_ot/imagenes/",
        storage=GoogleDriveMediaStorage(),
    )
    sha256 = models.CharField(max_length=64, blank=True, default='')
    tipo = models.CharField(max_length=10, choices=TIPO_CHOICES)
    descripcion = models.CharField(max_length=255, blank=True, null=True)

    def __str__(self):
        return f"Imagen {self.tipo} de {self.cierre_ot}"


class InformeDriveArchivo(models.Model):
    """Referencia privada de un PDF generado que se conserva en Google Drive."""
    cierre_ot = models.OneToOneField(CierreOt, on_delete=models.CASCADE, related_name='informe_drive_archivo')
    drive_file_id = models.CharField(max_length=255, unique=True, db_index=True)
    nombre_archivo = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=120, default='application/pdf')
    file_size_bytes = models.BigIntegerField(null=True, blank=True)
    download_token = models.CharField(max_length=64, unique=True, db_index=True)
    download_enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if not self.download_token:
            self.download_token = uuid.uuid4().hex
        super().save(*args, **kwargs)

    def __str__(self):
        return f"InformeDriveArchivo {self.nombre_archivo} - {self.cierre_ot}"


class ProcesoInforme(models.Model):
    PENDIENTE = 'PENDIENTE'
    GUARDANDO = 'GUARDANDO'
    VALIDANDO_ARCHIVOS = 'VALIDANDO_ARCHIVOS'
    GENERANDO_PDF = 'GENERANDO_PDF'
    PDF_LISTO = 'PDF_LISTO'
    ENVIANDO = 'ENVIANDO'
    ENVIADO = 'ENVIADO'
    ERROR = 'ERROR'

    ESTADO_CHOICES = [
        (PENDIENTE, 'Pendiente'),
        (GUARDANDO, 'Guardando'),
        (VALIDANDO_ARCHIVOS, 'Validando archivos'),
        (GENERANDO_PDF, 'Generando PDF'),
        (PDF_LISTO, 'PDF listo'),
        (ENVIANDO, 'Enviando'),
        (ENVIADO, 'Enviado'),
        (ERROR, 'Error'),
    ]

    ACTIVE_STATES = {PENDIENTE, GUARDANDO, VALIDANDO_ARCHIVOS, GENERANDO_PDF, PDF_LISTO, ENVIANDO}
    DEFAULT_REQUIRED_SIGNATURES = ['firma_digital', 'firma_receptor']

    operation_id = models.CharField(max_length=64, unique=True, db_index=True, default=uuid.uuid4)
    cierre_ot = models.ForeignKey(CierreOt, on_delete=models.CASCADE, related_name='procesos_informe')
    estado = models.CharField(max_length=32, choices=ESTADO_CHOICES, default=PENDIENTE, db_index=True)
    intentos = models.PositiveIntegerField(default=0, help_text='Cantidad de intentos de procesamiento')
    mensaje = models.CharField(max_length=255, blank=True, default='Pendiente')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    started_at = models.DateTimeField(blank=True, null=True)
    finished_at = models.DateTimeField(blank=True, null=True)
    last_error = models.TextField(blank=True, null=True)
    expected_images = models.PositiveIntegerField(default=0)
    confirmed_images = models.PositiveIntegerField(default=0)
    required_signatures = models.JSONField(default=list, blank=True)
    pdf_path = models.CharField(max_length=500, blank=True, null=True)
    pdf_size_bytes = models.BigIntegerField(blank=True, null=True)
    email_enviado = models.BooleanField(default=False)
    email_sent_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ['-updated_at']
        constraints = [
            models.UniqueConstraint(
                condition=models.Q(estado__in=['PENDIENTE', 'GUARDANDO', 'VALIDANDO_ARCHIVOS', 'GENERANDO_PDF', 'PDF_LISTO', 'ENVIANDO']),
                fields=['cierre_ot'],
                name='uniq_active_proceso_informe_por_cierre',
            )
        ]

    def save(self, *args, **kwargs):
        if not self.operation_id:
            self.operation_id = uuid.uuid4().hex
        if not self.required_signatures:
            self.required_signatures = self.DEFAULT_REQUIRED_SIGNATURES.copy()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"ProcesoInforme {self.operation_id} - {self.cierre_ot}"

    @property
    def is_active(self):
        return self.estado in self.ACTIVE_STATES and not self.email_enviado

    def set_state(self, estado, mensaje=None, last_error=None, save_fields=None):
        self.estado = estado
        if mensaje is not None:
            self.mensaje = mensaje
        if last_error is not None:
            self.last_error = last_error
        if estado == self.ERROR:
            self.started_at = None
        if estado == self.ENVIADO:
            self.email_enviado = True
            self.email_sent_at = timezone.now()
            self.finished_at = timezone.now()
        if save_fields is None:
            save_fields = ['estado', 'mensaje', 'last_error', 'email_enviado', 'email_sent_at', 'finished_at', 'started_at', 'updated_at']
        self.save(update_fields=[field for field in save_fields if hasattr(self, field)])


# ============================================================================
# MODELOS DE MANTENIMIENTO PREVENTIVO (NUEVOS)
# ============================================================================

class PlanMantenimiento(models.Model):
    """Plan de mantenimiento preventivo asociado a un equipo"""
    UNIDAD_CHOICES = [
        ('dias', 'Días'),
        ('semanas', 'Semanas'),
        ('meses', 'Meses'),
        ('anios', 'Años'),
    ]
    
    equipo = models.ForeignKey('Activos.Equipo', on_delete=models.CASCADE, related_name='planes_mantenimiento')
    nombre = models.CharField(max_length=150)
    descripcion = models.TextField(blank=True, null=True)
    
    # Periodicidad dinámica: cantidad + unidad
    cantidad = models.PositiveIntegerField(default=1, help_text="Cada cuántos períodos se repite")
    unidad = models.CharField(max_length=10, choices=UNIDAD_CHOICES, default='meses')
    
    fecha_inicio = models.DateField()
    proxima_fecha = models.DateField(blank=True, null=True)
    activo = models.BooleanField(default=True)
    
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-fecha_creacion']

    def __str__(self):
        return f"{self.equipo.nombre} — {self.nombre} (Cada {self.cantidad} {self.get_unidad_display()})"
    
    def get_periodo_display(self):
        return f"Cada {self.cantidad} {self.get_unidad_display()}"
    
    def calcular_siguiente_fecha(self, fecha_base=None):
        """Calcula la siguiente fecha de mantenimiento basada en la periodicidad"""
        if fecha_base is None:
            fecha_base = self.proxima_fecha or self.fecha_inicio
        
        if self.unidad == 'dias':
            return fecha_base + timedelta(days=self.cantidad)
        elif self.unidad == 'semanas':
            return fecha_base + timedelta(weeks=self.cantidad)
        elif self.unidad == 'meses':
            return fecha_base + relativedelta(months=self.cantidad)
        elif self.unidad == 'anios':
            return fecha_base + relativedelta(years=self.cantidad)
        return fecha_base
    
    def generar_tareas_automaticas(self, num_tareas=12):
        """
        Genera automáticamente tareas de mantenimiento para los próximos meses
        num_tareas: cantidad de tareas a generar (default 12 = 1 año)
        """
        fecha_actual = self.proxima_fecha or self.fecha_inicio
        
        for i in range(num_tareas):
            # Obtener o crear tarea
            fecha_programada = self.calcular_siguiente_fecha(fecha_actual)
            
            tarea, created = TareaMantenimiento.objects.get_or_create(
                plan=self,
                fecha_programada=fecha_programada,
                defaults={
                    'actividad': self.actividades.first() if self.actividades.exists() else None,
                    'estado': 'pendiente'
                }
            )
            
            if created:
                fecha_actual = fecha_programada
        
        self.proxima_fecha = self.calcular_siguiente_fecha(fecha_actual)
        self.save()


class ActividadMantenimiento(models.Model):
    """Actividades/tareas que componen un plan de mantenimiento"""
    plan = models.ForeignKey(PlanMantenimiento, on_delete=models.CASCADE, related_name='actividades')
    nombre = models.CharField(max_length=150)
    descripcion = models.TextField(blank=True, null=True)
    orden = models.PositiveIntegerField(default=1, help_text="Orden de ejecución")

    class Meta:
        ordering = ['orden']

    def __str__(self):
        return f"{self.plan.nombre} — {self.nombre}"


class TareaMantenimiento(models.Model):
    """Registro de ejecución de una tarea de mantenimiento"""
    ESTADO_CHOICES = [
        ('pendiente', 'Pendiente'),
        ('en_progreso', 'En Progreso'),
        ('completada', 'Completada'),
        ('cancelada', 'Cancelada'),
        ('convertido', 'Convertido a OT'),
    ]
    
    plan = models.ForeignKey(PlanMantenimiento, on_delete=models.CASCADE, related_name='tareas')
    actividad = models.ForeignKey(ActividadMantenimiento, on_delete=models.SET_NULL, null=True, blank=True)
    
    fecha_programada = models.DateField()
    fecha_ejecutada = models.DateField(blank=True, null=True)
    
    tecnico = models.ForeignKey(User, on_delete=models.SET_NULL, blank=True, null=True, related_name='tareas_mantenimiento')
    estado = models.CharField(max_length=15, choices=ESTADO_CHOICES, default='pendiente')
    
    observaciones = models.TextField(blank=True, null=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['fecha_programada']

    def __str__(self):
        return f"Tarea {self.plan.equipo.nombre} — {self.get_estado_display()}"


class Material(models.Model):
    CATEGORIA_CHOICES = [
        ('repuestos', 'Repuestos'),
        ('servicios', 'Servicios'),
        ('maquinaria', 'Maquinaria'),
        ('frio', 'Frío / Refrigeración'),
        ('locativos', 'Locativos'),
    ]
    CATEGORIA_PREFIJOS = {
        'repuestos': 'R',
        'servicios': 'S',
        'maquinaria': 'M',
        'frio': 'F',
        'locativos': 'L',
    }

    codigo = models.CharField(max_length=50, unique=True)
    categoria = models.CharField(
        max_length=20,
        choices=CATEGORIA_CHOICES,
        default='repuestos',
    )
    nombre = models.CharField(max_length=150)
    costo_base = models.DecimalField(max_digits=12, decimal_places=2)
    precio_venta_sugerido = models.DecimalField(max_digits=14, decimal_places=2)

    def generar_codigo(self):
        prefijo = self.CATEGORIA_PREFIJOS.get(self.categoria)
        if not prefijo:
            raise ValueError(f'Categoría de material no válida: {self.categoria}')

        nombre_normalizado = unicodedata.normalize('NFKD', self.nombre)
        nombre_ascii = nombre_normalizado.encode('ascii', 'ignore').decode('ascii')
        palabras = re.findall(r'[A-Z]+', nombre_ascii.upper())
        palabras_utiles = [
            palabra
            for palabra in palabras
            if palabra not in {
                'DE', 'DEL', 'LA', 'LAS', 'EL', 'LOS', 'Y', 'EN',
                'PARA', 'CON', 'POR', 'A',
            }
        ]
        if len(palabras_utiles) >= 2:
            iniciales = ''.join(palabra[0] for palabra in palabras_utiles[:2])
        elif palabras_utiles:
            iniciales = palabras_utiles[0][:3]
        else:
            iniciales = 'GEN'

        base = f'{prefijo}{iniciales}'
        codigos_existentes = type(self).objects.filter(
            categoria=self.categoria,
        ).values_list('codigo', flat=True)
        validos = []
        for codigo_existente in codigos_existentes:
            coincidencia = re.fullmatch(r'[A-Z]{2,4}(\d{3})', codigo_existente)
            if coincidencia:
                validos.append(int(coincidencia.group(1)))

        consecutivo = max(
            (numero for numero in validos if 200 <= numero <= 999),
            default=199,
        ) + 1
        while consecutivo <= 999:
            codigo = f'{base}{consecutivo:03d}'
            if not type(self).objects.filter(codigo=codigo).exists():
                return codigo
            consecutivo += 1

        for consecutivo in range(200, 1000):
            codigo = f'{base}{consecutivo:03d}'
            if not type(self).objects.filter(codigo=codigo).exists():
                return codigo

        raise ValueError('Se alcanzó el máximo de consecutivos disponibles para materiales.')

    def save(self, *args, **kwargs):
        if not self._state.adding or self.codigo:
            return super().save(*args, **kwargs)

        while True:
            self.codigo = self.generar_codigo()
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError:
                if type(self).objects.filter(codigo=self.codigo).exists():
                    self.codigo = ''
                    continue
                raise

    def __str__(self):
        return f"{self.codigo} - {self.nombre}"


class MaterialOT(models.Model):
    orden_trabajo = models.ForeignKey(
        OrdenTrabajo,
        on_delete=models.CASCADE,
        related_name='materiales',
    )
    material = models.ForeignKey(
        Material,
        on_delete=models.PROTECT,
        related_name='usos_en_ordenes',
    )
    producto_almacen = models.ForeignKey(
        'almacen.Producto',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='usos_en_ordenes',
    )
    bodega_origen = models.ForeignKey(
        'almacen.Bodega',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='consumos_ot',
    )
    nombre_snapshot = models.CharField(max_length=150, blank=True)
    codigo_snapshot = models.CharField(max_length=50, blank=True)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    costo_real = models.DecimalField(max_digits=12, decimal_places=2)
    foto_factura = models.FileField(
        upload_to='materiales/facturas/',
        blank=True,
        null=True,
        storage=GoogleDriveMediaStorage(),
        validators=[
            FileExtensionValidator(
                allowed_extensions=MATERIALOT_FACTURA_ALLOWED_EXTENSIONS,
            ),
        ],
    )
    fecha_registro = models.DateTimeField(auto_now_add=True)
    precio_venta_aplicado = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )
    observaciones = models.TextField(
        blank=True,
        null=True,
        help_text='Ej: Los primeros 2 ítems son para esta OT, el resto fue para otra',
    )

    def __str__(self):
        material = self.nombre_snapshot or self.material.nombre
        codigo = self.codigo_snapshot or self.material.codigo
        return f"{codigo} - {material} x {self.cantidad} - OT-{self.orden_trabajo_id}"

    @property
    def nombre_historico(self):
        return self.nombre_snapshot or self.material.nombre

    @property
    def codigo_historico(self):
        return self.codigo_snapshot or self.material.codigo

    def save(self, *args, **kwargs):
        if self._state.adding:
            if not self.nombre_snapshot:
                self.nombre_snapshot = self.material.nombre
            if not self.codigo_snapshot:
                self.codigo_snapshot = self.material.codigo
        return super().save(*args, **kwargs)


class ServicioOT(models.Model):
    orden_trabajo = models.ForeignKey(
        OrdenTrabajo,
        on_delete=models.CASCADE,
        related_name='servicios_facturados',
    )
    nombre = models.CharField(max_length=150)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    precio_unitario = models.DecimalField(max_digits=12, decimal_places=2)
    fecha_registro = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['fecha_registro', 'pk']

    @property
    def total(self):
        return (self.cantidad * self.precio_unitario).quantize(Decimal('0.01'))

    def __str__(self):
        return f"{self.nombre} x {self.cantidad} - OT-{self.orden_trabajo_id}"


# ============================================================================
# SIGNALS PARA GENERACIÓN AUTOMÁTICA
# ============================================================================

from django.db.models.signals import post_save
from django.dispatch import receiver

@receiver(post_save, sender=PlanMantenimiento)
def generar_tareas_plan(sender, instance, created, **kwargs):
    """
    Cuando se crea o actualiza un plan, genera automáticamente las tareas
    """
    if created:
        # Generar 12 tareas iniciales (1 año aproximadamente)
        instance.generar_tareas_automaticas(num_tareas=12)