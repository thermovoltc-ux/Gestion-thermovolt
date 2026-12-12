# gestion_mantenimiento/urls.py
from django.contrib import admin
from django.urls import path, include, reverse
from django.shortcuts import redirect
from django.conf import settings
from django.conf.urls.static import static

from gestion_mantenimiento.users.views import root_redirect


def accounts_login_redirect(request):
    target = reverse('custom_login')
    query_string = request.META.get('QUERY_STRING', '')
    if query_string:
        target = f'{target}?{query_string}'
    return redirect(target, permanent=False)


urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('pwa.urls')),
    path('webpush/', include('webpush.urls')),
    path(
        'notificaciones/',
        include('gestion_mantenimiento.notificaciones.urls'),
    ),
    path('solicitudes/', include('gestion_mantenimiento.solicitudes.urls')),
    path('users/', include('gestion_mantenimiento.users.urls')),
    path('accounts/login/', accounts_login_redirect),
    path('accounts/', include('allauth.urls')),  # Asegúrate de incluir esta línea
    path('Activos/', include('gestion_mantenimiento.Activos.urls')),
    path('Gestion_ot/', include('gestion_mantenimiento.Gestion_ot.urls')),
    path('almacen/', include('gestion_mantenimiento.almacen.urls')),
    path('', root_redirect),  # Redirige la raíz según la sesión activa
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
