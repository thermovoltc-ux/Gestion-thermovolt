from django.contrib import admin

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
    Proveedor,
    RecepcionCompra,
    TransferenciaBodega,
)


@admin.register(Bodega)
class BodegaAdmin(admin.ModelAdmin):
    list_display = ['codigo', 'nombre', 'tipo', 'responsable', 'activa', 'es_principal']
    list_filter = ['tipo', 'activa', 'es_principal']
    search_fields = ['codigo', 'nombre', 'responsable__username']


@admin.register(CategoriaProducto)
class CategoriaProductoAdmin(admin.ModelAdmin):
    list_display = ['nombre', 'descripcion']
    search_fields = ['nombre', 'descripcion']


@admin.register(Producto)
class ProductoAdmin(admin.ModelAdmin):
    list_display = ['codigo', 'nombre', 'categoria', 'unidad_medida', 'stock_minimo', 'stock']
    list_filter = ['categoria', 'unidad_medida']
    search_fields = ['codigo', 'nombre']
    readonly_fields = ['stock']
    ordering = ['nombre', 'codigo']


@admin.register(HerramientaUnidad)
class HerramientaUnidadAdmin(admin.ModelAdmin):
    list_display = [
        'identificador_unico',
        'producto',
        'estado',
        'tecnico_asignado',
        'fecha_asignacion',
    ]
    list_filter = ['estado', 'producto__categoria']
    search_fields = [
        'identificador_unico',
        'producto__codigo',
        'producto__nombre',
        'tecnico_asignado__username',
    ]


@admin.register(HistorialHerramienta)
class HistorialHerramientaAdmin(admin.ModelAdmin):
    list_display = [
        'herramienta',
        'tecnico',
        'fecha_asignacion',
        'fecha_devolucion',
    ]
    list_filter = ['fecha_asignacion', 'fecha_devolucion']
    search_fields = [
        'herramienta__identificador_unico',
        'herramienta__producto__nombre',
        'tecnico__username',
    ]
    readonly_fields = [
        'herramienta',
        'tecnico',
        'fecha_asignacion',
        'fecha_devolucion',
        'observaciones',
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MovimientoInventario)
class MovimientoInventarioAdmin(admin.ModelAdmin):
    list_display = [
        'fecha',
        'producto',
        'bodega',
        'tipo',
        'origen_operacion',
        'cantidad',
        'costo_unitario',
        'usuario',
        'documento_referencia',
    ]
    list_filter = ['tipo', 'origen_operacion', 'fecha', 'bodega', 'producto__categoria']
    search_fields = ['producto__codigo', 'producto__nombre', 'documento_referencia', 'usuario__username']
    date_hierarchy = 'fecha'
    ordering = ['-fecha', '-pk']

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Proveedor)
class ProveedorAdmin(admin.ModelAdmin):
    list_display = ['nombre', 'nit', 'ciudad', 'activo']
    list_filter = ['activo', 'ciudad']
    search_fields = ['nombre', 'nit', 'contacto_nombre', 'email']


@admin.register(RecepcionCompra)
class RecepcionCompraAdmin(admin.ModelAdmin):
    list_display = [
        'consecutivo',
        'fecha_compra',
        'proveedor',
        'bodega_destino',
        'es_compra_campo',
        'registrado_por',
    ]
    list_filter = ['es_compra_campo', 'fecha_compra', 'bodega_destino']
    search_fields = ['consecutivo', 'numero_factura', 'proveedor__nombre']
    readonly_fields = ['consecutivo', 'creado_en']


@admin.register(DetalleRecepcionCompra)
class DetalleRecepcionCompraAdmin(admin.ModelAdmin):
    list_display = ['recepcion', 'producto', 'cantidad', 'costo_unitario']
    list_filter = ['recepcion__fecha_compra', 'producto__categoria']
    search_fields = ['recepcion__consecutivo', 'producto__codigo', 'producto__nombre']


@admin.register(TransferenciaBodega)
class TransferenciaBodegaAdmin(admin.ModelAdmin):
    list_display = [
        'consecutivo',
        'fecha',
        'bodega_origen',
        'bodega_destino',
        'responsable_recibe',
        'registrado_por',
    ]
    list_filter = ['fecha', 'bodega_origen', 'bodega_destino']
    search_fields = ['consecutivo', 'bodega_origen__nombre', 'bodega_destino__nombre']
    readonly_fields = ['consecutivo']


@admin.register(DetalleTransferenciaBodega)
class DetalleTransferenciaBodegaAdmin(admin.ModelAdmin):
    list_display = [
        'transferencia',
        'producto',
        'cantidad',
        'costo_unitario_aplicado',
    ]
    search_fields = ['transferencia__consecutivo', 'producto__codigo', 'producto__nombre']


@admin.register(ConteoFisico)
class ConteoFisicoAdmin(admin.ModelAdmin):
    list_display = [
        'consecutivo',
        'bodega',
        'estado',
        'motivo',
        'creado_por',
        'aplicado_por',
        'creado_en',
    ]
    list_filter = ['estado', 'bodega', 'creado_en']
    search_fields = ['consecutivo', 'motivo']
    readonly_fields = ['consecutivo', 'creado_en', 'aplicado_en']


@admin.register(DetalleConteoFisico)
class DetalleConteoFisicoAdmin(admin.ModelAdmin):
    list_display = [
        'conteo',
        'producto',
        'stock_sistema',
        'stock_fisico',
        'diferencia',
        'costo_unitario',
    ]
    search_fields = ['conteo__consecutivo', 'producto__codigo', 'producto__nombre']
