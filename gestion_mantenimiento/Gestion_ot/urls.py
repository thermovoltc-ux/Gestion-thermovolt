from django.urls import path
from . import views
from . import vista_planes
from django.shortcuts import redirect

urlpatterns = [
    path('', lambda request: redirect('listar_ot', permanent=False)),  # Redirige /Gestion_ot/ a la lista
    path('gestion_ot/', views.gestion_ot, name='gestion_ot'),
    path('actualizar_estado_solicitud/', views.actualizar_estado_solicitud, name='actualizar_estado_solicitud'),
    path('listar_ot/', views.listar_ot, name='listar_ot'),
    path('rentabilidad/', views.rentabilidad_admin, name='rentabilidad_admin'),
    path(
        'rentabilidad/factura/<int:ot_id>/',
        views.detalle_factura_ot,
        name='detalle_factura_ot',
    ),
    path(
        'rentabilidad/factura/<int:ot_id>/subir-dian/',
        views.subir_factura_dian,
        name='subir_factura_dian',
    ),
    path(
        'rentabilidad/factura/<int:ot_id>/descargar-dian/',
        views.descargar_factura_dian,
        name='descargar_factura_dian',
    ),
    path('facturacion/', views.facturacion_admin, name='facturacion_admin'),
    path('gestionar_ot/<int:ot_id>/', views.gestionar_ot_admin, name='gestionar_ot_admin'),
    path(
        'gestionar_ot/<int:ot_id>/regenerar-informe/',
        views.regenerar_informe_ot_admin,
        name='regenerar_informe_ot_admin',
    ),
    path('gestionar_ot/<int:ot_id>/mano-obra/', views.actualizar_mano_obra, name='actualizar_mano_obra'),
    path(
        'gestionar_ot/<int:ot_id>/servicio/agregar/',
        views.agregar_servicio_ot_admin,
        name='agregar_servicio_ot_admin',
    ),
    path(
        'gestionar_ot/<int:ot_id>/servicio/<int:servicio_id>/eliminar/',
        views.eliminar_servicio_ot_admin,
        name='eliminar_servicio_ot_admin',
    ),
    path(
        'gestionar_ot/<int:ot_id>/material/<int:material_ot_id>/actualizar/',
        views.actualizar_material_ot_admin,
        name='actualizar_material_ot_admin',
    ),
    path(
        'gestionar_ot/<int:ot_id>/material/agregar/',
        views.agregar_material_ot_admin,
        name='agregar_material_ot_admin',
    ),
    path(
        'gestionar_ot/<int:ot_id>/material/<int:material_ot_id>/eliminar/',
        views.eliminar_material_ot_admin,
        name='eliminar_material_ot_admin',
    ),
    path('cierre_ot/<int:ot_id>/', views.cierre_ot, name='cierre_ot'),
    path('media/<str:file_id>/', views.drive_media, name='drive_media'),
    path('ot/<int:ot_id>/material/crear/', views.crear_material_ajax, name='crear_material_ajax'),
    path('ot/<int:ot_id>/material/agregar/', views.agregar_material_ot, name='agregar_material_ot'),
    path('ot/<int:ot_id>/material/rapido/crear/', views.crear_material_rapido_ajax, name='crear_material_rapido_ajax'),
    path('ot/<int:ot_id>/material/rapido/agregar/', views.agregar_material_rapido_ot, name='agregar_material_rapido_ot'),
    path(
        'ot/<int:ot_id>/material/compra-rapida/',
        views.compra_rapida_campo_ot,
        name='compra_rapida_campo_ot',
    ),
    path('detalles_solicitud/<int:consecutivo>/', views.detalles_solicitud, name='detalles_solicitud'),
    path('descargar_informe/<str:filename>/', views.descargar_informe_pdf, name='descargar_informe_pdf'),
    path('informes/descargar/<str:token>/', views.descargar_informe_token, name='descargar_informe_token'),
    path('informes/estado/<int:ot_id>/<str:operation_id>/', views.estado_proceso_informe, name='estado_proceso_informe'),
    path(
        'informes/reintentar/<int:ot_id>/<str:operation_id>/',
        views.reintentar_proceso_informe,
        name='reintentar_proceso_informe',
    ),
    
    # Rutas para planes de mantenimiento
    path('planes/', vista_planes.lista_planes_mantenimiento, name='lista_planes'),
    path('planes/crear/', vista_planes.crear_plan_mantenimiento, name='crear_plan'),
    path('planes/crear/<int:equipo_id>/', vista_planes.crear_plan_mantenimiento, name='crear_plan_equipo'),
    path('planes/<int:plan_id>/', vista_planes.detalle_plan_mantenimiento, name='detalle_plan'),
    path('planes/<int:plan_id>/editar/', vista_planes.editar_plan_mantenimiento, name='editar_plan'),
    path('planes/<int:plan_id>/eliminar/', vista_planes.eliminar_plan_mantenimiento, name='eliminar_plan'),
    path('planes/<int:plan_id>/actividad/', vista_planes.agregar_actividad_plan, name='agregar_actividad'),
    path('actividades-proximas/', vista_planes.listar_actividades_proximas, name='actividades_proximas'),
    path('tarea/<int:tarea_id>/actualizar/', vista_planes.actualizar_tarea_mantenimiento, name='actualizar_tarea'),
    path('tarea/<int:tarea_id>/asignar/', views.asignar_tarea_preventiva, name='asignar_tarea_preventiva'),
]
