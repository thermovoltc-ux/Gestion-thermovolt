from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model

from gestion_mantenimiento.Gestion_ot.models import Material, OrdenTrabajo

from .models import (
    Bodega,
    ConteoFisico,
    CategoriaProducto,
    HerramientaUnidad,
    MovimientoInventario,
    Producto,
    Proveedor,
    RecepcionCompra,
    TransferenciaBodega,
)


class HerramientaAsignacionForm(forms.Form):
    tecnico = forms.ModelChoiceField(
        queryset=get_user_model().objects.none(),
        widget=forms.Select(attrs={'class': 'form-control'}),
        label='Técnico',
    )
    observaciones = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        label='Observaciones',
    )
    modalidad_entrega = forms.ChoiceField(
        choices=[
            ('', 'Usar modalidad configurada'),
            *HerramientaUnidad.MODALIDAD_CHOICES,
        ],
        required=False,
        widget=forms.Select(attrs={'class': 'form-control'}),
        label='Modalidad',
    )
    orden_trabajo = forms.ModelChoiceField(
        queryset=OrdenTrabajo.objects.none(),
        required=False,
        empty_label='Sin OT vinculada',
        widget=forms.Select(attrs={'class': 'form-control'}),
        label='Orden de trabajo',
    )
    fecha_compromiso_devolucion = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={
            'class': 'form-control',
            'type': 'date',
        }),
        label='Fecha compromiso de devolución',
    )
    condicion_entrega = forms.ChoiceField(
        choices=[
            ('', 'Usar condición física actual'),
            *HerramientaUnidad.CONDICION_CHOICES,
        ],
        required=False,
        widget=forms.Select(attrs={'class': 'form-control'}),
        label='Condición al entregar',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['tecnico'].queryset = get_user_model().objects.filter(
            is_active=True,
        ).order_by('first_name', 'last_name', 'username')
        self.fields['tecnico'].empty_label = 'Selecciona un técnico'
        self.fields['orden_trabajo'].queryset = OrdenTrabajo.objects.filter(
            estado__nombre='en proceso',
        ).select_related('solicitud').order_by('-pk')


class HerramientaDevolucionForm(forms.Form):
    condicion_devolucion = forms.ChoiceField(
        choices=[
            ('', 'Sin cambio de condición'),
            *HerramientaUnidad.CONDICION_CHOICES,
        ],
        required=False,
        widget=forms.Select(attrs={'class': 'form-control'}),
        label='Condición al devolver',
    )
    bodega_destino = forms.ModelChoiceField(
        queryset=Bodega.objects.none(),
        required=False,
        empty_label='Conservar bodega actual',
        widget=forms.Select(attrs={'class': 'form-control'}),
        label='Bodega de destino',
    )
    enviar_a_reparacion = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        label='Enviar a reparación',
    )
    observaciones = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        label='Observaciones de devolución',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['bodega_destino'].queryset = Bodega.objects.filter(
            activa=True,
        ).order_by('tipo', 'nombre', 'codigo')


class HerramientaCreacionForm(forms.ModelForm):
    bodega = forms.ModelChoiceField(
        queryset=Bodega.objects.none(),
        required=False,
        empty_label='Bodega Principal',
        widget=forms.Select(attrs={'class': 'form-control'}),
        label='Bodega',
    )

    class Meta:
        model = HerramientaUnidad
        fields = [
            'producto',
            'identificador_unico',
            'marca',
            'modelo',
            'numero_serie',
            'bodega',
            'ubicacion_estante',
            'modalidad_uso',
            'condicion_fisica',
            'costo_adquisicion',
            'fecha_compra',
            'observaciones',
        ]
        widgets = {
            'producto': forms.HiddenInput(),
            'identificador_unico': forms.TextInput(attrs={
                'class': 'form-control',
                'maxlength': '100',
                'autocomplete': 'off',
            }),
            'observaciones': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
            }),
            'marca': forms.TextInput(attrs={'class': 'form-control'}),
            'modelo': forms.TextInput(attrs={'class': 'form-control'}),
            'numero_serie': forms.TextInput(attrs={'class': 'form-control'}),
            'ubicacion_estante': forms.TextInput(attrs={'class': 'form-control'}),
            'modalidad_uso': forms.Select(attrs={'class': 'form-control'}),
            'condicion_fisica': forms.Select(attrs={'class': 'form-control'}),
            'costo_adquisicion': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '0',
                'step': '0.01',
            }),
            'fecha_compra': forms.DateInput(attrs={
                'class': 'form-control',
                'type': 'date',
            }),
        }
        labels = {
            'producto': 'Producto',
            'identificador_unico': 'Identificador único',
            'observaciones': 'Observaciones',
            'marca': 'Marca',
            'modelo': 'Modelo',
            'numero_serie': 'Número de serie',
            'bodega': 'Bodega',
            'ubicacion_estante': 'Ubicación / estante',
            'modalidad_uso': 'Modalidad de uso',
            'condicion_fisica': 'Condición física',
            'costo_adquisicion': 'Costo de adquisición',
            'fecha_compra': 'Fecha de compra',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['bodega'].queryset = Bodega.objects.filter(
            activa=True,
        ).order_by('tipo', 'nombre', 'codigo')
        if 'producto' in self.fields:
            self.fields['producto'].queryset = Producto.objects.select_related(
                'categoria',
            ).order_by('nombre', 'codigo')
            self.fields['producto'].empty_label = 'Selecciona un producto'
        for field_name in (
            'modalidad_uso',
            'condicion_fisica',
            'costo_adquisicion',
        ):
            self.fields[field_name].required = False

    def clean_bodega(self):
        return (
            self.cleaned_data.get('bodega')
            or (self.instance.bodega if self.instance.pk else None)
            or Bodega.obtener_principal()
        )


class HerramientaEdicionForm(HerramientaCreacionForm):
    class Meta(HerramientaCreacionForm.Meta):
        fields = [
            'marca',
            'modelo',
            'numero_serie',
            'bodega',
            'ubicacion_estante',
            'modalidad_uso',
            'condicion_fisica',
            'costo_adquisicion',
            'fecha_compra',
            'observaciones',
        ]


class HerramientaEstadoForm(forms.Form):
    estado = forms.ChoiceField(
        choices=[
            (HerramientaUnidad.EN_REPARACION, 'Enviar a reparación'),
            (HerramientaUnidad.DISPONIBLE, 'Reincorporar como disponible'),
            (HerramientaUnidad.BAJA, 'Dar de baja'),
        ],
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    condicion_fisica = forms.ChoiceField(
        choices=[
            ('', 'Conservar condición actual'),
            *HerramientaUnidad.CONDICION_CHOICES,
        ],
        required=False,
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    motivo = forms.CharField(
        required=False,
        max_length=1000,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 2,
            'maxlength': 1000,
        }),
    )
    observaciones = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
    )

    def clean(self):
        cleaned_data = super().clean()
        if (
            cleaned_data.get('estado') == HerramientaUnidad.BAJA
            and not cleaned_data.get('motivo', '').strip()
        ):
            self.add_error('motivo', 'Indica el motivo de la baja.')
        return cleaned_data


class ProductoForm(forms.ModelForm):
    nombre_material = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
        label='Nombre del material asociado',
    )
    costo_base = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal('0'),
        required=False,
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'min': '0',
            'step': '0.01',
        }),
    )
    precio_venta_sugerido = forms.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal('0'),
        required=False,
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'min': '0',
            'step': '0.01',
        }),
    )

    class Meta:
        model = Producto
        fields = [
            'codigo',
            'nombre',
            'tipo_producto',
            'categoria',
            'unidad_medida',
            'marca',
            'modelo_referencia',
            'ubicacion_estante',
            'stock_minimo',
            'stock_maximo',
            'notas_tecnicas',
            'activo',
            'material_asociado',
        ]
        widgets = {
            'codigo': forms.TextInput(attrs={'class': 'form-control'}),
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'tipo_producto': forms.Select(attrs={'class': 'form-control'}),
            'categoria': forms.Select(attrs={'class': 'form-control'}),
            'unidad_medida': forms.TextInput(attrs={'class': 'form-control'}),
            'marca': forms.TextInput(attrs={'class': 'form-control'}),
            'modelo_referencia': forms.TextInput(attrs={'class': 'form-control'}),
            'ubicacion_estante': forms.TextInput(attrs={'class': 'form-control'}),
            'stock_minimo': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '0',
                'step': '0.001',
            }),
            'stock_maximo': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '0',
                'step': '0.001',
            }),
            'notas_tecnicas': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
            }),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'material_asociado': forms.Select(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['tipo_producto'].required = False
        self.initial.setdefault(
            'tipo_producto',
            self.instance.tipo_producto or Producto.REPUESTO,
        )
        self.fields['material_asociado'].queryset = Material.objects.order_by(
            'nombre',
            'codigo',
        )
        self.fields['material_asociado'].required = False
        material = self.instance.material_asociado if self.instance.pk else None
        if material:
            self.initial.setdefault('nombre_material', material.nombre)
            self.initial.setdefault('costo_base', material.costo_base)
            self.initial.setdefault(
                'precio_venta_sugerido',
                material.precio_venta_sugerido,
            )

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data.get('tipo_producto'):
            cleaned_data['tipo_producto'] = (
                self.instance.tipo_producto or Producto.REPUESTO
            )
        if cleaned_data.get('material_asociado'):
            for field_name in (
                'nombre_material',
                'costo_base',
                'precio_venta_sugerido',
            ):
                field_value = cleaned_data.get(field_name)
                if (
                    field_value is None
                    or (field_name == 'nombre_material' and not field_value.strip())
                ):
                    self.add_error(
                        field_name,
                        'Este campo es obligatorio para el material asociado.',
                    )
        return cleaned_data


class ProductoRapidoForm(forms.ModelForm):
    class Meta:
        model = Producto
        fields = [
            'nombre',
            'tipo_producto',
            'unidad_medida',
            'stock_minimo',
            'material_asociado',
        ]
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'tipo_producto': forms.Select(attrs={'class': 'form-control'}),
            'unidad_medida': forms.TextInput(attrs={'class': 'form-control'}),
            'stock_minimo': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '0',
                'step': '0.001',
            }),
            'material_asociado': forms.Select(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['material_asociado'].queryset = Material.objects.order_by(
            'nombre',
            'codigo',
        )
        self.fields['material_asociado'].required = False

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get('material_asociado') or not cleaned_data.get('nombre'):
            return cleaned_data

        coincidencias = Material.objects.filter(
            nombre__iexact=cleaned_data['nombre'].strip(),
            producto_almacen__isnull=True,
        )
        if coincidencias.count() == 1:
            cleaned_data['material_asociado'] = coincidencias.first()
        return cleaned_data

    def save(self, commit=True):
        producto = super().save(commit=False)
        nombre_categoria = (
            'Herramientas'
            if producto.tipo_producto == Producto.HERRAMIENTA
            else 'Repuestos'
        )
        producto.categoria, _ = CategoriaProducto.objects.get_or_create(
            nombre=nombre_categoria,
        )
        if commit:
            producto.save()
            self.save_m2m()
        return producto


class ProductoHerramientaRapidaForm(forms.ModelForm):
    class Meta:
        model = Producto
        fields = ['nombre', 'tipo_producto', 'unidad_medida']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'tipo_producto': forms.Select(attrs={'class': 'form-control'}),
            'unidad_medida': forms.TextInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['tipo_producto'].choices = [
            (Producto.HERRAMIENTA, 'Herramienta'),
        ]
        self.initial.setdefault('tipo_producto', Producto.HERRAMIENTA)

    def save(self, commit=True):
        producto = super().save(commit=False)
        producto.categoria, _ = CategoriaProducto.objects.get_or_create(
            nombre='Herramientas',
        )
        if commit:
            producto.save()
            self.save_m2m()
        return producto


class MovimientoInventarioForm(forms.ModelForm):
    class Meta:
        model = MovimientoInventario
        fields = [
            'producto',
            'cantidad',
            'costo_unitario',
            'documento_referencia',
            'observaciones',
        ]
        widgets = {
            'producto': forms.HiddenInput(),
            'cantidad': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '0.001',
                'step': '0.001',
            }),
            'costo_unitario': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': '0',
                'step': '0.01',
            }),
            'documento_referencia': forms.TextInput(attrs={
                'class': 'form-control',
                'maxlength': '150',
                'placeholder': 'Factura, remisión u otro soporte',
            }),
            'observaciones': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
            }),
        }

    def __init__(self, *args, tipo, **kwargs):
        super().__init__(*args, **kwargs)
        self.tipo = tipo
        self.fields['producto'].queryset = self.fields['producto'].queryset.order_by(
            'nombre',
            'codigo',
        )
        self.fields['producto'].empty_label = 'Selecciona un producto'
        self.fields['costo_unitario'].required = tipo == MovimientoInventario.ENTRADA


class ProveedorForm(forms.ModelForm):
    class Meta:
        model = Proveedor
        fields = [
            'nombre',
            'nit',
            'contacto_nombre',
            'telefono',
            'email',
            'ciudad',
            'categoria_suministro',
            'notas',
            'activo',
        ]
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'nit': forms.TextInput(attrs={'class': 'form-control'}),
            'contacto_nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'telefono': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'ciudad': forms.TextInput(attrs={'class': 'form-control'}),
            'categoria_suministro': forms.TextInput(attrs={'class': 'form-control'}),
            'notas': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class BodegaForm(forms.ModelForm):
    class Meta:
        model = Bodega
        fields = ['nombre', 'ubicacion_fisica', 'activa']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'ubicacion_fisica': forms.TextInput(attrs={'class': 'form-control'}),
            'activa': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class RecepcionCompraForm(forms.ModelForm):
    class Meta:
        model = RecepcionCompra
        fields = [
            'proveedor',
            'bodega_destino',
            'numero_factura',
            'fecha_compra',
            'archivo_soporte',
            'observaciones',
        ]
        widgets = {
            'proveedor': forms.Select(attrs={'class': 'form-control'}),
            'bodega_destino': forms.Select(attrs={'class': 'form-control'}),
            'numero_factura': forms.TextInput(attrs={'class': 'form-control'}),
            'fecha_compra': forms.DateInput(
                attrs={'class': 'form-control', 'type': 'date'},
                format='%Y-%m-%d',
            ),
            'archivo_soporte': forms.ClearableFileInput(attrs={
                'class': 'form-control',
                'accept': '.pdf,.jpg,.jpeg,.png',
            }),
            'observaciones': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['proveedor'].required = False
        self.fields['proveedor'].queryset = Proveedor.objects.filter(
            activo=True,
        ).order_by('nombre')
        self.fields['bodega_destino'].queryset = Bodega.objects.filter(
            activa=True,
        ).order_by('nombre')


class TransferenciaBodegaForm(forms.ModelForm):
    class Meta:
        model = TransferenciaBodega
        fields = [
            'bodega_origen',
            'bodega_destino',
            'responsable_recibe',
            'observaciones',
        ]
        widgets = {
            'bodega_origen': forms.Select(attrs={'class': 'form-control'}),
            'bodega_destino': forms.Select(attrs={'class': 'form-control'}),
            'responsable_recibe': forms.Select(attrs={'class': 'form-control'}),
            'observaciones': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['responsable_recibe'].required = False
        self.fields['bodega_origen'].queryset = Bodega.objects.filter(
            activa=True,
        ).order_by('nombre')
        self.fields['bodega_destino'].queryset = Bodega.objects.filter(
            activa=True,
        ).order_by('nombre')
        self.fields['responsable_recibe'].queryset = get_user_model().objects.filter(
            is_active=True,
        ).order_by('first_name', 'last_name', 'username')

    def clean(self):
        cleaned_data = super().clean()
        origen = cleaned_data.get('bodega_origen')
        destino = cleaned_data.get('bodega_destino')
        if origen and destino and origen.pk == destino.pk:
            self.add_error(
                'bodega_destino',
                'La bodega de destino debe ser diferente a la de origen.',
            )
        return cleaned_data


class ConteoFisicoForm(forms.ModelForm):
    class Meta:
        model = ConteoFisico
        fields = ['bodega', 'motivo', 'observaciones']
        widgets = {
            'bodega': forms.Select(attrs={'class': 'form-control'}),
            'motivo': forms.TextInput(attrs={'class': 'form-control'}),
            'observaciones': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['bodega'].queryset = Bodega.objects.filter(
            activa=True,
        ).order_by('nombre')
