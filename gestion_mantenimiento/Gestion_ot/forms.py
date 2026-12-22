from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.utils import timezone
from django.contrib.auth.models import User
from django.forms import inlineformset_factory
from decimal import Decimal
from gestion_mantenimiento.almacen.models import Bodega, Producto, Proveedor
from .models import (
    OrdenTrabajo,
    Estado,
    CierreOt,
    PlanMantenimiento,
    ActividadMantenimiento,
    TareaMantenimiento,
    CierreOtActividad,
    Material,
    MaterialOT,
    MATERIALOT_FACTURA_ALLOWED_EXTENSIONS,
)

# Formulario para OrdenTrabajo
class OrdenTrabajoForm(forms.ModelForm):
    tecnico_asignado = forms.ModelChoiceField(
        queryset=User.objects.filter(groups__name='Tecnico'),
        required=True,
        label="Nombre del Técnico"
    )

    class Meta:
        model = OrdenTrabajo
        fields = [
            'solicitud', 'tecnico_asignado', 'fecha_actividad', 'estado', 
            
        ]
        widgets = {
            'fecha_actividad': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def clean_fecha_actividad(self):
        fecha_actividad = self.cleaned_data.get('fecha_actividad')
        if fecha_actividad and timezone.is_naive(fecha_actividad):
            fecha_actividad = timezone.make_aware(fecha_actividad, timezone.get_current_timezone())
        return fecha_actividad

class CierreOtForm(forms.ModelForm):
    causa_falla = forms.CharField(
        required=False,
        widget=forms.TextInput(),
        label="Causa de la falla"
    )
    firma_digital = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'hidden': 'hidden'}),
        label="Firma Digital"
    )
    firma_receptor = forms.CharField(
        required=False,
        widget=forms.HiddenInput(),
        label="Firma Receptor"
    )
    se_soluciono = forms.BooleanField(
        required=False,
        widget=forms.RadioSelect(choices=[(True, 'Sí'), (False, 'No')]),
        label="¿Se solucionó la falla?"
    )

    class Meta:
        model = CierreOt
        fields = [
            'tipo_mantenimiento', 'materiales_utilizados', 'correo_tecnico',
            'descripcion_falla', 'fecha_inicio_actividad', 'observaciones',
            'nombre_tecnico', 'causa_falla', 'hora_inicio', 'documento_tecnico',
            'tipo_intervencion', 'hora_fin', 'firma_digital', 'firma_receptor', 'se_soluciono',
            'nombre_receptor', 'documento_receptor'
        ]
        widgets = {
            'fecha_inicio_actividad': forms.DateInput(attrs={'type': 'date'}),
            'hora_inicio': forms.TimeInput(attrs={'type': 'time'}),
            'hora_fin': forms.TimeInput(attrs={'type': 'time'}),
        }



class CierreOtFacturacionForm(forms.ModelForm):
    valor_mano_obra = forms.DecimalField(
        required=False,
        min_value=Decimal('0'),
        max_digits=12,
        decimal_places=2,
        widget=forms.NumberInput(attrs={'min': '0', 'step': '0.01'}),
        label='Valor cobrado por mano de obra / servicios prestados',
    )
    class Meta:
        model = CierreOt
        fields = ['valor_mano_obra']

    def clean_valor_mano_obra(self):
        return self.cleaned_data.get('valor_mano_obra') or Decimal('0.00')


class MaterialOTAdminForm(forms.ModelForm):
    cantidad = forms.DecimalField(
        min_value=Decimal('0.01'),
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(attrs={'min': '0.01', 'step': '0.01'}),
    )
    costo_real = forms.DecimalField(
        min_value=Decimal('0'),
        max_digits=12,
        decimal_places=2,
        widget=forms.NumberInput(attrs={'min': '0', 'step': '0.01'}),
    )
    precio_venta_aplicado = forms.DecimalField(
        min_value=Decimal('0'),
        max_digits=14,
        decimal_places=2,
        widget=forms.NumberInput(attrs={'min': '0', 'step': '0.01'}),
    )

    class Meta:
        model = MaterialOT
        fields = ['cantidad', 'costo_real', 'precio_venta_aplicado']


class CierreOtActividadForm(forms.ModelForm):
    actividad = forms.ModelChoiceField(
        queryset=ActividadMantenimiento.objects.all(),
        widget=forms.HiddenInput()
    )
    realizada = forms.BooleanField(required=False, label="Realizada")
    comentario = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Comentario adicional'
        }),
        label="Comentario"
    )

    class Meta:
        model = CierreOtActividad
        fields = ['actividad', 'realizada', 'comentario']

CierreOtActividadFormSet = inlineformset_factory(
    CierreOt,
    CierreOtActividad,
    form=CierreOtActividadForm,
    extra=0,
    can_delete=False
)

class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


# ============================================================================
# FORMULARIOS PARA MANTENIMIENTO PREVENTIVO
# ============================================================================

class PlanMantenimientoForm(forms.ModelForm):
    def __init__(self, *args, scope_ids=None, **kwargs):
        super().__init__(*args, **kwargs)
        from gestion_mantenimiento.Activos.models import Equipo
        equipos = Equipo.objects.all()
        if scope_ids is not None:
            equipos = equipos.filter(ubicacion_id__in=scope_ids)
        self.fields['equipo'].queryset = equipos
        self.fields['equipo'].label_from_instance = lambda obj: obj.display_label
    class Meta:
        model = PlanMantenimiento
        fields = ['equipo', 'nombre', 'descripcion', 'cantidad', 'unidad', 'fecha_inicio', 'activo']
        widgets = {
            'equipo': forms.Select(attrs={'class': 'form-control'}),
            'nombre': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Ej: Lubricación mensual, Inspección trimestral'
            }),
            'descripcion': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'Describe el propósito y detalles del plan'
            }),
            'cantidad': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '1'
            }),
            'unidad': forms.Select(attrs={'class': 'form-control'}),
            'fecha_inicio': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class ActividadMantenimientoForm(forms.ModelForm):
    class Meta:
        model = ActividadMantenimiento
        fields = ['nombre', 'descripcion', 'orden']
        widgets = {
            'nombre': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Nombre de la actividad'
            }),
            'descripcion': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'Instrucciones o detalles'
            }),
            'orden': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '1'
            }),
        }


class ActividadMantenimientoFormSet(forms.BaseInlineFormSet):
    """FormSet para manejar múltiples actividades en un plan"""
    pass


class TareaMantenimientoForm(forms.ModelForm):
    class Meta:
        model = TareaMantenimiento
        fields = ['actividad', 'fecha_programada', 'fecha_ejecutada', 'tecnico', 'estado', 'observaciones']
        widgets = {
            'fecha_programada': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'fecha_ejecutada': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date'
            }),
            'tecnico': forms.Select(attrs={'class': 'form-control'}),
            'estado': forms.Select(attrs={'class': 'form-control'}),
            'observaciones': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3
            }),
        }

class ImagenAntesForm(forms.Form):
    imagenes_antes = forms.ImageField(
        widget=MultipleFileInput(attrs={'multiple': True, 'accept': 'image/*'}),
        required=False,
        label="Imágenes Antes",
    )

class ImagenDespuesForm(forms.Form):
    imagenes_despues = forms.ImageField(
        widget=MultipleFileInput(attrs={'multiple': True, 'accept': 'image/*'}),
        required=False,
        label="Imágenes Después",
    )


class MaterialForm(forms.ModelForm):
    costo_base = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal('0'),
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'step': '0.01',
            'min': '0',
        }),
    )

    class Meta:
        model = Material
        fields = ['categoria', 'nombre', 'costo_base']
        widgets = {
            'categoria': forms.Select(attrs={
                'class': 'form-control',
            }),
            'nombre': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Ej: Pulsador Verde',
            }),
        }


class MaterialOTForm(forms.ModelForm):
    producto_almacen = forms.ModelChoiceField(
        queryset=Producto.objects.order_by('nombre', 'codigo'),
        required=False,
        empty_label='Sin descuento de inventario',
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    bodega_origen = forms.ModelChoiceField(
        queryset=Bodega.objects.none(),
        required=False,
        empty_label='Seleccionar automáticamente',
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    cantidad = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal('0.01'),
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'step': '0.01',
            'min': '0.01',
            'value': '1',
        }),
    )
    costo_real = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal('0'),
        required=False,
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'step': '0.01',
            'min': '0',
        }),
    )

    class Meta:
        model = MaterialOT
        fields = [
            'material',
            'producto_almacen',
            'bodega_origen',
            'cantidad',
            'costo_real',
            'foto_factura',
            'observaciones',
        ]
        widgets = {
            'material': forms.Select(attrs={'class': 'form-control'}),
            'foto_factura': forms.FileInput(attrs={
                'class': 'form-control',
                'accept': 'image/*,application/pdf',
            }),
            'observaciones': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'maxlength': '5000',
            }),
        }

    def __init__(self, *args, **kwargs):
        bodegas_queryset = kwargs.pop('bodegas_queryset', None)
        super().__init__(*args, **kwargs)
        self.fields['bodega_origen'].queryset = (
            bodegas_queryset
            if bodegas_queryset is not None
            else Bodega.objects.filter(activa=True)
        ).order_by('tipo', 'nombre', 'codigo')

    def clean(self):
        cleaned_data = super().clean()
        producto = cleaned_data.get('producto_almacen')
        material = cleaned_data.get('material')
        bodega = cleaned_data.get('bodega_origen')
        if bodega and producto is None:
            self.add_error(
                'bodega_origen',
                ValidationError('Selecciona un producto de almacén para indicar la bodega.'),
            )
        if (
            producto
            and producto.material_asociado_id
            and material
            and producto.material_asociado_id != material.pk
        ):
            self.add_error(
                'material',
                ValidationError(
                    'El producto de almacén está asociado a otro material del catálogo.'
                ),
            )
        if (
            producto is None
            and cleaned_data.get('costo_real') is None
        ):
            self.add_error(
                'costo_real',
                ValidationError('Ingresa el costo real si no seleccionas un producto de almacén.'),
            )
        return cleaned_data

    def clean_foto_factura(self):
        archivo = self.cleaned_data.get('foto_factura')
        if archivo:
            extension = archivo.name.rsplit('.', 1)[-1].lower() if '.' in archivo.name else ''
            if extension not in MATERIALOT_FACTURA_ALLOWED_EXTENSIONS:
                extensiones = ', '.join(MATERIALOT_FACTURA_ALLOWED_EXTENSIONS)
                raise ValidationError(
                    f'Selecciona una imagen JPG, JPEG o PNG, o un archivo PDF. '
                    f'Extensiones permitidas: {extensiones}.'
                )
        return archivo


class CompraRapidaCampoOTForm(forms.Form):
    producto = forms.ModelChoiceField(
        queryset=Producto.objects.none(),
        required=False,
        empty_label='Crear repuesto nuevo',
        widget=forms.Select(attrs={'class': 'form-control'}),
        label='Repuesto existente',
    )
    nombre_producto = forms.CharField(
        required=False,
        max_length=150,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'maxlength': 150,
            'autocomplete': 'off',
        }),
        label='Nombre del repuesto nuevo',
    )
    cantidad = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal('0.01'),
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'min': '0.01',
            'step': '0.01',
        }),
    )
    costo_unitario = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal('0'),
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'min': '0',
            'step': '0.01',
        }),
        label='Costo unitario real',
    )
    proveedor = forms.ModelChoiceField(
        queryset=Proveedor.objects.none(),
        required=False,
        empty_label='Sin proveedor',
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    numero_factura = forms.CharField(
        required=False,
        max_length=100,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
        label='Número de factura',
    )
    archivo_soporte = forms.FileField(
        required=False,
        validators=[FileExtensionValidator(
            allowed_extensions=('jpg', 'jpeg', 'png', 'pdf'),
        )],
        widget=forms.ClearableFileInput(attrs={
            'class': 'form-control',
            'accept': 'image/*,application/pdf',
        }),
        label='Foto de factura o soporte',
    )
    observaciones = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'maxlength': 5000,
        }),
    )
    aplicar_margen = forms.BooleanField(
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        label='Aplicar margen estándar',
    )

    def __init__(self, *args, permitir_margen=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.permitir_margen = permitir_margen
        self.fields['producto'].queryset = Producto.objects.filter(
            tipo_producto=Producto.REPUESTO,
            activo=True,
        ).order_by('nombre', 'codigo')
        self.fields['proveedor'].queryset = Proveedor.objects.filter(
            activo=True,
        ).order_by('nombre')

    def clean(self):
        cleaned_data = super().clean()
        producto = cleaned_data.get('producto')
        nombre_producto = (cleaned_data.get('nombre_producto') or '').strip()
        if producto and nombre_producto:
            self.add_error(
                'nombre_producto',
                'Selecciona un repuesto existente o escribe un nombre nuevo, no ambos.',
            )
        elif not producto and not nombre_producto:
            self.add_error(
                'nombre_producto',
                'Selecciona un repuesto existente o escribe el nombre del repuesto nuevo.',
            )
        if not self.permitir_margen:
            cleaned_data['aplicar_margen'] = True
        return cleaned_data


class ServicioOTForm(forms.Form):
    nombre = forms.CharField(max_length=150)
    categoria = forms.ChoiceField(
        choices=[('todos', 'Todos'), *Material.CATEGORIA_CHOICES],
        required=False,
        initial='todos',
    )
    cantidad = forms.DecimalField(
        min_value=Decimal('0.01'),
        max_digits=10,
        decimal_places=2,
    )
    precio_unitario = forms.DecimalField(
        min_value=Decimal('0'),
        max_digits=12,
        decimal_places=2,
    )