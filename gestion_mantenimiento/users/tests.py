from datetime import date, datetime, timedelta, timezone as datetime_timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from gestion_mantenimiento.Activos.models import CentroOperaciones, Equipo, Ubicacion
from gestion_mantenimiento.Gestion_ot.models import Estado, OrdenTrabajo
from gestion_mantenimiento.solicitudes.models import Solicitud

from .models import (
    CalendarioTecnico,
    Cliente,
    ConfiguracionPago,
    Descuento,
    PerfilUsuario,
    ReciboPago,
    RegistroAsistencia,
)
from .forms import CalendarioTecnicoForm, ConfiguracionPagoForm


class NominaPdfTests(TestCase):
    def test_pdf_detalla_subtotales_y_descuentos_en_pesos(self):
        from gestion_mantenimiento.users.nomina_pdf import (
            _filas_detalle_pago,
            _filas_descuento,
            _filas_resumen_liquidacion,
            generar_pdf_recibo,
        )

        recibo = SimpleNamespace(
            usuario=SimpleNamespace(
                get_full_name=lambda: 'Ana Técnica',
                username='ana',
            ),
            tipo_periodo='quincenal',
            get_tipo_periodo_display=lambda: 'Quincenal',
            fecha_inicio=date(2026, 10, 15),
            fecha_fin=date(2026, 10, 30),
            get_estado_display=lambda: 'Borrador',
            estado='borrador',
            dias_trabajados=13,
            horas_normales=Decimal('83.55'),
            horas_extras=Decimal('15.23'),
            horas_nocturnas=Decimal('0.00'),
            horas_festivas=Decimal('0.00'),
            bruto=Decimal('1953821.10'),
            total_descuentos=Decimal('50000.00'),
            neto=Decimal('1903821.10'),
            detalles={
                'config': {
                    'tipo_pago': 'mixto',
                    'valor_hora_normal': 20000,
                    'valor_hora_extra': 18570,
                },
                'monto_base': 1671000,
                'monto_extras': 282821.1,
                'monto_recargo_nocturno': 0,
                'monto_recargo_festivo': 0,
                'descuentos': [
                    {'tipo': 'prestamo', 'monto': 30000, 'descripcion': ''},
                    {'tipo': 'adelanto', 'monto': 20000, 'descripcion': 'Adelanto de caja'},
                ],
            },
        )

        filas = _filas_detalle_pago(recibo)
        descuentos = _filas_descuento(recibo)
        resumen = _filas_resumen_liquidacion(recibo)
        pdf = generar_pdf_recibo(recibo).getvalue()

        self.assertEqual(filas[1], [
            'Horas normales',
            '83.55',
            '$ 20.000',
            '$ 1.671.000',
        ])
        self.assertEqual(filas[2], [
            'Horas extras',
            '15.23',
            '$ 18.570',
            '$ 282.821',
        ])
        self.assertEqual(filas[-1], ['TOTAL BRUTO', '', '', '$ 1.953.821'])
        self.assertEqual(
            descuentos,
            [
                ('Préstamo', '-$ 30.000'),
                ('Adelanto: Adelanto de caja', '-$ 20.000'),
            ],
        )
        self.assertIn(('Pago base', '$ 1.671.000'), resumen)
        self.assertIn(('Horas extras netas', '$ 282.821'), resumen)
        self.assertIn(('NETO A PAGAR', '$ 1.903.821'), resumen)
        self.assertTrue(pdf.startswith(b'%PDF-'))


class CustomLoginCentroOperacionesTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='admin-centro-login',
            password='test-password',
        )
        self.user.groups.add(Group.objects.get_or_create(name='Cliente')[0])
        self.cliente = Cliente.objects.create(
            nombre='Cliente login',
            codigo='CLIENTE-LOGIN-CO',
        )
        PerfilUsuario.objects.create(user=self.user, cliente=self.cliente)
        self.centro = CentroOperaciones.objects.create(
            nombre='Centro permitido',
            codigo='CO-LOGIN-100',
        )
        self.cliente.centros_operaciones.add(self.centro)
        self.url = reverse('custom_login')

    def _login(self, co, tipo_cuenta='administrador', remember_me=False):
        data = {
            'username': self.user.username,
            'password': 'test-password',
            'tipo_cuenta': tipo_cuenta,
            'co': co,
        }
        if remember_me:
            data['remember_me'] = 'on'
        return self.client.post(self.url, data)

    def _navigation_markup(self, response):
        content = response.content.decode()
        return content[content.index('<div class="navigation"'):].split(
            '<!-- Overlay for mobile navigation -->', 1
        )[0]

    def _operations_panel(self, navigation):
        panel_start = navigation.index(
            '<ul class="submenu nav-group-panel" id="nav-group-operaciones"',
        )
        panel_end = navigation.index('</ul>', panel_start)
        return navigation[panel_start:panel_end]

    def test_authenticated_client_cannot_see_or_open_warehouse(self):
        self.client.force_login(self.user)
        session = self.client.session
        session['tipo_cuenta'] = 'administrador'
        session['centro_operaciones_id'] = self.centro.pk
        session.save()

        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(
            response,
            f'href="{reverse("almacen:panel_almacen")}"',
        )
        self.assertEqual(
            self.client.get(reverse('almacen:lista_productos')).status_code,
            403,
        )

    def test_authenticated_technician_sees_and_can_open_warehouse(self):
        self.user.groups.clear()
        self.user.groups.add(Group.objects.get_or_create(name='Tecnico')[0])
        self.client.force_login(self.user)
        session = self.client.session
        session['tipo_cuenta'] = 'tecnico'
        session.save()

        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            f'href="{reverse("almacen:panel_almacen")}"',
        )
        self.assertEqual(
            self.client.get(reverse('almacen:lista_productos')).status_code,
            200,
        )

    def test_authenticated_administrator_sees_warehouse_sidebar_link(self):
        self.user.groups.clear()
        self.user.groups.add(Group.objects.get_or_create(name='Admin')[0])
        self.client.force_login(self.user)
        session = self.client.session
        session['tipo_cuenta'] = 'administrador'
        session['centro_operaciones_id'] = self.centro.pk
        session.save()

        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            f'href="{reverse("almacen:panel_almacen")}"',
        )
        self.assertContains(response, 'Almacén')

    def test_login_restores_account_type_selector_and_hides_co_initially(self):
        response = self.client.get(self.url)

        self.assertContains(response, 'id="id_tipo_cuenta"')
        self.assertContains(response, '<option value="jefe_de_area" selected>Jefe de Área</option>')
        self.assertContains(response, 'class="form-group hidden" id="div_id_co"')

    def test_admin_login_stores_assigned_center_id(self):
        response = self._login(self.centro.codigo)

        self.assertRedirects(response, reverse('dashboard'))
        session = self.client.session
        self.assertEqual(session['centro_operaciones_id'], self.centro.pk)
        self.assertNotIn('co', session)

    def test_login_without_remember_expires_when_browser_closes(self):
        response = self._login(self.centro.codigo)

        self.assertRedirects(response, reverse('dashboard'))
        session = self.client.session
        self.assertTrue(session.get_expire_at_browser_close())

    def test_login_with_remember_expires_after_thirty_days(self):
        response = self._login(self.centro.codigo, remember_me=True)

        self.assertRedirects(response, reverse('dashboard'))
        session = self.client.session
        self.assertEqual(session.get_expiry_age(), 30 * 24 * 60 * 60)
        self.assertFalse(session.get_expire_at_browser_close())
        self.assertEqual(
            response.cookies['sessionid']['max-age'],
            30 * 24 * 60 * 60,
        )
        self.assertTrue(
            response.cookies['sessionid']['max-age']
            or response.cookies['sessionid']['expires'],
        )

    def test_railway_https_proxy_and_csrf_origin_are_configured(self):
        self.assertIn(
            'https://web-production-f2af9.up.railway.app',
            settings.CSRF_TRUSTED_ORIGINS,
        )
        self.assertEqual(
            settings.SECURE_PROXY_SSL_HEADER,
            ('HTTP_X_FORWARDED_PROTO', 'https'),
        )

    @override_settings(
        ALLOWED_HOSTS=['web-production-f2af9.up.railway.app'],
        SESSION_COOKIE_SECURE=True,
        CSRF_COOKIE_SECURE=True,
    )
    def test_https_login_from_railway_origin_passes_csrf(self):
        client = Client(enforce_csrf_checks=True)
        host = 'web-production-f2af9.up.railway.app'
        response = client.get(self.url, secure=True, HTTP_HOST=host)
        csrf_token = response.cookies['csrftoken'].value

        response = client.post(
            self.url,
            {
                'username': self.user.username,
                'password': 'test-password',
                'tipo_cuenta': 'administrador',
                'co': self.centro.codigo,
                'remember_me': 'on',
                'csrfmiddlewaretoken': csrf_token,
            },
            secure=True,
            HTTP_HOST=host,
            HTTP_ORIGIN=f'https://{host}',
            HTTP_X_FORWARDED_PROTO='https',
        )

        self.assertRedirects(response, reverse('dashboard'))
        self.assertTrue(response.wsgi_request.is_secure())
        self.assertTrue(response.cookies['sessionid']['secure'])
        self.assertEqual(
            response.cookies['sessionid']['max-age'],
            30 * 24 * 60 * 60,
        )

    def test_admin_with_registered_center_sees_assets_navigation(self):
        self._login(self.centro.codigo)

        response = self.client.get(reverse('dashboard'))
        navigation = self._navigation_markup(response)
        operations_panel = self._operations_panel(navigation)

        self.assertContains(response, reverse('lista_activos'))
        self.assertEqual(
            navigation.count(f'href="{reverse("crear_solicitud")}"'),
            1,
        )
        self.assertLess(
            navigation.index('Crear Solicitud'),
            navigation.index('aria-label="Operaciones"'),
        )
        self.assertGreater(
            navigation.index('Lista de Solicitudes'),
            navigation.index('aria-label="Operaciones"'),
        )
        self.assertLess(
            operations_panel.index('Gestión de OT'),
            operations_panel.index('Lista de Solicitudes'),
        )

    def test_area_manager_without_co_sees_assets_navigation(self):
        self.user.groups.clear()
        self.user.groups.add(Group.objects.get_or_create(name='Admin')[0])
        otra_ubicacion = Ubicacion.objects.create(
            nombre='Ubicación de otro cliente',
            codigo='UBI-OTRO-CLIENTE-MANAGER',
            centro_operaciones=CentroOperaciones.objects.create(
                nombre='CO global manager',
                codigo='CO-GLOBAL-MANAGER',
            ),
        )
        response = self._login('', tipo_cuenta='jefe_de_area')

        self.assertRedirects(response, reverse('dashboard'))
        session = self.client.session
        self.assertNotIn('co', session)
        self.assertNotIn('centro_operaciones_id', session)
        self.assertEqual(session['tipo_cuenta'], 'jefe_de_area')

        response = self.client.get(reverse('dashboard'))
        navigation = self._navigation_markup(response)
        operations_panel = self._operations_panel(navigation)
        self.assertContains(response, reverse('lista_activos'))
        self.assertNotIn('aria-label="Tareas"', navigation)
        self.assertNotIn('aria-label="Activos"', navigation)
        self.assertEqual(
            navigation.count(f'href="{reverse("crear_solicitud")}"'),
            1,
        )
        self.assertLess(
            navigation.index('Solicitud de OT'),
            navigation.index('aria-label="Operaciones"'),
        )
        self.assertLess(
            operations_panel.index('Gestión de OT'),
            operations_panel.index('Plan de Trabajo'),
        )
        self.assertLess(
            operations_panel.index('Plan de Trabajo'),
            operations_panel.index('Actividades'),
        )
        operations_end = navigation.index('</ul>', navigation.index(
            'id="nav-group-operaciones"',
        )) + len('</ul>')
        warehouse_index = navigation.index('Almacén', operations_end)
        assets_index = navigation.index('Gestión de Activos', warehouse_index)
        administration_index = navigation.index('aria-label="Administración"')
        self.assertLess(operations_end, warehouse_index)
        self.assertLess(warehouse_index, assets_index)
        self.assertLess(assets_index, administration_index)
        self.assertLess(
            navigation.index('aria-label="Administración"'),
            navigation.index('aria-label="Finanzas"'),
        )
        self.assertLess(
            navigation.index('aria-label="Finanzas"'),
            navigation.index('Sign Out'),
        )
        for group_title in ('Finanzas', 'Operaciones', 'Administración'):
            self.assertContains(response, group_title)
        self.assertContains(response, 'Gestión de Activos')
        for route_name in (
            'rentabilidad_admin',
            'facturacion_admin',
            'almacen:panel_almacen',
            'crear_solicitud',
            'gestion_ot',
            'lista_planes',
            'listar_ot',
            'lista_activos',
            'lista_solicitudes',
        ):
            self.assertContains(response, reverse(route_name))
        self.assertNotContains(response, reverse('nomina_panel'))
        tree_response = self.client.get(reverse('api_arbol_json'))
        self.assertIn(f'ubicacion-{otra_ubicacion.pk}', str(tree_response.json()))

    def test_sidebar_navigation_structure_by_account_type(self):
        self.user.groups.clear()
        self.user.groups.add(Group.objects.get_or_create(name='Admin')[0])

        manager_login = self._login('', tipo_cuenta='jefe_de_area')
        self.assertRedirects(manager_login, reverse('dashboard'))
        manager_navigation = self._navigation_markup(
            self.client.get(reverse('dashboard')),
        )
        manager_operations = self._operations_panel(manager_navigation)
        self.assertNotIn('aria-label="Tareas"', manager_navigation)
        self.assertNotIn('aria-label="Activos"', manager_navigation)
        self.assertLess(
            manager_operations.index('Gestión de OT'),
            manager_operations.index('Plan de Trabajo'),
        )
        self.assertLess(
            manager_operations.index('Plan de Trabajo'),
            manager_operations.index('Actividades'),
        )
        manager_operations_end = manager_navigation.index(
            '</ul>',
            manager_navigation.index('id="nav-group-operaciones"'),
        ) + len('</ul>')
        manager_warehouse = manager_navigation.index(
            'Almacén',
            manager_operations_end,
        )
        manager_assets = manager_navigation.index(
            'Gestión de Activos',
            manager_warehouse,
        )
        manager_administration = manager_navigation.index(
            'aria-label="Administración"',
        )
        self.assertLess(manager_operations_end, manager_warehouse)
        self.assertLess(manager_warehouse, manager_assets)
        self.assertLess(manager_assets, manager_administration)
        self.assertIn(
            f'href="{reverse("almacen:panel_almacen")}"',
            manager_navigation,
        )
        self.assertIn(
            f'href="{reverse("lista_activos")}"',
            manager_navigation,
        )

        self.client.logout()
        self.client.force_login(self.user)
        admin_session = self.client.session
        admin_session['tipo_cuenta'] = 'administrador'
        admin_session['centro_operaciones_id'] = self.centro.pk
        admin_session.pop('co', None)
        admin_session.save()
        admin_navigation = self._navigation_markup(
            self.client.get(reverse('dashboard')),
        )
        admin_operations = self._operations_panel(admin_navigation)
        self.assertNotIn('aria-label="Tareas"', admin_navigation)
        self.assertNotIn('aria-label="Activos"', admin_navigation)
        self.assertLess(
            admin_operations.index('Gestión de OT'),
            admin_operations.index('Lista de Solicitudes'),
        )
        admin_operations_end = admin_navigation.index(
            '</ul>',
            admin_navigation.index('id="nav-group-operaciones"'),
        ) + len('</ul>')
        admin_warehouse = admin_navigation.index('Almacén', admin_operations_end)
        admin_assets = admin_navigation.index(
            'Gestión de Activos',
            admin_warehouse,
        )
        self.assertLess(admin_operations_end, admin_warehouse)
        self.assertLess(admin_warehouse, admin_assets)
        self.assertIn(
            f'href="{reverse("almacen:panel_almacen")}"',
            admin_navigation,
        )
        self.assertIn(
            f'href="{reverse("lista_activos")}"',
            admin_navigation,
        )

        self.client.logout()
        self.user.groups.clear()
        self.user.groups.add(Group.objects.get_or_create(name='Tecnico')[0])
        self.client.force_login(self.user)
        session = self.client.session
        session['tipo_cuenta'] = 'tecnico'
        session.pop('co', None)
        session.pop('centro_operaciones_id', None)
        session.save()
        technician_navigation = self._navigation_markup(
            self.client.get(reverse('dashboard')),
        )
        technician_operations = self._operations_panel(technician_navigation)
        self.assertNotIn('aria-label="Tareas"', technician_navigation)
        self.assertNotIn('aria-label="Activos"', technician_navigation)
        self.assertIn('Actividades', technician_operations)
        self.assertNotIn('Gestión de OT', technician_operations)
        self.assertNotIn('Plan de Trabajo', technician_operations)
        self.assertNotIn('Almacén', technician_operations)
        technician_operations_end = technician_navigation.index(
            '</ul>',
            technician_navigation.index('id="nav-group-operaciones"'),
        ) + len('</ul>')
        self.assertGreater(
            technician_navigation.index('Almacén', technician_operations_end),
            technician_operations_end,
        )
        self.assertIn(
            f'href="{reverse("almacen:panel_almacen")}"',
            technician_navigation,
        )
        self.assertNotIn(
            f'href="{reverse("lista_activos")}"',
            technician_navigation,
        )

    def test_area_manager_with_center_sees_only_that_center(self):
        self.user.groups.add(Group.objects.get_or_create(name='Admin')[0])
        own_location = Ubicacion.objects.create(
            nombre='Ubicación CO propio',
            codigo='UBI-MANAGER-PROPIO',
            centro_operaciones=self.centro,
        )
        other_center = CentroOperaciones.objects.create(
            nombre='CO de otro cliente',
            codigo='CO-MANAGER-AJENO',
        )
        other_location = Ubicacion.objects.create(
            nombre='Ubicación CO ajeno',
            codigo='UBI-MANAGER-AJENO',
            centro_operaciones=other_center,
        )

        self.assertRedirects(
            self._login(self.centro.codigo, tipo_cuenta='administrador'),
            reverse('dashboard'),
        )
        response = self.client.get(reverse('api_arbol_json'))

        self.assertIn(f'ubicacion-{own_location.pk}', str(response.json()))
        self.assertNotIn(f'ubicacion-{other_location.pk}', str(response.json()))

    def test_area_manager_login_without_co_is_allowed(self):
        self.user.groups.clear()
        self.user.groups.add(Group.objects.get_or_create(name='Admin')[0])

        response = self._login('')

        self.assertRedirects(response, reverse('dashboard'))
        self.assertTrue(response.wsgi_request.user.is_authenticated)
        session = self.client.session
        self.assertNotIn('co', session)
        self.assertNotIn('centro_operaciones_id', session)

    def test_client_login_without_co_is_blocked(self):
        response = self._login('')

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.wsgi_request.user.is_authenticated)
        self.assertIn(
            'Los clientes deben ingresar un Centro de Operaciones',
            response.context['form'].errors['co'],
        )

    def test_admin_and_client_groups_resolve_to_client_role(self):
        self.user.groups.add(Group.objects.get_or_create(name='Admin')[0])

        response = self._login(self.centro.codigo)

        self.assertRedirects(response, reverse('dashboard'))
        self.assertEqual(self.client.session['tipo_cuenta'], 'administrador')

    def test_admin_and_technician_groups_resolve_to_technician_role(self):
        self.user.groups.clear()
        self.user.groups.add(
            Group.objects.get_or_create(name='Admin')[0],
            Group.objects.get_or_create(name='Tecnico')[0],
        )

        response = self._login(self.centro.codigo)

        self.assertRedirects(response, reverse('dashboard'))
        self.assertEqual(self.client.session['tipo_cuenta'], 'tecnico')

    def test_superuser_with_client_group_resolves_to_area_manager(self):
        self.user.is_superuser = True
        self.user.save(update_fields=['is_superuser'])

        response = self._login('')

        self.assertRedirects(response, reverse('dashboard'))
        self.assertEqual(self.client.session['tipo_cuenta'], 'jefe_de_area')

    def test_client_can_use_center_unassociated_with_its_profile(self):
        otro_cliente = Cliente.objects.create(
            nombre='Otro cliente login',
            codigo='OTRO-CLIENTE-LOGIN-CO',
        )
        centro_ajeno = CentroOperaciones.objects.create(
            nombre='Centro ajeno',
            codigo='CO-LOGIN-900',
        )
        otro_cliente.centros_operaciones.add(centro_ajeno)
        ubicacion_ajena = Ubicacion.objects.create(
            nombre='Ubicación de otro cliente',
            codigo='UBI-OTRO-CLIENTE-LOGIN',
            centro_operaciones=centro_ajeno,
        )

        response = self._login(centro_ajeno.codigo)

        self.assertRedirects(response, reverse('dashboard'))
        self.assertTrue(response.wsgi_request.user.is_authenticated)
        self.assertEqual(
            self.client.session['centro_operaciones_id'],
            centro_ajeno.pk,
        )

        response = self.client.get(reverse('api_arbol_json'))

        self.assertEqual(response.status_code, 200)
        self.assertIn(ubicacion_ajena.nombre, str(response.json()))

    def test_posted_account_type_does_not_change_server_role(self):
        self._login(self.centro.codigo, tipo_cuenta='jefe_de_area')

        self.assertEqual(self.client.session['tipo_cuenta'], 'administrador')
        response = self.client.get(reverse('api_arbol_json'))
        self.assertEqual(response.status_code, 200)

    def test_admin_login_stores_existing_center_without_client_assignment(self):
        centro_huerfano = CentroOperaciones.objects.create(
            nombre='Centro sin clientes',
            codigo='CO-LOGIN-ORPHAN',
        )

        response = self._login(centro_huerfano.codigo)

        self.assertRedirects(response, reverse('dashboard'))
        session = self.client.session
        self.assertEqual(session['centro_operaciones_id'], centro_huerfano.pk)
        self.assertNotIn('co', session)

    def test_login_rejects_existing_inactive_center(self):
        centro_inactivo = CentroOperaciones.objects.create(
            nombre='Centro inactivo sin clientes',
            codigo='CO-LOGIN-INACTIVE',
            activo=False,
        )

        response = self._login(centro_inactivo.codigo)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.wsgi_request.user.is_authenticated)
        self.assertIn(
            'El Centro de Operaciones está inactivo.',
            response.context['form'].errors['co'],
        )

    def test_admin_login_rejects_unknown_center(self):
        response = self._login('LEGACY-CO-77')

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.wsgi_request.user.is_authenticated)
        self.assertIn(
            'El Centro de Operaciones no existe.',
            response.context['form'].errors['co'],
        )

    def test_client_without_co_has_empty_scope(self):
        own_location = Ubicacion.objects.create(
            nombre='Ubicación del cliente',
            codigo='UBI-CLIENTE-SIN-CO',
            centro_operaciones=self.centro,
        )
        segundo_centro_propio = CentroOperaciones.objects.create(
            nombre='Segundo centro propio',
            codigo='CO-SEGUNDO-PROPIO-SIN-CO',
        )
        self.cliente.centros_operaciones.add(segundo_centro_propio)
        segunda_ubicacion_propia = Ubicacion.objects.create(
            nombre='Segunda ubicación del cliente',
            codigo='UBI-CLIENTE-SEGUNDA-SIN-CO',
            centro_operaciones=segundo_centro_propio,
        )
        otro_cliente = Cliente.objects.create(
            nombre='Otro cliente sin CO',
            codigo='OTRO-CLIENTE-SIN-CO',
        )
        centro_ajeno = CentroOperaciones.objects.create(
            nombre='Centro ajeno sin CO',
            codigo='CO-AJENO-SIN-CO',
        )
        otro_cliente.centros_operaciones.add(centro_ajeno)
        Ubicacion.objects.create(
            nombre='Ubicación ajena',
            codigo='UBI-AJENA-SIN-CO',
            centro_operaciones=centro_ajeno,
        )

        response = self._login('', tipo_cuenta='jefe_de_area')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.wsgi_request.user.is_authenticated)
        self.assertIn(
            'Los clientes deben ingresar un Centro de Operaciones',
            response.context['form'].errors['co'],
        )

        self.client.force_login(self.user)
        response = self.client.get(reverse('api_arbol_json'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'data': []})
        self.assertNotIn(own_location.nombre, str(response.json()))
        self.assertNotIn(segunda_ubicacion_propia.nombre, str(response.json()))

    def test_technician_login_does_not_set_center_scope(self):
        self.user.groups.clear()
        self.user.groups.add(Group.objects.get_or_create(name='Tecnico')[0])

        response = self._login('', tipo_cuenta='tecnico')

        self.assertRedirects(response, reverse('dashboard'))
        session = self.client.session
        self.assertNotIn('centro_operaciones_id', session)
        self.assertNotIn('co', session)
        self.assertEqual(session['tipo_cuenta'], 'tecnico')

        response = self.client.get(reverse('dashboard'))
        navigation = self._navigation_markup(response)
        self.assertEqual(
            navigation.count(f'href="{reverse("lista_solicitudes")}"'),
            1,
        )
        self.assertLess(
            navigation.index('Solicitudes'),
            navigation.index('aria-label="Operaciones"'),
        )
        self.assertContains(response, reverse('almacen:panel_almacen'))
        self.assertContains(response, reverse('lista_solicitudes'))
        self.assertContains(response, reverse('listar_ot'))
        self.assertNotContains(response, reverse('crear_solicitud'))
        self.assertNotContains(response, reverse('lista_activos'))
        self.assertNotContains(response, reverse('facturacion_admin'))

    def test_public_registration_creates_unprivileged_user(self):
        response = self.client.post(
            reverse('register'),
            {
                'username': 'public-registration',
                'email': 'public@example.test',
                'password1': 'Safe-password-113!',
                'password2': 'Safe-password-113!',
                'is_staff': 'on',
                'is_superuser': 'on',
                'tipo_cuenta': 'jefe_de_area',
                'groups': 'Admin',
            },
        )

        self.assertEqual(response.status_code, 200)
        created_user = get_user_model().objects.get(username='public-registration')
        self.assertFalse(created_user.is_staff)
        self.assertFalse(created_user.is_superuser)
        self.assertFalse(created_user.groups.exists())
        self.assertFalse(PerfilUsuario.objects.filter(user=created_user).exists())


class RegistroAsistenciaTests(TestCase):
    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2000-01-01')
    def test_calcula_horas_trabajadas_automaticamente(self):
        user = get_user_model().objects.create_user(
            username='tecnico-prueba',
            password='test-password',
        )
        now = timezone.now()
        registro = RegistroAsistencia.objects.create(
            usuario=user,
            fecha=timezone.localdate(),
            hora_entrada=now - timedelta(hours=8),
            hora_salida=now,
        )

        self.assertEqual(registro.horas_trabajadas, Decimal('7.50'))

    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2026-10-15')
    def test_descuenta_almuerzo_solo_desde_fecha_de_vigencia(self):
        user = get_user_model().objects.create_user(
            username='tecnico-vigencia-almuerzo',
            password='test-password',
        )
        for fecha, horas_esperadas in (
            (date(2026, 10, 14), Decimal('8.00')),
            (date(2026, 10, 15), Decimal('7.50')),
        ):
            entrada = timezone.make_aware(datetime.combine(fecha, datetime.min.time().replace(hour=8)))
            salida = entrada + timedelta(hours=8)
            registro = RegistroAsistencia.objects.create(
                usuario=user,
                fecha=fecha,
                hora_entrada=entrada,
                hora_salida=salida,
            )
            self.assertEqual(registro.horas_trabajadas, horas_esperadas)

    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2026-10-15')
    def test_descuenta_30_minutos_y_no_deja_horas_negativas(self):
        from gestion_mantenimiento.users.nomina import calcular_horas_efectivas

        fecha = date(2026, 10, 15)
        entrada = timezone.make_aware(datetime.combine(fecha, datetime.min.time()))

        self.assertEqual(
            calcular_horas_efectivas(fecha, entrada, entrada + timedelta(hours=7, minutes=30)),
            Decimal('7.00'),
        )
        self.assertEqual(
            calcular_horas_efectivas(fecha, entrada, entrada + timedelta(minutes=30)),
            Decimal('0.00'),
        )
        self.assertEqual(
            calcular_horas_efectivas(fecha, entrada, entrada + timedelta(minutes=20)),
            Decimal('0.00'),
        )

    def test_pico_placa_no_se_ofrece_en_formularios(self):
        config_form = ConfiguracionPagoForm()
        calendario_form = CalendarioTecnicoForm()

        self.assertNotIn('dia_pico_placa', config_form.fields)
        self.assertNotIn(
            'pico_placa',
            [value for value, _label in calendario_form.fields['tipo'].choices],
        )

    def test_pico_placa_historico_se_puede_conservar_al_editar(self):
        user = get_user_model().objects.create_user(
            username='tecnico-pico-historico',
            password='test-password',
        )
        dia = CalendarioTecnico.objects.create(
            usuario=user,
            fecha=date(2026, 10, 29),
            tipo='pico_placa',
        )

        form = CalendarioTecnicoForm(instance=dia)

        self.assertIn(
            'pico_placa',
            [value for value, _label in form.fields['tipo'].choices],
        )

    def test_no_calcula_horas_sin_entrada_y_salida(self):
        user = get_user_model().objects.create_user(
            username='tecnico-sin-horas',
            password='test-password',
        )
        registro = RegistroAsistencia.objects.create(
            usuario=user,
            fecha=timezone.localdate(),
        )

        self.assertIsNone(registro.horas_trabajadas)

    def test_dashboard_muestra_botones_de_asistencia_para_tecnico(self):
        user = get_user_model().objects.create_user(
            username='tecnico-h2-dashboard',
            password='test-password',
        )
        user.groups.add(Group.objects.get_or_create(name='Tecnico')[0])
        self.client.force_login(user)
        self.client.session['tipo_cuenta'] = 'tecnico'
        self.client.session.save()

        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'asistencia-card')
        self.assertContains(response, 'Marcar entrada')
        self.assertNotContains(response, 'Marcar salida')
        self.assertContains(response, 'Registro de Asistencia')

    def test_dashboard_muestra_solo_la_accion_correspondiente_al_estado(self):
        user = get_user_model().objects.create_user(
            username='tecnico-h2-estados',
            password='test-password',
        )
        user.groups.add(Group.objects.get_or_create(name='Tecnico')[0])
        self.client.force_login(user)
        self.client.session['tipo_cuenta'] = 'tecnico'
        self.client.session.save()

        RegistroAsistencia.objects.create(
            usuario=user,
            fecha=timezone.localdate(),
            hora_entrada=timezone.now() - timedelta(hours=1),
        )
        response = self.client.get(reverse('dashboard'))
        self.assertContains(response, 'Marcar salida')
        self.assertNotContains(response, 'Marcar entrada')

        RegistroAsistencia.objects.filter(usuario=user).update(
            hora_salida=timezone.now(),
        )
        response = self.client.get(reverse('dashboard'))
        self.assertContains(response, 'Jornada completa')
        self.assertNotContains(response, 'Marcar entrada')
        self.assertNotContains(response, 'Marcar salida')

    def test_marcar_entrada_crea_registro_y_redirige_al_calendario(self):
        user = get_user_model().objects.create_user(
            username='tecnico-h2',
            password='test-password',
        )
        user.groups.add(Group.objects.get_or_create(name='Tecnico')[0])
        self.client.force_login(user)
        self.client.session['tipo_cuenta'] = 'tecnico'
        self.client.session.save()

        response = self.client.post(
            reverse('marcar_asistencia'),
            {'accion': 'entrada'},
        )

        registro = RegistroAsistencia.objects.get(usuario=user)
        self.assertIsNotNone(registro.hora_entrada)
        self.assertIsNone(registro.hora_salida)
        self.assertRedirects(
            response,
            f"{reverse('listar_ot')}?vista=calendario&tecnico={user.username}",
        )

    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2000-01-01')
    def test_marcar_salida_completa_el_dia(self):
        user = get_user_model().objects.create_user(
            username='tecnico-h2-salida',
            password='test-password',
        )
        user.groups.add(Group.objects.get_or_create(name='Tecnico')[0])
        RegistroAsistencia.objects.create(
            usuario=user,
            fecha=timezone.localdate(),
            hora_entrada=timezone.now() - timedelta(hours=8),
        )
        self.client.force_login(user)
        self.client.session['tipo_cuenta'] = 'tecnico'
        self.client.session.save()

        response = self.client.post(
            reverse('marcar_asistencia'),
            {'accion': 'salida'},
        )

        registro = RegistroAsistencia.objects.get(
            usuario=user,
            fecha=timezone.localdate(),
        )
        self.assertIsNotNone(registro.hora_salida)
        self.assertEqual(registro.horas_trabajadas, Decimal('7.50'))
        self.assertRedirects(
            response,
            f"{reverse('listar_ot')}?vista=calendario&tecnico={user.username}",
        )

    def test_calendario_filtra_ots_por_tecnico(self):
        user = get_user_model().objects.create_user(
            username='Hiller01',
            password='test-password',
        )
        user.groups.add(Group.objects.get_or_create(name='Tecnico')[0])
        self.client.force_login(user)
        self.client.session['tipo_cuenta'] = 'tecnico'
        self.client.session.save()

        ubicacion = Ubicacion.objects.create(
            nombre='Ubicación prueba',
            codigo='UBI-01',
        )
        equipo = Equipo.objects.create(
            nombre='Equipo prueba',
            codigo='EQ-01',
            ubicacion=ubicacion,
        )
        estado = Estado.objects.get_or_create(nombre='solicitado')[0]
        solicitud_hiller = Solicitud.objects.create(
            creado_por=user.username,
            descripcion_problema='OT de Hiller01',
            equipo=equipo,
            ubicacion=ubicacion,
            estado=estado,
        )
        solicitud_otero = Solicitud.objects.create(
            creado_por=user.username,
            descripcion_problema='OT de otro técnico',
            equipo=equipo,
            ubicacion=ubicacion,
            estado=estado,
        )
        OrdenTrabajo.objects.create(
            solicitud= solicitud_hiller,
            tecnico_asignado='Hiller01',
            fecha_actividad=timezone.now(),
            estado=estado,
        )
        OrdenTrabajo.objects.create(
            solicitud= solicitud_otero,
            tecnico_asignado='Otro Tecnico',
            fecha_actividad=timezone.now(),
            estado=estado,
        )

        response = self.client.get(
            reverse('listar_ot'),
            {'vista': 'calendario', 'tecnico': 'Hiller01'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['ots'].count(), 1)
        self.assertEqual(response.context['ots'].first().tecnico_asignado, 'Hiller01')

    def test_dia_completado_muestra_mensaje(self):
        user = get_user_model().objects.create_user(
            username='tecnico-h2-completo',
            password='test-password',
        )
        user.groups.add(Group.objects.get_or_create(name='Tecnico')[0])
        RegistroAsistencia.objects.create(
            usuario=user,
            fecha=timezone.localdate(),
            hora_entrada=timezone.now() - timedelta(hours=8),
            hora_salida=timezone.now(),
        )
        self.client.force_login(user)
        self.client.session['tipo_cuenta'] = 'tecnico'
        self.client.session.save()

        response = self.client.post(
            reverse('marcar_asistencia'),
            {'accion': 'entrada'},
            follow=True,
        )

        self.assertRedirects(
            response,
            f"{reverse('listar_ot')}?vista=calendario&tecnico={user.username}",
        )
        self.assertEqual(
            str(list(response.wsgi_request._messages)[0]),
            'Ya completaste el día.',
        )


class ModelosNominaTests(TestCase):
    """Tests básicos de los modelos de nómina."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='tecnico_test',
            password='test',
            email='tecnico@example.com',
        )

    def test_configuracion_pago_se_crea(self):
        config = ConfiguracionPago.objects.create(
            usuario=self.user,
            tipo_pago='por_dia',
            valor_dia=Decimal('122000.00'),
        )

        self.assertEqual(config.usuario.username, 'tecnico_test')
        self.assertEqual(config.tipo_pago, 'por_dia')

    def test_calendario_tecnico_crea_dia(self):
        dia = CalendarioTecnico.objects.create(
            usuario=self.user,
            fecha=timezone.localdate(),
            tipo='pico_placa',
            horas_esperadas=Decimal('4.00'),
        )

        self.assertEqual(dia.tipo, 'pico_placa')

    def test_descuento_se_crea(self):
        desc = Descuento.objects.create(
            usuario=self.user,
            tipo='prestamo',
            monto=Decimal('50000.00'),
            fecha_aplicacion=timezone.localdate(),
        )

        self.assertEqual(desc.tipo, 'prestamo')

    def test_recibo_pago_se_crea(self):
        recibo = ReciboPago.objects.create(
            usuario=self.user,
            tipo_periodo='quincenal',
            fecha_inicio=timezone.localdate(),
            fecha_fin=timezone.localdate(),
            bruto=Decimal('732000.00'),
            neto=Decimal('732000.00'),
        )

        self.assertEqual(recibo.estado, 'borrador')


class MotorNominaTests(TestCase):
    """Tests del motor de cálculo de nómina."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='tecnico_nomina',
            password='test',
        )
        self.config = ConfiguracionPago.objects.create(
            usuario=self.user,
            tipo_pago='por_dia',
            valor_dia=Decimal('122000.00'),
            valor_hora_normal=Decimal('15000.00'),
            valor_hora_extra=Decimal('18750.00'),
            horas_semana_estandar=42,
        )

    def test_calculo_periodo_vacio(self):
        from gestion_mantenimiento.users.nomina import calcular_periodo

        resultado = calcular_periodo(
            self.user,
            date(2026, 10, 1),
            date(2026, 10, 15),
        )

        self.assertEqual(resultado['horas_normales'], Decimal('0.00'))
        self.assertEqual(resultado['bruto'], Decimal('0.00'))

    def test_rangos_quincenales_cubren_febrero_y_fin_de_ano(self):
        from gestion_mantenimiento.users.nomina import rango_quincena

        self.assertEqual(
            rango_quincena(date(2024, 2, 1), 'q1'),
            (date(2024, 1, 31), date(2024, 2, 14)),
        )
        self.assertEqual(
            rango_quincena(date(2024, 2, 1), 'q2'),
            (date(2024, 2, 15), date(2024, 2, 28)),
        )
        self.assertEqual(
            rango_quincena(date(2026, 10, 1), 'q2'),
            (date(2026, 10, 15), date(2026, 10, 30)),
        )

    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2026-10-15')
    def test_horas_extras_se_calculan_por_dia_con_almuerzo_deducido(self):
        from gestion_mantenimiento.users.nomina import calcular_periodo

        inicio = date(2026, 11, 2)
        for dia_numero in range(6):
            fecha = inicio + timedelta(days=dia_numero)
            entrada = timezone.make_aware(datetime.combine(fecha, datetime.min.time().replace(hour=8)))
            RegistroAsistencia.objects.create(
                usuario=self.user,
                fecha=fecha,
                hora_entrada=entrada,
                hora_salida=entrada + timedelta(hours=8),
            )

        resultado = calcular_periodo(self.user, inicio, inicio + timedelta(days=5))

        self.assertEqual(resultado['horas_efectivas'], Decimal('45.00'))
        self.assertEqual(resultado['horas_normales'], Decimal('42.00'))
        self.assertEqual(resultado['horas_extras'], Decimal('3.00'))
        self.assertEqual(
            resultado['detalles']['dias'][0]['horas_normales'],
            7.0,
        )
        self.assertEqual(
            resultado['detalles']['dias'][0]['horas_extras'],
            0.5,
        )

    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2026-10-15')
    def test_nomina_recalcula_almuerzo_desde_marcajes_si_horas_guardadas_estan_obsoletas(self):
        from gestion_mantenimiento.users.nomina import calcular_periodo

        fecha = date(2026, 10, 15)
        entrada = timezone.make_aware(
            datetime.combine(fecha, datetime.min.time().replace(hour=9, minute=10))
        )
        salida = timezone.make_aware(
            datetime.combine(fecha, datetime.min.time().replace(hour=16, minute=40))
        )
        registro = RegistroAsistencia.objects.create(
            usuario=self.user,
            fecha=fecha,
            hora_entrada=entrada,
            hora_salida=salida,
        )
        RegistroAsistencia.objects.filter(pk=registro.pk).update(
            horas_trabajadas=Decimal('7.58')
        )

        resultado = calcular_periodo(self.user, fecha, fecha)

        self.assertEqual(resultado['horas_efectivas'], Decimal('7.00'))
        self.assertEqual(resultado['horas_normales'], Decimal('7.00'))
        self.assertEqual(resultado['horas_extras'], Decimal('0.00'))

    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2026-10-15')
    def test_calculo_diario_respeta_almuerzo_y_solo_toma_fechas_del_periodo(self):
        from gestion_mantenimiento.users.nomina import calcular_periodo

        self.config.valor_dia = Decimal('150000.00')
        self.config.valor_hora_extra = Decimal('18570.00')
        self.config.save()

        horas_por_fecha = {
            15: '7.30',
            16: '10.53',
            17: '8.93',
            19: '8.48',
            20: '8.11',
            21: '8.17',
            22: '6.55',
            23: '10.00',
            24: '7.12',
            26: '8.59',
            27: '7.50',
            28: '7.50',
        }
        for day, hours_value in horas_por_fecha.items():
            fecha = date(2026, 10, day)
            entrada = timezone.make_aware(
                datetime.combine(fecha, datetime.min.time().replace(hour=8))
            )
            seconds = int(Decimal(hours_value) * Decimal('3600'))
            RegistroAsistencia.objects.create(
                usuario=self.user,
                fecha=fecha,
                hora_entrada=entrada,
                hora_salida=entrada + timedelta(seconds=seconds),
            )

        for day in (12, 13, 14):
            fecha = date(2026, 10, day)
            entrada = timezone.make_aware(
                datetime.combine(fecha, datetime.min.time().replace(hour=8))
            )
            RegistroAsistencia.objects.create(
                usuario=self.user,
                fecha=fecha,
                hora_entrada=entrada,
                hora_salida=entrada + timedelta(hours=12),
            )

        fecha_sin_salida = date(2026, 10, 30)
        RegistroAsistencia.objects.create(
            usuario=self.user,
            fecha=fecha_sin_salida,
            hora_entrada=timezone.make_aware(
                datetime.combine(
                    fecha_sin_salida,
                    datetime.min.time().replace(hour=8),
                )
            ),
        )
        fecha_corta = date(2026, 10, 29)
        entrada_corta = timezone.make_aware(
            datetime.combine(fecha_corta, datetime.min.time().replace(hour=8))
        )
        RegistroAsistencia.objects.create(
            usuario=self.user,
            fecha=fecha_corta,
            hora_entrada=entrada_corta,
            hora_salida=entrada_corta + timedelta(minutes=30),
        )

        resultado = calcular_periodo(
            self.user,
            date(2026, 10, 15),
            date(2026, 10, 30),
        )

        self.assertEqual(resultado['dias_trabajados'], 13)
        self.assertEqual(resultado['horas_efectivas'], Decimal('92.78'))
        self.assertEqual(resultado['horas_normales'], Decimal('82.47'))
        self.assertEqual(resultado['horas_faltantes'], Decimal('8.53'))
        self.assertEqual(resultado['horas_compensadas'], Decimal('8.53'))
        self.assertEqual(resultado['horas_extras_brutas'], Decimal('10.31'))
        self.assertEqual(resultado['horas_extras'], Decimal('1.78'))
        self.assertEqual(resultado['bruto'], Decimal('1983054.60'))
        self.assertEqual(
            sum(
                (Decimal(str(dia['horas_extras'])) for dia in resultado['detalles']['dias']),
                Decimal('0.00'),
            ),
            Decimal('10.31'),
        )

    def test_calculo_con_registros(self):
        from gestion_mantenimiento.users.nomina import calcular_periodo

        inicio = date(2026, 10, 1)
        for i in range(5):
            fecha = inicio + timedelta(days=i)
            RegistroAsistencia.objects.create(
                usuario=self.user,
                fecha=fecha,
                hora_entrada=timezone.make_aware(
                    datetime.combine(fecha, datetime.min.time().replace(hour=8))
                ),
                hora_salida=timezone.make_aware(
                    datetime.combine(fecha, datetime.min.time().replace(hour=16))
                ),
            )

        resultado = calcular_periodo(
            self.user,
            inicio,
            date(2026, 10, 15),
        )

        self.assertEqual(resultado['dias_trabajados'], 5)
        self.assertEqual(resultado['horas_normales'], Decimal('35.00'))
        self.assertEqual(resultado['horas_extras'], Decimal('5.00'))
        self.assertEqual(resultado['bruto'], Decimal('793750.00'))

    def test_calculo_con_descuento(self):
        from gestion_mantenimiento.users.nomina import calcular_periodo

        inicio = date(2026, 10, 1)
        RegistroAsistencia.objects.create(
            usuario=self.user,
            fecha=inicio,
            hora_entrada=timezone.make_aware(
                datetime.combine(inicio, datetime.min.time().replace(hour=8))
            ),
            hora_salida=timezone.make_aware(
                datetime.combine(inicio, datetime.min.time().replace(hour=16))
            ),
        )
        Descuento.objects.create(
            usuario=self.user,
            tipo='prestamo',
            monto=Decimal('50000.00'),
            fecha_aplicacion=inicio,
        )

        resultado = calcular_periodo(
            self.user,
            inicio,
            date(2026, 10, 15),
        )

        self.assertEqual(resultado['total_descuentos'], Decimal('50000.00'))
        self.assertEqual(resultado['neto'], Decimal('90750.00'))

    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2026-10-15')
    def test_compensa_faltantes_con_extras_caso_andres_g01(self):
        from gestion_mantenimiento.users.nomina import calcular_periodo

        inicio = date(2026, 11, 2)
        entrada_corta = timezone.make_aware(
            datetime.combine(inicio, datetime.min.time().replace(hour=7, minute=34))
        )
        RegistroAsistencia.objects.create(
            usuario=self.user,
            fecha=inicio,
            hora_entrada=entrada_corta,
            hora_salida=entrada_corta.replace(hour=14, minute=0),
        )

        for offset in range(1, 9):
            fecha = inicio + timedelta(days=offset)
            entrada = timezone.make_aware(
                datetime.combine(fecha, datetime.min.time().replace(hour=7))
            )
            duracion = timedelta(hours=9, minutes=7 if offset == 8 else 5)
            RegistroAsistencia.objects.create(
                usuario=self.user,
                fecha=fecha,
                hora_entrada=entrada,
                hora_salida=entrada + duracion,
            )

        resultado = calcular_periodo(self.user, inicio, inicio + timedelta(days=8))

        self.assertEqual(resultado['dias_trabajados'], 9)
        self.assertEqual(resultado['detalles']['dias'][0]['horas'], 5.93)
        self.assertEqual(resultado['horas_faltantes'], Decimal('1.07'))
        self.assertEqual(resultado['horas_compensadas'], Decimal('1.07'))
        self.assertEqual(resultado['horas_extras_brutas'], Decimal('12.68'))
        self.assertEqual(resultado['horas_extras'], Decimal('11.61'))

    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2026-10-15')
    def test_almuerzo_fijo_genera_faltante_y_compensa_con_extras_de_otro_dia(self):
        from gestion_mantenimiento.users.nomina import calcular_periodo

        inicio = date(2026, 11, 2)
        for offset, entrada_hora, salida_hora in (
            (0, (9, 0), (16, 0)),
            (1, (8, 0), (16, 0)),
        ):
            fecha = inicio + timedelta(days=offset)
            entrada = timezone.make_aware(
                datetime.combine(
                    fecha,
                    datetime.min.time().replace(
                        hour=entrada_hora[0],
                        minute=entrada_hora[1],
                    ),
                )
            )
            salida = timezone.make_aware(
                datetime.combine(
                    fecha,
                    datetime.min.time().replace(
                        hour=salida_hora[0],
                        minute=salida_hora[1],
                    ),
                )
            )
            RegistroAsistencia.objects.create(
                usuario=self.user,
                fecha=fecha,
                hora_entrada=entrada,
                hora_salida=salida,
            )

        resultado = calcular_periodo(self.user, inicio, inicio + timedelta(days=1))

        self.assertEqual(resultado['detalles']['dias'][0]['horas_presencia'], 7.0)
        self.assertEqual(resultado['detalles']['dias'][0]['almuerzo'], 0.5)
        self.assertEqual(resultado['detalles']['dias'][0]['horas'], 6.5)
        self.assertEqual(resultado['horas_faltantes'], Decimal('0.50'))
        self.assertEqual(resultado['horas_compensadas'], Decimal('0.50'))
        self.assertEqual(resultado['horas_extras_brutas'], Decimal('0.50'))
        self.assertEqual(resultado['horas_extras'], Decimal('0.00'))

    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2026-10-15')
    def test_pago_mixto_no_compensa_faltantes_con_horas_extras(self):
        from gestion_mantenimiento.users.nomina import calcular_periodo

        self.config.tipo_pago = 'mixto'
        self.config.valor_hora_normal = Decimal('20000.00')
        self.config.save()
        inicio = date(2026, 11, 2)
        for offset, hora_inicio, duracion in (
            (0, 9, timedelta(hours=7)),
            (1, 8, timedelta(hours=8)),
        ):
            fecha = inicio + timedelta(days=offset)
            entrada = timezone.make_aware(
                datetime.combine(fecha, datetime.min.time().replace(hour=hora_inicio))
            )
            RegistroAsistencia.objects.create(
                usuario=self.user,
                fecha=fecha,
                hora_entrada=entrada,
                hora_salida=entrada + duracion,
            )

        resultado = calcular_periodo(self.user, inicio, inicio + timedelta(days=1))

        self.assertEqual(resultado['horas_faltantes'], Decimal('0.50'))
        self.assertEqual(resultado['horas_compensadas'], Decimal('0.00'))
        self.assertEqual(resultado['horas_faltantes_sin_cubrir'], Decimal('0.00'))
        self.assertEqual(resultado['horas_extras_brutas'], Decimal('0.50'))
        self.assertEqual(resultado['horas_extras'], Decimal('0.50'))
        self.assertEqual(resultado['monto_descuento_faltantes'], Decimal('0.00'))

    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2026-10-15')
    def test_faltantes_sin_cubrir_se_descontabilizan_a_tarifa_hora_base(self):
        from gestion_mantenimiento.users.nomina import calcular_periodo

        self.config.valor_dia = Decimal('140000.00')
        self.config.valor_hora_normal = None
        self.config.save()

        fecha = date(2026, 11, 2)
        entrada = timezone.make_aware(
            datetime.combine(fecha, datetime.min.time().replace(hour=9))
        )
        RegistroAsistencia.objects.create(
            usuario=self.user,
            fecha=fecha,
            hora_entrada=entrada,
            hora_salida=entrada + timedelta(hours=7),
        )

        resultado = calcular_periodo(self.user, fecha, fecha)
        descuento_faltante = resultado['detalles']['descuentos'][-1]

        self.assertEqual(resultado['horas_extras'], Decimal('0.00'))
        self.assertEqual(resultado['horas_faltantes'], Decimal('0.50'))
        self.assertEqual(resultado['horas_faltantes_sin_cubrir'], Decimal('0.50'))
        self.assertEqual(resultado['tarifa_hora_base'], Decimal('20000.00'))
        self.assertEqual(resultado['monto_descuento_faltantes'], Decimal('10000.00'))
        self.assertEqual(resultado['total_descuentos'], Decimal('10000.00'))
        self.assertEqual(descuento_faltante['tipo'], 'horas_faltantes')
        self.assertEqual(descuento_faltante['monto'], 10000.0)
        self.assertEqual(
            descuento_faltante['descripcion'],
            'Horas faltantes sin cubrir (0.50 h)',
        )

    @override_settings(
        NOMINA_FECHA_VIGENCIA_ALMUERZO='2026-10-15',
        TIME_ZONE='America/Bogota',
    )
    def test_horas_nocturnas_solapan_franja_local_y_acotan_jornada(self):
        from gestion_mantenimiento.users.nomina import horas_nocturnas_en_registro

        def registro_local(fecha, hora_entrada, hora_salida):
            entrada_local = datetime.combine(
                fecha,
                datetime.min.time().replace(
                    hour=hora_entrada[0],
                    minute=hora_entrada[1],
                ),
            )
            salida_local = datetime.combine(
                fecha + timedelta(days=hora_salida[0] < hora_entrada[0]),
                datetime.min.time().replace(
                    hour=hora_salida[0],
                    minute=hora_salida[1],
                ),
            )
            entrada_utc = (entrada_local + timedelta(hours=5)).replace(
                tzinfo=datetime_timezone.utc
            )
            salida_utc = (salida_local + timedelta(hours=5)).replace(
                tzinfo=datetime_timezone.utc
            )
            return SimpleNamespace(
                fecha=fecha,
                hora_entrada=entrada_utc,
                hora_salida=salida_utc,
                horas_trabajadas=None,
            )

        fecha = date(2026, 11, 2)
        self.assertEqual(
            horas_nocturnas_en_registro(
                registro_local(fecha, (13, 0), (21, 40))
            ),
            Decimal('2.67'),
        )
        self.assertEqual(
            horas_nocturnas_en_registro(
                registro_local(fecha, (5, 55), (7, 0))
            ),
            Decimal('0.08'),
        )
        turno_nocturno = registro_local(fecha, (20, 0), (5, 0))
        self.assertEqual(
            horas_nocturnas_en_registro(turno_nocturno),
            Decimal('8.50'),
        )

    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2026-10-15')
    def test_feriado_calendario_aplica_recargo_incluso_a_pago_por_dia(self):
        from gestion_mantenimiento.users.nomina import calcular_periodo

        self.config.valor_dia = Decimal('140000.00')
        self.config.valor_hora_normal = None
        self.config.save()
        fecha = date(2026, 11, 2)
        CalendarioTecnico.objects.create(
            usuario=self.user,
            fecha=fecha,
            tipo='feriado',
            horas_esperadas=Decimal('8.00'),
        )
        entrada = timezone.make_aware(
            datetime.combine(fecha, datetime.min.time().replace(hour=8))
        )
        RegistroAsistencia.objects.create(
            usuario=self.user,
            fecha=fecha,
            hora_entrada=entrada,
            hora_salida=entrada + timedelta(hours=8),
        )

        resultado = calcular_periodo(self.user, fecha, fecha)

        self.assertEqual(resultado['horas_festivas'], Decimal('7.50'))
        self.assertEqual(
            resultado['detalles']['monto_recargo_festivo'],
            112500.0,
        )
        self.assertTrue(resultado['detalles']['dias'][0]['festivo'])

    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2026-10-15')
    def test_jornada_diaria_usa_configuracion_y_horas_esperadas_especiales(self):
        from gestion_mantenimiento.users.nomina import calcular_periodo

        self.config.horas_semana_estandar = 48
        self.config.save()
        inicio = date(2026, 11, 2)
        CalendarioTecnico.objects.create(
            usuario=self.user,
            fecha=inicio,
            tipo='descanso',
            horas_esperadas=Decimal('4.50'),
        )
        entrada = timezone.make_aware(
            datetime.combine(inicio, datetime.min.time().replace(hour=8))
        )
        RegistroAsistencia.objects.create(
            usuario=self.user,
            fecha=inicio,
            hora_entrada=entrada,
            hora_salida=entrada + timedelta(hours=5),
        )

        resultado = calcular_periodo(self.user, inicio, inicio)

        self.assertEqual(resultado['limite_diario'], Decimal('8.00'))
        self.assertEqual(resultado['detalles']['dias'][0]['horas_esperadas'], 4.5)
        self.assertEqual(resultado['horas_extras_brutas'], Decimal('0.00'))
        self.assertEqual(resultado['horas_faltantes'], Decimal('0.00'))


class DashboardSolicitudesSinTecnicoTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='jefe-dashboard-solicitudes',
            password='test-password',
        )
        self.user.groups.add(Group.objects.get_or_create(name='Admin')[0])
        self.client.force_login(self.user)
        self.client.session['tipo_cuenta'] = 'jefe_de_area'
        self.client.session.save()
        self.ubicacion = Ubicacion.objects.create(
            nombre='Ubicación dashboard solicitudes',
            codigo='UBI-DASH-SOL',
        )
        self.equipo = Equipo.objects.create(
            nombre='Equipo dashboard solicitudes',
            codigo='EQ-DASH-SOL',
            ubicacion=self.ubicacion,
        )
        self.estado_solicitado = Estado.objects.get_or_create(nombre='solicitado')[0]

    def crear_solicitud(self, descripcion, estado=None):
        return Solicitud.objects.create(
            creado_por=self.user.username,
            descripcion_problema=descripcion,
            equipo=self.equipo,
            ubicacion=self.ubicacion,
            estado=estado or self.estado_solicitado,
        )

    def test_dashboard_counts_only_solicitudes_without_assigned_technician(self):
        self.crear_solicitud('Sin OT')

        ot_sin_tecnico = self.crear_solicitud('OT sin técnico')
        OrdenTrabajo.objects.create(
            solicitud=ot_sin_tecnico,
            tecnico_asignado='',
            estado=self.estado_solicitado,
        )

        ot_con_tecnico = self.crear_solicitud('OT con técnico')
        OrdenTrabajo.objects.create(
            solicitud=ot_con_tecnico,
            tecnico_asignado='tecnico-asignado',
            estado=self.estado_solicitado,
        )

        estado_en_proceso = Estado.objects.get_or_create(nombre='en proceso')[0]
        self.crear_solicitud('No solicitada', estado=estado_en_proceso)

        solicitud_ot_en_proceso_sin_tecnico = self.crear_solicitud('OT en proceso sin técnico')
        OrdenTrabajo.objects.create(
            solicitud=solicitud_ot_en_proceso_sin_tecnico,
            tecnico_asignado='',
            estado=estado_en_proceso,
        )

        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['solicitudes_solicitadas'], 2)


class DashboardTecnicoTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='tecnico-dashboard-h3',
            password='test-password',
        )
        self.user.groups.add(Group.objects.get_or_create(name='Tecnico')[0])
        self.client.force_login(self.user)
        self.client.session['tipo_cuenta'] = 'tecnico'
        self.client.session.save()

    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2000-01-01')
    def test_dashboard_muestra_resumen_semanal(self):
        RegistroAsistencia.objects.create(
            usuario=self.user,
            fecha=timezone.localdate(),
            hora_entrada=timezone.now() - timedelta(hours=4),
            hora_salida=timezone.now(),
        )

        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertIn('horas_semana', response.context)
        self.assertEqual(response.context['horas_semana'], Decimal('3.50'))
        self.assertContains(response, 'Esta semana')

    def test_dashboard_muestra_historial_asistencia(self):
        RegistroAsistencia.objects.create(
            usuario=self.user,
            fecha=timezone.localdate(),
            hora_entrada=timezone.now() - timedelta(hours=4),
            hora_salida=timezone.now(),
        )

        response = self.client.get(reverse('dashboard'))

        self.assertIn('historial_asistencia', response.context)
        self.assertGreaterEqual(len(response.context['historial_asistencia']), 1)
        self.assertContains(response, 'Últimos 7 días')

    def test_dashboard_muestra_agenda_de_hoy(self):
        ubicacion = Ubicacion.objects.create(
            nombre='Ubicación prueba',
            codigo='UBI-H3',
        )
        equipo = Equipo.objects.create(
            nombre='Equipo prueba',
            codigo='EQ-H3',
            ubicacion=ubicacion,
        )
        estado = Estado.objects.get_or_create(nombre='en proceso')[0]
        solicitud = Solicitud.objects.create(
            creado_por=self.user.username,
            descripcion_problema='Agenda del técnico',
            equipo=equipo,
            ubicacion=ubicacion,
            estado=estado,
        )
        OrdenTrabajo.objects.create(
            solicitud= solicitud,
            tecnico_asignado=self.user.username,
            fecha_actividad=timezone.now(),
            estado=estado,
        )

        response = self.client.get(reverse('dashboard'))

        self.assertIn('ots_hoy', response.context)
        self.assertGreaterEqual(len(response.context['ots_hoy']), 1)
        self.assertContains(response, 'Mi agenda de hoy')
        self.assertContains(response, 'OT-')


class ReportesNominaTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_user(
            username='admin-reportes',
            password='test-password',
            is_staff=True,
        )
        self.client.force_login(self.admin)

    def test_reportes_renderizan_resumen_y_filtros(self):
        response = self.client.get(
            reverse('nomina_reportes'),
            {'periodo': 'mensual', 'desde': '2026-10-01', 'hasta': '2026-10-31'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Reportes de Nómina')
        self.assertContains(response, 'Exportar a Excel')
        self.assertContains(response, 'Novedades diarias')
        self.assertEqual(response.context['fecha_inicio'], date(2026, 10, 1))
        self.assertEqual(response.context['fecha_fin'], date(2026, 10, 31))

    def test_vistas_nomina_usan_quincena_actual_por_defecto(self):
        casos = (
            (date(2026, 10, 15), date(2026, 9, 30), date(2026, 10, 14)),
            (date(2026, 10, 29), date(2026, 10, 15), date(2026, 10, 30)),
        )
        for hoy, inicio_esperado, fin_esperado in casos:
            with self.subTest(hoy=hoy), patch(
                'gestion_mantenimiento.users.views.timezone.localdate',
                return_value=hoy,
            ):
                for url_name in ('nomina_supervisor', 'nomina_reportes'):
                    response = self.client.get(reverse(url_name))

                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.context['fecha_inicio'], inicio_esperado)
                    self.assertEqual(response.context['fecha_fin'], fin_esperado)

    def test_vista_supervisor_respeta_fechas_manuales(self):
        with patch(
            'gestion_mantenimiento.users.views.timezone.localdate',
            return_value=date(2026, 10, 29),
        ):
            response = self.client.get(
                reverse('nomina_supervisor'),
                {'desde': '2026-09-10', 'hasta': '2026-09-20'},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['fecha_inicio'], date(2026, 9, 10))
        self.assertEqual(response.context['fecha_fin'], date(2026, 9, 20))

    @override_settings(NOMINA_FECHA_VIGENCIA_ALMUERZO='2026-10-15')
    def test_export_excel_devuelve_workbook_valido(self):
        tecnico = get_user_model().objects.create_user(
            username='tecnico-excel-novedades',
            password='test-password',
        )
        tecnico.groups.add(Group.objects.get_or_create(name='Tecnico')[0])
        fecha = date(2026, 10, 29)
        entrada = timezone.make_aware(datetime.combine(fecha, datetime.min.time().replace(hour=8)))
        RegistroAsistencia.objects.create(
            usuario=tecnico,
            fecha=fecha,
            hora_entrada=entrada,
            hora_salida=entrada + timedelta(hours=8),
        )

        response = self.client.get(
            reverse('nomina_reporte_export_excel'),
            {'desde': '2026-10-29', 'hasta': '2026-10-31'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        self.assertTrue(response.content.startswith(b'PK\x03\x04'))
        self.assertIn('Content-Disposition', response)

        from io import BytesIO
        from openpyxl import load_workbook

        workbook = load_workbook(BytesIO(response.content), data_only=True)
        self.assertEqual(workbook.sheetnames, ['Nómina', 'Novedades diarias'])
        self.assertEqual(workbook['Nómina']['C4'].value, 7.5)
        self.assertEqual(workbook['Nómina']['E4'].value, 0.5)
        self.assertEqual(workbook['Novedades diarias']['C2'].value, 7.5)
        self.assertEqual(workbook['Novedades diarias']['E2'].value, 0.5)


class RegenerarRecibosTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='tecnico_regenerar',
            password='test-password',
        )
        self.grupo_tecnico = Group.objects.get_or_create(name='Tecnico')[0]
        self.user.groups.add(self.grupo_tecnico)
        ConfiguracionPago.objects.create(
            usuario=self.user,
            tipo_pago='por_dia',
            valor_dia=Decimal('100000.00'),
        )
        self.admin = get_user_model().objects.create_user(
            username='admin_regenerar',
            password='test-password',
            is_staff=True,
        )
        self.client.force_login(self.admin)
        self.fecha_inicio = date(2026, 10, 1)
        self.fecha_fin = date(2026, 10, 15)

    def _crear_asistencia(self, fecha):
        hora_inicio = datetime.combine(fecha, datetime.min.time().replace(hour=8))
        hora_fin = datetime.combine(fecha, datetime.min.time().replace(hour=16))
        RegistroAsistencia.objects.create(
            usuario=self.user,
            fecha=fecha,
            hora_entrada=timezone.make_aware(hora_inicio),
            hora_salida=timezone.make_aware(hora_fin),
        )

    def _post_generar(self):
        return self.client.post(
            reverse('nomina_generar_recibos'),
            {
                'fecha_inicio': self.fecha_inicio.isoformat(),
                'fecha_fin': self.fecha_fin.isoformat(),
                'tipo_periodo': 'quincenal',
            },
        )

    def _crear_recibo(self, estado='borrador', usuario=None):
        return ReciboPago.objects.create(
            usuario=usuario or self.user,
            tipo_periodo='quincenal',
            fecha_inicio=self.fecha_inicio,
            fecha_fin=self.fecha_fin,
            dias_trabajados=1,
            bruto=Decimal('100000.00'),
            neto=Decimal('100000.00'),
            estado=estado,
        )

    def test_regenerar_borrador_actualiza_datos(self):
        recibo_viejo = self._crear_recibo()
        self._crear_asistencia(self.fecha_inicio)
        self._crear_asistencia(self.fecha_inicio + timedelta(days=1))

        response = self._post_generar()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response['Location'],
            f"{reverse('nomina_supervisor')}?desde=2026-10-01&hasta=2026-10-15&periodo=quincenal",
        )
        recibos = ReciboPago.objects.filter(
            usuario=self.user,
            tipo_periodo='quincenal',
            fecha_inicio=self.fecha_inicio,
            fecha_fin=self.fecha_fin,
        )
        self.assertEqual(recibos.count(), 1)
        recibo_nuevo = recibos.get()
        self.assertNotEqual(recibo_nuevo.id, recibo_viejo.id)
        self.assertEqual(recibo_nuevo.dias_trabajados, 2)
        self.assertEqual(recibo_nuevo.bruto, Decimal('200000.00'))

    def test_regeneracion_masiva_no_modifica_aprobado_ni_pagado(self):
        aprobado = self._crear_recibo(estado='aprobado')
        otro_tecnico = get_user_model().objects.create_user(username='tecnico_pagado')
        otro_tecnico.groups.add(self.grupo_tecnico)
        ConfiguracionPago.objects.create(
            usuario=otro_tecnico,
            tipo_pago='por_dia',
            valor_dia=Decimal('100000.00'),
        )
        pagado = self._crear_recibo(estado='pagado', usuario=otro_tecnico)

        self._post_generar()

        aprobado.refresh_from_db()
        pagado.refresh_from_db()
        self.assertEqual(aprobado.estado, 'aprobado')
        self.assertEqual(aprobado.bruto, Decimal('100000.00'))
        self.assertEqual(pagado.estado, 'pagado')
        self.assertEqual(pagado.bruto, Decimal('100000.00'))

    def test_recalcular_recibo_borrador_conserva_id_actualiza_datos(self):
        recibo = self._crear_recibo()
        recibo_id = recibo.id
        recibo.pdf_path = 'recibo-anterior.pdf'
        recibo.enviado_por_email = True
        recibo.fecha_envio = timezone.now()
        recibo.save()
        self._crear_asistencia(self.fecha_inicio)
        self._crear_asistencia(self.fecha_inicio + timedelta(days=1))

        detalle = self.client.get(reverse('nomina_recibo_detalle', args=[recibo_id]))
        self.assertContains(detalle, 'Recalcular')

        response = self.client.post(
            reverse('nomina_recibo_recalcular', args=[recibo_id]),
        )

        self.assertEqual(response.status_code, 302)
        recibo.refresh_from_db()
        self.assertEqual(recibo.id, recibo_id)
        self.assertEqual(recibo.dias_trabajados, 2)
        self.assertEqual(recibo.bruto, Decimal('200000.00'))
        self.assertEqual(recibo.pdf_path, '')
        self.assertFalse(recibo.enviado_por_email)
        self.assertIsNone(recibo.fecha_envio)

    def test_recalcular_no_modifica_recibo_aprobado(self):
        recibo = self._crear_recibo(estado='aprobado')
        detalle = self.client.get(
            reverse('nomina_recibo_detalle', args=[recibo.id]),
        )
        self.assertNotContains(detalle, 'Recalcular')
        response = self.client.post(
            reverse('nomina_recibo_recalcular', args=[recibo.id]),
        )

        self.assertEqual(response.status_code, 302)
        recibo.refresh_from_db()
        self.assertEqual(recibo.estado, 'aprobado')
        self.assertEqual(recibo.bruto, Decimal('100000.00'))

    def test_detalle_recibo_muestra_tabla_diaria_y_desglose_localizado(self):
        recibo = self._crear_recibo()
        recibo.bruto = Decimal('1600000.00')
        recibo.total_descuentos = Decimal('10000.00')
        recibo.neto = Decimal('1590000.00')
        recibo.detalles = {
            'monto_base': 1500000,
            'monto_extras': 20000,
            'monto_recargo_nocturno': 50000,
            'monto_recargo_festivo': 30000,
            'horas_esperadas': 7.0,
            'horas_efectivas': 7.5,
            'horas_extras_brutas': 1.0,
            'horas_compensadas': 0.5,
            'dias': [{
                'fecha': '2026-10-01',
                'hora_entrada': '08:00',
                'hora_salida': '16:00',
                'horas_presencia': 8.0,
                'almuerzo': 0.5,
                'horas': 7.5,
                'horas_faltantes': 0.0,
                'horas_extras': 1.0,
                'nocturnas': 0.0,
                'festivo': False,
            }],
            'descuentos': [{
                'tipo': 'horas_faltantes',
                'monto': 10000,
                'descripcion': 'Horas faltantes sin cubrir (0.50 h)',
            }],
        }
        recibo.save()

        response = self.client.get(
            reverse('nomina_recibo_detalle', args=[recibo.id]),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Detalle diario de asistencia')
        self.assertContains(response, '08:00')
        self.assertContains(response, 'Pago base')
        self.assertContains(response, 'Horas extras netas')
        self.assertContains(response, 'Recargo nocturno')
        self.assertContains(response, 'Recargo festivo')
        self.assertContains(response, 'Horas faltantes sin cubrir')
        self.assertContains(response, '1.500.000,00')
