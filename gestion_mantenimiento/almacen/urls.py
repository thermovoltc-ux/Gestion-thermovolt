from django.urls import path

from . import views

app_name = 'almacen'

urlpatterns = [
    path('', views.panel_almacen, name='panel_almacen'),
    path('inventario/', views.lista_productos, name='lista_productos'),
    path('producto/nuevo/', views.crear_producto, name='crear_producto'),
    path('producto/<int:producto_id>/editar/', views.editar_producto, name='editar_producto'),
    path('bodegas/', views.lista_bodegas, name='lista_bodegas'),
    path('bodegas/<int:bodega_id>/editar/', views.editar_bodega, name='editar_bodega'),
    path('proveedores/', views.lista_proveedores, name='lista_proveedores'),
    path(
        'proveedores/<int:proveedor_id>/editar/',
        views.editar_proveedor,
        name='editar_proveedor',
    ),
    path('recepciones/', views.lista_recepciones, name='lista_recepciones'),
    path('recepciones/nueva/', views.crear_recepcion, name='crear_recepcion'),
    path(
        'recepciones/<int:recepcion_id>/',
        views.detalle_recepcion,
        name='detalle_recepcion',
    ),
    path('transferencias/', views.lista_transferencias, name='lista_transferencias'),
    path(
        'transferencias/nueva/',
        views.crear_transferencia,
        name='crear_transferencia',
    ),
    path('conteos/', views.lista_conteos, name='lista_conteos'),
    path('conteos/nuevo/', views.crear_conteo, name='crear_conteo'),
    path(
        'conteos/<int:conteo_id>/',
        views.detalle_conteo,
        name='detalle_conteo',
    ),
    path('herramientas/', views.lista_herramientas, name='lista_herramientas'),
    path(
        'herramientas/exportar-excel/',
        views.exportar_herramientas_excel,
        name='exportar_herramientas_excel',
    ),
    path(
        'herramienta/<int:herramienta_id>/',
        views.detalle_herramienta,
        name='detalle_herramienta',
    ),
    path(
        'herramienta/<int:herramienta_id>/editar/',
        views.editar_herramienta,
        name='editar_herramienta',
    ),
    path(
        'herramienta/<int:herramienta_id>/estado/',
        views.cambiar_estado_herramienta,
        name='cambiar_estado_herramienta',
    ),
    path(
        'herramienta/<int:herramienta_id>/asignar/',
        views.asignar_herramienta,
        name='asignar_herramienta',
    ),
    path(
        'herramienta/<int:herramienta_id>/devolver/',
        views.devolver_herramienta,
        name='devolver_herramienta',
    ),
    path('herramientas/crear/', views.crear_herramienta, name='crear_herramienta'),
    path('movimientos/', views.lista_movimientos, name='lista_movimientos'),
    path('entrada/', views.registrar_movimiento, {'tipo': 'entrada'}, name='registrar_entrada'),
    path('salida/', views.registrar_movimiento, {'tipo': 'salida'}, name='registrar_salida'),
    path('producto/crear-rapido/', views.crear_producto_rapido, name='crear_producto_rapido'),
    path(
        'producto/crear-herramienta-rapido/',
        views.crear_producto_herramienta_rapido,
        name='crear_producto_herramienta_rapido',
    ),
]
