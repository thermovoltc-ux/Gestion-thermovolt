from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db.models.deletion import ProtectedError
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from gestion_mantenimiento.Activos.models import Equipo, Ubicacion
from gestion_mantenimiento.Gestion_ot.models import (
    Estado,
    Material,
    MaterialOT,
    OrdenTrabajo,
)
from gestion_mantenimiento.notificaciones.models import Notificacion
from gestion_mantenimiento.solicitudes.models import Solicitud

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
from .services import (
    aplicar_conteo_fisico,
    asignar_herramienta_servicio,
    asegurar_producto_desde_material,
    asegurar_maletin_tecnico,
    cambiar_estado_mantenimiento_herramienta,
    devolver_herramienta_servicio,
    procesar_recepcion_compra,
    procesar_transferencia_bodega,
    registrar_compra_rapida_campo_ot,
)


class ProductoStockTests(TestCase):
    def setUp(self):
        self.usuario = get_user_model().objects.create_user(
            username='almacen-test',
            password='test-password',
        )
        self.categoria = CategoriaProducto.objects.create(nombre='Repuestos')
        self.producto = Producto.objects.create(
            codigo='REP-001',
            nombre='Rodamiento',
            categoria=self.categoria,
            unidad_medida='Unidad',
        )

    def crear_movimiento(self, tipo, cantidad):
        return MovimientoInventario.objects.create(
            producto=self.producto,
            tipo=tipo,
            cantidad=Decimal(cantidad),
            costo_unitario=Decimal('1250.00'),
            usuario=self.usuario,
        )

    def test_stock_sum_entries_subtracts_exits_and_applies_signed_adjustments(self):
        self.crear_movimiento(MovimientoInventario.ENTRADA, '10.000')
        self.crear_movimiento(MovimientoInventario.SALIDA, '4.000')
        self.crear_movimiento(MovimientoInventario.AJUSTE, '-1.000')

        self.assertEqual(self.producto.stock, Decimal('5'))

    def test_weighted_average_reflects_remaining_inventory_after_exits(self):
        for tipo, cantidad, costo in (
            (MovimientoInventario.ENTRADA, '10.000', '10.00'),
            (MovimientoInventario.SALIDA, '4.000', '0.00'),
            (MovimientoInventario.ENTRADA, '10.000', '20.00'),
        ):
            MovimientoInventario.objects.create(
                producto=self.producto,
                tipo=tipo,
                cantidad=Decimal(cantidad),
                costo_unitario=Decimal(costo),
                usuario=self.usuario,
            )

        self.assertEqual(self.producto.stock, Decimal('16'))
        self.assertEqual(self.producto.costo_promedio_actual, Decimal('16.25'))

    def test_new_product_has_zero_stock(self):
        self.assertEqual(self.producto.stock, Decimal('0'))

    def test_ensure_product_from_material_reuses_unassociated_product_by_name(self):
        material = Material.objects.create(
            codigo='MAT-RODAMIENTO',
            categoria='repuestos',
            nombre=self.producto.nombre,
            costo_base=Decimal('12.00'),
            precio_venta_sugerido=Decimal('17.14'),
        )

        producto = asegurar_producto_desde_material(material)

        self.assertEqual(producto.pk, self.producto.pk)
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.material_asociado_id, material.pk)

    def test_ensure_product_from_material_creates_active_product(self):
        material = Material.objects.create(
            codigo='SYNC-001',
            categoria='repuestos',
            nombre='Producto sincronizado nuevo',
            costo_base=Decimal('12.00'),
            precio_venta_sugerido=Decimal('17.14'),
        )

        producto = asegurar_producto_desde_material(material)

        self.assertEqual(producto.codigo, material.codigo)
        self.assertEqual(producto.nombre, material.nombre)
        self.assertEqual(producto.unidad_medida, 'Unidad')
        self.assertTrue(producto.activo)
        self.assertEqual(producto.material_asociado_id, material.pk)

    def test_ensure_product_from_material_generates_code_when_material_code_is_taken(self):
        material = Material.objects.create(
            codigo=self.producto.codigo,
            categoria='repuestos',
            nombre='Producto con código ocupado',
            costo_base=Decimal('12.00'),
            precio_venta_sugerido=Decimal('17.14'),
        )

        producto = asegurar_producto_desde_material(material)

        self.assertNotEqual(producto.codigo, material.codigo)
        self.assertEqual(producto.codigo, 'REP-002')

    def test_product_code_is_generated_from_product_type(self):
        repuesto = Producto.objects.create(
            nombre='Filtro de aire',
            categoria=self.categoria,
            unidad_medida='Unidad',
        )
        herramienta = Producto.objects.create(
            nombre='Taladro',
            tipo_producto=Producto.HERRAMIENTA,
            categoria=self.categoria,
            unidad_medida='Unidad',
        )

        self.assertEqual(repuesto.codigo, 'REP-002')
        self.assertEqual(herramienta.codigo, 'HER-001')

    def test_movements_cannot_be_changed_or_deleted(self):
        movimiento = self.crear_movimiento(MovimientoInventario.ENTRADA, '2.000')

        with self.assertRaises(ValidationError):
            movimiento.save()
        with self.assertRaises(ValidationError):
            MovimientoInventario.objects.filter(pk=movimiento.pk).update(cantidad=Decimal('3'))
        with self.assertRaises(ValidationError):
            movimiento.delete()
        with self.assertRaises(ValidationError):
            MovimientoInventario.objects.filter(pk=movimiento.pk).delete()

    def test_entry_quantity_must_be_positive_and_adjustment_nonzero(self):
        for tipo, cantidad in (
            (MovimientoInventario.ENTRADA, '0'),
            (MovimientoInventario.SALIDA, '-1'),
            (MovimientoInventario.AJUSTE, '0'),
        ):
            with self.subTest(tipo=tipo, cantidad=cantidad):
                with self.assertRaises(ValidationError):
                    self.crear_movimiento(tipo, cantidad)

    def test_products_with_movements_cannot_be_deleted(self):
        self.crear_movimiento(MovimientoInventario.ENTRADA, '1.000')

        with self.assertRaises(ProtectedError):
            self.producto.delete()


class AlmacenViewsTests(TestCase):
    def setUp(self):
        self.usuario = get_user_model().objects.create_user(
            username='almacen-view-test',
            password='test-password',
        )
        self.client.force_login(self.usuario)
        self.categoria = CategoriaProducto.objects.create(nombre='Eléctricos')
        self.producto = Producto.objects.create(
            codigo='ELEC-001',
            nombre='Automático',
            categoria=self.categoria,
            unidad_medida='Unidad',
            stock_minimo=Decimal('4'),
        )

    def crear_movimiento(self, tipo, cantidad):
        return MovimientoInventario.objects.create(
            producto=self.producto,
            tipo=tipo,
            cantidad=Decimal(cantidad),
            costo_unitario=Decimal('2500.00'),
            usuario=self.usuario,
        )

    def crear_herramienta(self, identificador='SERIE-001'):
        return HerramientaUnidad.objects.create(
            producto=self.producto,
            identificador_unico=identificador,
        )

    def test_product_list_shows_calculated_stock(self):
        session = self.client.session
        session['tipo_cuenta'] = 'administrador'
        session.save()
        material = Material.objects.create(
            codigo='REP-LIST-01',
            categoria='repuestos',
            nombre='Contactor de búsqueda',
            costo_base=Decimal('100.00'),
            precio_venta_sugerido=Decimal('142.86'),
        )
        self.producto.material_asociado = material
        self.producto.save(update_fields=['material_asociado'])
        self.crear_movimiento(MovimientoInventario.ENTRADA, '5')
        self.crear_movimiento(MovimientoInventario.SALIDA, '1')

        response = self.client.get(
            reverse('almacen:lista_productos'),
            {'q': 'Contactor de búsqueda'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['productos'][0].stock_actual, Decimal('4'))
        self.assertContains(response, '4,000')
        self.assertContains(response, 'warehouse-stock-low')
        self.assertContains(response, 'ds-table')
        self.assertContains(
            response,
            f'href="{reverse("almacen:lista_productos")}"',
        )
        self.assertContains(response, 'REP-LIST-01')
        self.assertContains(response, 'Contactor de búsqueda')

    def test_staff_can_update_associated_material_prices_from_product_editor(self):
        material = Material.objects.create(
            codigo='REP-EDIT-01',
            categoria='repuestos',
            nombre='Contactor',
            costo_base=Decimal('100.00'),
            precio_venta_sugerido=Decimal('142.86'),
        )
        self.usuario.is_staff = True
        self.usuario.save(update_fields=['is_staff'])

        response = self.client.post(
            reverse('almacen:editar_producto', args=[self.producto.pk]),
            {
                'codigo': self.producto.codigo,
                'nombre': 'Automático actualizado',
                'categoria': self.categoria.pk,
                'unidad_medida': self.producto.unidad_medida,
                'stock_minimo': '5.000',
                'material_asociado': material.pk,
                'nombre_material': 'Contactor ajustado',
                'costo_base': '125.50',
                'precio_venta_sugerido': '179.29',
            },
        )

        self.assertRedirects(response, reverse('almacen:lista_productos'))
        self.producto.refresh_from_db()
        material.refresh_from_db()
        self.assertEqual(self.producto.nombre, 'Automático actualizado')
        self.assertEqual(self.producto.material_asociado, material)
        self.assertEqual(material.nombre, 'Contactor ajustado')
        self.assertEqual(material.costo_base, Decimal('125.50'))
        self.assertEqual(material.precio_venta_sugerido, Decimal('179.29'))

    def test_non_admin_cannot_edit_product_catalog(self):
        response = self.client.get(
            reverse('almacen:editar_producto', args=[self.producto.pk]),
        )

        self.assertEqual(response.status_code, 403)

    def test_insufficient_stock_exit_is_not_saved(self):
        self.crear_movimiento(MovimientoInventario.ENTRADA, '2')

        response = self.client.post(
            reverse('almacen:registrar_salida'),
            {
                'producto': self.producto.pk,
                'cantidad': '3',
                'costo_unitario': '',
                'documento_referencia': 'REQ-001',
                'observaciones': '',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Stock insuficiente')
        self.assertEqual(
            MovimientoInventario.objects.filter(
                producto=self.producto,
                tipo=MovimientoInventario.SALIDA,
            ).count(),
            0,
        )
        self.assertEqual(self.producto.stock, Decimal('2'))

    def test_exit_with_sufficient_stock_is_saved_and_reduces_stock(self):
        self.crear_movimiento(MovimientoInventario.ENTRADA, '5')

        response = self.client.post(
            reverse('almacen:registrar_salida'),
            {
                'producto': self.producto.pk,
                'cantidad': '2',
                'costo_unitario': '',
                'documento_referencia': 'REQ-002',
                'observaciones': 'Uso en mantenimiento',
            },
        )

        self.assertRedirects(
            response,
            f"{reverse('almacen:lista_movimientos')}?producto={self.producto.pk}",
        )
        salida = MovimientoInventario.objects.get(tipo=MovimientoInventario.SALIDA)
        self.assertEqual(salida.usuario, self.usuario)
        self.assertEqual(salida.costo_unitario, Decimal('0'))
        self.assertEqual(self.producto.stock, Decimal('3'))

    def test_quick_product_creation_returns_json_and_can_be_used_for_entry(self):
        self.usuario.is_staff = True
        self.usuario.save(update_fields=['is_staff'])
        material = Material.objects.create(
            codigo='REP-QUICK-01',
            categoria='repuestos',
            nombre='Producto rápido',
            costo_base=Decimal('100.00'),
            precio_venta_sugerido=Decimal('140.00'),
        )
        response = self.client.post(
            reverse('almacen:crear_producto_rapido'),
            {
                'nombre': 'Producto rápido',
                'tipo_producto': Producto.REPUESTO,
                'unidad_medida': 'Unidad',
                'stock_minimo': '0',
                'material_asociado': '',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 201)
        payload = response.json()
        producto = Producto.objects.get(pk=payload['id'])
        self.assertEqual(payload['label'], 'REP-001 — Producto rápido')
        self.assertEqual(producto.tipo_producto, Producto.REPUESTO)
        self.assertEqual(producto.material_asociado, material)
        self.assertEqual(producto.stock, Decimal('0'))

        entrada_response = self.client.post(
            reverse('almacen:registrar_entrada'),
            {
                'producto': producto.pk,
                'cantidad': '4',
                'costo_unitario': '8500.00',
                'documento_referencia': 'COMPRA-QUICK',
                'observaciones': '',
            },
        )

        self.assertRedirects(
            entrada_response,
            f"{reverse('almacen:lista_movimientos')}?producto={producto.pk}",
        )
        self.assertEqual(producto.stock, Decimal('4'))
        self.assertEqual(
            MovimientoInventario.objects.get(producto=producto).tipo,
            MovimientoInventario.ENTRADA,
        )

    def test_movement_form_renders_product_search_and_quick_create_dialog(self):
        response = self.client.get(reverse('almacen:registrar_entrada'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'movement-product-search')
        self.assertContains(response, 'warehouse-products')
        self.assertContains(response, 'quick-product-dialog')
        self.assertContains(response, 'Datos del producto')
        self.assertContains(response, 'Vincular material')
        self.assertContains(response, 'name="tipo_producto"')
        self.assertNotContains(response, 'precio_venta_sugerido')
        self.assertNotContains(response, 'nombre_material')
        self.assertContains(response, 'warehouse-dialog-body')
        self.assertContains(response, 'warehouse-dialog-header')
        self.assertContains(response, 'warehouse-form-actions')
        self.assertContains(response, 'data-product-error')
        self.assertContains(response, 'almacen_rapido.js')

    def test_invalid_product_id_renders_movement_form_without_crashing(self):
        response = self.client.post(
            reverse('almacen:registrar_entrada'),
            {
                'producto': 'not-an-id',
                'cantidad': '1',
                'costo_unitario': '100',
                'documento_referencia': '',
                'observaciones': '',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors['producto'])

    def test_quick_tool_creation_returns_json_and_tool_appears_in_list(self):
        response = self.client.post(
            reverse('almacen:crear_herramienta'),
            {
                'producto': self.producto.pk,
                'identificador_unico': 'PATRIMONIAL-123',
                'observaciones': 'Taladro asignable',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 201, response.content.decode())
        payload = response.json()
        herramienta = HerramientaUnidad.objects.get(pk=payload['id'])
        self.assertEqual(herramienta.producto, self.producto)
        self.assertEqual(herramienta.estado, HerramientaUnidad.DISPONIBLE)
        self.assertEqual(payload['identificador_unico'], 'PATRIMONIAL-123')

        list_response = self.client.get(reverse('almacen:lista_herramientas'))

        self.assertEqual(list_response.status_code, 200)
        self.assertContains(list_response, 'PATRIMONIAL-123')
        self.assertContains(list_response, 'Agregar herramienta')
        self.assertContains(list_response, 'new-tool-dialog')
        self.assertContains(list_response, 'warehouse-dialog-body--tool')
        self.assertContains(list_response, 'warehouse-search-icon')
        self.assertContains(list_response, 'new-tool-product-dialog')
        self.assertContains(list_response, 'Solo herramientas')

    def test_quick_tool_modal_can_create_product_and_select_it(self):
        self.usuario.is_staff = True
        self.usuario.save(update_fields=['is_staff'])
        response = self.client.post(
            reverse('almacen:crear_producto_herramienta_rapido'),
            {
                'nombre': 'Taladro inalámbrico',
                'tipo_producto': Producto.HERRAMIENTA,
                'unidad_medida': 'Unidad',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 201)
        payload = response.json()
        producto = Producto.objects.get(pk=payload['id'])
        self.assertEqual(producto.codigo, 'HER-001')
        self.assertEqual(producto.tipo_producto, Producto.HERRAMIENTA)
        self.assertEqual(producto.categoria.nombre, 'Herramientas')
        self.assertEqual(payload['label'], 'HER-001 — Taladro inalámbrico')

    def test_quick_tool_modal_rejects_non_tool_product_type(self):
        self.usuario.is_staff = True
        self.usuario.save(update_fields=['is_staff'])
        response = self.client.post(
            reverse('almacen:crear_producto_herramienta_rapido'),
            {
                'nombre': 'Repuesto no herramienta',
                'tipo_producto': Producto.REPUESTO,
                'unidad_medida': 'Unidad',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('tipo_producto', response.json()['errors'])

    def test_tool_list_filter_shows_only_products_marked_as_tools(self):
        herramienta_producto = Producto.objects.create(
            codigo='HER-MANUAL-001',
            nombre='Llave de impacto',
            tipo_producto=Producto.HERRAMIENTA,
            categoria=self.categoria,
            unidad_medida='Unidad',
        )
        self.crear_herramienta('SERIE-REPUESTO')
        HerramientaUnidad.objects.create(
            producto=herramienta_producto,
            identificador_unico='SERIE-HERRAMIENTA',
        )

        response = self.client.get(
            reverse('almacen:lista_herramientas'),
            {'tipo_producto': Producto.HERRAMIENTA},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'SERIE-HERRAMIENTA')
        self.assertNotContains(response, 'SERIE-REPUESTO')

    def test_quick_tool_creation_rejects_duplicate_identifier(self):
        self.crear_herramienta('SERIE-DUPLICADA')

        response = self.client.post(
            reverse('almacen:crear_herramienta'),
            {
                'producto': self.producto.pk,
                'identificador_unico': 'SERIE-DUPLICADA',
                'observaciones': '',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn('identificador_unico', response.json()['errors'])

    def test_movements_can_be_filtered_by_product(self):
        another_product = Producto.objects.create(
            codigo='ELEC-002',
            nombre='Contactor',
            categoria=self.categoria,
            unidad_medida='Unidad',
        )
        self.crear_movimiento(MovimientoInventario.ENTRADA, '1')
        MovimientoInventario.objects.create(
            producto=another_product,
            tipo=MovimientoInventario.ENTRADA,
            cantidad=Decimal('7'),
            costo_unitario=Decimal('1000'),
            usuario=self.usuario,
        )

        response = self.client.get(
            reverse('almacen:lista_movimientos'),
            {'producto': self.producto.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['movimientos']), 1)
        self.assertEqual(
            response.context['movimientos'][0].producto_id,
            self.producto.pk,
        )

    def test_stock_below_minimum_notifies_admin_once_when_crossing_threshold(self):
        admin = get_user_model().objects.create_user(
            username='almacen-stock-admin',
            password='test-password',
        )
        admin.groups.add(Group.objects.get_or_create(name='Admin')[0])
        self.crear_movimiento(MovimientoInventario.ENTRADA, '5')

        response = self.client.post(
            reverse('almacen:registrar_salida'),
            {
                'producto': self.producto.pk,
                'cantidad': '2',
                'costo_unitario': '0',
                'documento_referencia': '',
                'observaciones': '',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Notificacion.objects.filter(
                usuario=admin,
                tipo=Notificacion.STOCK_BAJO,
            ).count(),
            1,
        )

        response = self.client.post(
            reverse('almacen:registrar_salida'),
            {
                'producto': self.producto.pk,
                'cantidad': '1',
                'costo_unitario': '0',
                'documento_referencia': '',
                'observaciones': '',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Notificacion.objects.filter(
                usuario=admin,
                tipo=Notificacion.STOCK_BAJO,
            ).count(),
            1,
        )

    def test_inventory_pages_require_login(self):
        self.client.logout()

        for route in (
            'almacen:lista_productos',
            'almacen:lista_movimientos',
            'almacen:registrar_entrada',
            'almacen:registrar_salida',
        ):
            with self.subTest(route=route):
                response = self.client.get(reverse(route))
                self.assertEqual(response.status_code, 302)

    def test_available_tool_can_be_assigned_and_creates_history(self):
        herramienta = self.crear_herramienta()
        tecnico = get_user_model().objects.create_user(
            username='tecnico-herramienta',
            first_name='Técnico',
            last_name='Prueba',
        )

        response = self.client.post(
            reverse('almacen:asignar_herramienta', args=[herramienta.pk]),
            {'tecnico': tecnico.pk, 'observaciones': 'Entrega inicial'},
        )

        self.assertRedirects(response, reverse('almacen:lista_herramientas'))
        herramienta.refresh_from_db()
        historial = HistorialHerramienta.objects.get(herramienta=herramienta)
        self.assertEqual(herramienta.estado, HerramientaUnidad.ASIGNADA)
        self.assertEqual(herramienta.tecnico_asignado, tecnico)
        self.assertIsNotNone(herramienta.fecha_asignacion)
        self.assertEqual(historial.tecnico, tecnico)
        self.assertIsNone(historial.fecha_devolucion)
        self.assertEqual(historial.observaciones, 'Entrega inicial')

    def test_return_makes_tool_available_and_closes_history(self):
        herramienta = self.crear_herramienta()
        tecnico = get_user_model().objects.create_user(username='tecnico-devolucion')
        self.client.post(
            reverse('almacen:asignar_herramienta', args=[herramienta.pk]),
            {'tecnico': tecnico.pk, 'observaciones': 'Asignada'},
        )

        response = self.client.post(
            reverse('almacen:devolver_herramienta', args=[herramienta.pk]),
            {'observaciones': 'Devuelta sin daños'},
        )

        self.assertRedirects(response, reverse('almacen:lista_herramientas'))
        herramienta.refresh_from_db()
        historial = HistorialHerramienta.objects.get(herramienta=herramienta)
        self.assertEqual(herramienta.estado, HerramientaUnidad.DISPONIBLE)
        self.assertIsNone(herramienta.tecnico_asignado)
        self.assertIsNone(herramienta.fecha_asignacion)
        self.assertIsNotNone(historial.fecha_devolucion)
        self.assertIn('Devuelta sin daños', historial.observaciones)

    def test_assigned_tool_cannot_be_assigned_to_another_technician(self):
        herramienta = self.crear_herramienta()
        primer_tecnico = get_user_model().objects.create_user(username='primer-tecnico')
        segundo_tecnico = get_user_model().objects.create_user(username='segundo-tecnico')
        self.client.post(
            reverse('almacen:asignar_herramienta', args=[herramienta.pk]),
            {'tecnico': primer_tecnico.pk, 'observaciones': ''},
        )

        response = self.client.post(
            reverse('almacen:asignar_herramienta', args=[herramienta.pk]),
            {'tecnico': segundo_tecnico.pk, 'observaciones': ''},
        )

        self.assertRedirects(response, reverse('almacen:lista_herramientas'))
        herramienta.refresh_from_db()
        self.assertEqual(herramienta.estado, HerramientaUnidad.ASIGNADA)
        self.assertEqual(herramienta.tecnico_asignado, primer_tecnico)
        self.assertEqual(HistorialHerramienta.objects.filter(
            herramienta=herramienta,
        ).count(), 1)

    def test_tool_list_filters_by_state_and_assigned_technician(self):
        herramienta = self.crear_herramienta()
        tecnico = get_user_model().objects.create_user(username='tecnico-filtro')
        self.client.post(
            reverse('almacen:asignar_herramienta', args=[herramienta.pk]),
            {'tecnico': tecnico.pk, 'observaciones': ''},
        )

        response = self.client.get(
            reverse('almacen:lista_herramientas'),
            {'estado': HerramientaUnidad.ASIGNADA, 'tecnico': tecnico.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context['herramientas']), [herramienta])
        self.assertContains(response, 'Historial')


class AlmacenProServicesTests(TestCase):
    def setUp(self):
        self.usuario = get_user_model().objects.create_user(
            username='almacen-pro-test',
            password='test-password',
        )
        self.categoria = CategoriaProducto.objects.create(nombre='Repuestos Pro')
        self.bodega_principal = Bodega.obtener_principal()

    def crear_producto(self, codigo='PRO-001', nombre='Rodamiento Pro'):
        return Producto.objects.create(
            codigo=codigo,
            nombre=nombre,
            categoria=self.categoria,
            unidad_medida='Unidad',
        )

    def crear_movimiento(
        self,
        producto,
        bodega,
        tipo,
        cantidad,
        costo='10.00',
        origen=MovimientoInventario.MANUAL,
    ):
        return MovimientoInventario.objects.create(
            producto=producto,
            bodega=bodega,
            tipo=tipo,
            origen_operacion=origen,
            cantidad=Decimal(cantidad),
            costo_unitario=Decimal(costo),
            usuario=self.usuario,
        )

    def crear_ot(self, tecnico=None):
        tecnico = tecnico or self.usuario
        estado, _ = Estado.objects.get_or_create(nombre='en proceso')
        ubicacion = Ubicacion.objects.create(
            nombre='Ubicación almacén pro',
            codigo='UBI-ALM-PRO',
        )
        equipo = Equipo.objects.create(
            nombre='Equipo almacén pro',
            codigo='EQ-ALM-PRO',
            ubicacion=ubicacion,
        )
        solicitud = Solicitud.objects.create(
            creado_por=tecnico.username,
            descripcion_problema='Prueba de integración con almacén',
            equipo=equipo,
            ubicacion=ubicacion,
            estado=estado,
        )
        return OrdenTrabajo.objects.create(
            solicitud=solicitud,
            tecnico_asignado=tecnico.username,
            estado=estado,
        )

    def test_ensuring_toolbag_sanitizes_and_limits_long_username_code(self):
        tecnico = get_user_model().objects.create_user(
            username=f'tecnico-{"a" * 100}-/campo',
            password='test-password',
        )

        maletin = asegurar_maletin_tecnico(tecnico)

        self.assertLessEqual(len(maletin.codigo), 50)
        self.assertRegex(maletin.codigo, r'^MAL-[a-z0-9-]+$')

    def crear_material(self, codigo='MAT-PRO-001'):
        return Material.objects.create(
            codigo=codigo,
            categoria='repuestos',
            nombre='Rodamiento Pro',
            costo_base=Decimal('10.00'),
            precio_venta_sugerido=Decimal('14.29'),
        )

    def test_product_stock_is_calculated_per_bodega_and_globally(self):
        producto = self.crear_producto()
        maletin = asegurar_maletin_tecnico(self.usuario)
        self.crear_movimiento(
            producto,
            self.bodega_principal,
            MovimientoInventario.ENTRADA,
            '10.000',
        )
        self.crear_movimiento(
            producto,
            maletin,
            MovimientoInventario.ENTRADA,
            '3.000',
        )

        self.assertEqual(
            producto.stock_en_bodega(self.bodega_principal),
            Decimal('10.000'),
        )
        self.assertEqual(producto.stock_en_bodega(maletin), Decimal('3.000'))
        self.assertEqual(producto.stock, Decimal('13.000'))

    def test_transfer_moves_stock_without_changing_global_average_cost(self):
        producto = self.crear_producto()
        maletin = asegurar_maletin_tecnico(self.usuario)
        self.crear_movimiento(
            producto,
            self.bodega_principal,
            MovimientoInventario.ENTRADA,
            '10.000',
            '10.00',
        )
        costo_promedio_inicial = producto.costo_promedio_actual

        transferencia = procesar_transferencia_bodega(
            bodega_origen=self.bodega_principal,
            bodega_destino=maletin,
            detalles=[{'producto': producto, 'cantidad': '4.000'}],
            usuario=self.usuario,
        )

        producto.refresh_from_db()
        self.assertEqual(transferencia.consecutivo, 'TRF-0001')
        self.assertEqual(producto.stock_en_bodega(self.bodega_principal), Decimal('6.000'))
        self.assertEqual(producto.stock_en_bodega(maletin), Decimal('4.000'))
        self.assertEqual(producto.stock, Decimal('10.000'))
        self.assertEqual(producto.costo_promedio_actual, costo_promedio_inicial)
        self.assertEqual(
            MovimientoInventario.objects.filter(
                transferencia=transferencia,
                origen_operacion=MovimientoInventario.TRANSFERENCIA,
            ).count(),
            2,
        )
        self.assertEqual(
            DetalleTransferenciaBodega.objects.filter(
                transferencia=transferencia,
            ).count(),
            1,
        )

    def test_multi_item_receipt_creates_entries_and_syncs_material_costs(self):
        primer_producto = self.crear_producto('PRO-001', 'Repuesto Uno')
        segundo_producto = self.crear_producto('PRO-002', 'Repuesto Dos')

        recepcion = procesar_recepcion_compra(
            bodega_destino=self.bodega_principal,
            usuario=self.usuario,
            numero_factura='FAC-001',
            detalles=[
                {
                    'producto': primer_producto,
                    'cantidad': '2.000',
                    'costo_unitario': '70.00',
                },
                {
                    'producto': segundo_producto,
                    'cantidad': '3.000',
                    'costo_unitario': '35.00',
                },
            ],
        )

        primer_producto.refresh_from_db()
        segundo_producto.refresh_from_db()
        self.assertEqual(recepcion.consecutivo, 'REC-0001')
        self.assertEqual(recepcion.detalles.count(), 2)
        self.assertEqual(DetalleRecepcionCompra.objects.filter(recepcion=recepcion).count(), 2)
        self.assertEqual(primer_producto.stock, Decimal('2.000'))
        self.assertEqual(segundo_producto.stock, Decimal('3.000'))
        self.assertEqual(
            primer_producto.material_asociado.costo_base,
            Decimal('70.00'),
        )
        self.assertEqual(
            primer_producto.material_asociado.precio_venta_sugerido,
            Decimal('100.00'),
        )
        self.assertEqual(
            MovimientoInventario.objects.filter(
                recepcion=recepcion,
                tipo=MovimientoInventario.ENTRADA,
                origen_operacion=MovimientoInventario.COMPRA,
            ).count(),
            2,
        )

    def test_physical_count_applies_only_the_difference_and_cannot_repeat(self):
        producto = self.crear_producto()
        self.crear_movimiento(
            producto,
            self.bodega_principal,
            MovimientoInventario.ENTRADA,
            '5.000',
            '12.00',
        )
        conteo = ConteoFisico.objects.create(
            bodega=self.bodega_principal,
            motivo='Conteo de prueba',
            creado_por=self.usuario,
        )
        detalle = DetalleConteoFisico.objects.create(
            conteo=conteo,
            producto=producto,
            stock_sistema=Decimal('0'),
            stock_fisico=Decimal('8.000'),
            contado=True,
            diferencia=Decimal('0'),
            costo_unitario=Decimal('0'),
        )

        aplicar_conteo_fisico(conteo, self.usuario)

        conteo.refresh_from_db()
        detalle.refresh_from_db()
        producto.refresh_from_db()
        ajuste = MovimientoInventario.objects.get(conteo_fisico=conteo)
        self.assertEqual(conteo.estado, ConteoFisico.APLICADO)
        self.assertEqual(conteo.aplicado_por, self.usuario)
        self.assertEqual(detalle.stock_sistema, Decimal('5.000'))
        self.assertEqual(detalle.diferencia, Decimal('3.000'))
        self.assertEqual(ajuste.tipo, MovimientoInventario.AJUSTE)
        self.assertEqual(ajuste.origen_operacion, MovimientoInventario.CONTEO_FISICO)
        self.assertEqual(producto.stock_en_bodega(self.bodega_principal), Decimal('8.000'))
        with self.assertRaises(ValidationError):
            aplicar_conteo_fisico(conteo, self.usuario)

    def test_tool_assignment_tracks_last_technician_and_overdue_loan(self):
        producto = self.crear_producto('HER-PRO-001', 'Herramienta Pro')
        producto.tipo_producto = Producto.HERRAMIENTA
        producto.save(update_fields=['tipo_producto'])
        herramienta = HerramientaUnidad.objects.create(
            producto=producto,
            identificador_unico='SERIE-PRO-001',
        )
        vencimiento = timezone.localdate() - timedelta(days=1)

        herramienta, historial = asignar_herramienta_servicio(
            herramienta,
            self.usuario,
            self.usuario,
            modalidad_entrega=HerramientaUnidad.PRESTAMO_TEMPORAL,
            fecha_compromiso_devolucion=vencimiento,
            condicion_entrega=HerramientaUnidad.BUENA,
        )

        self.assertTrue(herramienta.prestamo_vencido)
        self.assertEqual(herramienta.ultimo_tecnico, self.usuario)
        self.assertEqual(historial.tecnico, self.usuario)
        self.assertEqual(historial.modalidad_entrega, HerramientaUnidad.PRESTAMO_TEMPORAL)

        herramienta, historial = devolver_herramienta_servicio(
            herramienta,
            self.usuario,
            condicion_devolucion=HerramientaUnidad.DESGASTE,
            observaciones='Desgaste normal',
        )
        self.assertFalse(herramienta.prestamo_vencido)
        self.assertEqual(herramienta.estado, HerramientaUnidad.DISPONIBLE)
        self.assertEqual(herramienta.ultimo_tecnico, self.usuario)
        self.assertIsNotNone(herramienta.fecha_ultimo_uso)
        self.assertEqual(historial.condicion_devolucion, HerramientaUnidad.DESGASTE)
        self.assertIsNotNone(historial.fecha_devolucion)

        herramienta = cambiar_estado_mantenimiento_herramienta(
            herramienta,
            HerramientaUnidad.EN_REPARACION,
            self.usuario,
            observaciones='Enviar a mantenimiento',
        )
        self.assertEqual(herramienta.estado, HerramientaUnidad.EN_REPARACION)
        self.assertEqual(
            herramienta.condicion_fisica,
            HerramientaUnidad.REQUIERE_MANTENIMIENTO,
        )
        historial.refresh_from_db()
        self.assertIn('Enviar a mantenimiento', historial.observaciones)

    def test_field_purchase_records_receipt_entry_exit_and_ot_material(self):
        producto = self.crear_producto()
        ot = self.crear_ot()

        material_ot, recepcion = registrar_compra_rapida_campo_ot(
            orden_trabajo=ot,
            producto=producto,
            cantidad='2.00',
            costo_unitario='70.00',
            usuario=self.usuario,
            numero_factura='CAMPO-001',
        )

        producto.refresh_from_db()
        recepcion.refresh_from_db()
        self.assertTrue(recepcion.es_compra_campo)
        self.assertEqual(recepcion.orden_trabajo, ot)
        self.assertEqual(material_ot.producto_almacen, producto)
        self.assertEqual(material_ot.cantidad, Decimal('2.00'))
        self.assertEqual(material_ot.costo_real, Decimal('70.00'))
        self.assertEqual(material_ot.bodega_origen.responsable, self.usuario)
        self.assertEqual(producto.stock, Decimal('0.000'))
        self.assertEqual(
            MovimientoInventario.objects.filter(
                recepcion=recepcion,
                origen_operacion=MovimientoInventario.COMPRA_CAMPO,
            ).count(),
            1,
        )
        salida = MovimientoInventario.objects.get(
            orden_trabajo=ot,
            origen_operacion=MovimientoInventario.CONSUMO_OT,
        )
        self.assertEqual(salida.bodega, material_ot.bodega_origen)
        self.assertEqual(salida.cantidad, Decimal('2.00'))

    def test_ot_consumption_uses_technician_bag_when_stock_is_sufficient(self):
        from gestion_mantenimiento.Gestion_ot.views import (
            _guardar_material_ot_sin_reintento,
        )

        producto = self.crear_producto()
        material = self.crear_material()
        producto.material_asociado = material
        producto.save(update_fields=['material_asociado'])
        maletin = asegurar_maletin_tecnico(self.usuario)
        self.crear_movimiento(
            producto,
            maletin,
            MovimientoInventario.ENTRADA,
            '5.000',
        )
        ot = self.crear_ot()
        material_ot = MaterialOT(
            orden_trabajo=ot,
            material=material,
            producto_almacen=producto,
            cantidad=Decimal('2.00'),
            costo_real=Decimal('999.99'),
        )

        guardado, creado = _guardar_material_ot_sin_reintento(
            ot,
            material_ot,
            self.usuario,
        )

        self.assertTrue(creado)
        self.assertEqual(guardado.bodega_origen, maletin)
        self.assertEqual(producto.stock_en_bodega(maletin), Decimal('3.000'))
        salida = MovimientoInventario.objects.get(
            producto=producto,
            tipo=MovimientoInventario.SALIDA,
        )
        self.assertEqual(salida.bodega, maletin)
        self.assertEqual(salida.origen_operacion, MovimientoInventario.CONSUMO_OT)

    def test_ot_consumption_falls_back_to_main_warehouse_when_bag_is_short(self):
        from gestion_mantenimiento.Gestion_ot.views import (
            _guardar_material_ot_sin_reintento,
        )

        producto = self.crear_producto()
        material = self.crear_material()
        producto.material_asociado = material
        producto.save(update_fields=['material_asociado'])
        maletin = asegurar_maletin_tecnico(self.usuario)
        self.crear_movimiento(
            producto,
            maletin,
            MovimientoInventario.ENTRADA,
            '1.000',
        )
        self.crear_movimiento(
            producto,
            self.bodega_principal,
            MovimientoInventario.ENTRADA,
            '5.000',
        )
        ot = self.crear_ot()
        material_ot = MaterialOT(
            orden_trabajo=ot,
            material=material,
            producto_almacen=producto,
            cantidad=Decimal('2.00'),
            costo_real=Decimal('999.99'),
        )

        guardado, creado = _guardar_material_ot_sin_reintento(
            ot,
            material_ot,
            self.usuario,
        )

        self.assertTrue(creado)
        self.assertEqual(guardado.bodega_origen, self.bodega_principal)
        self.assertEqual(producto.stock_en_bodega(maletin), Decimal('1.000'))
        self.assertEqual(producto.stock_en_bodega(self.bodega_principal), Decimal('3.000'))

    def _llamar_vista_admin(self, nombre, ot, material_ot, data=None):
        from gestion_mantenimiento.Gestion_ot import views

        request = RequestFactory().post('/', data=data or {})
        request.user = self.usuario
        with (
            patch.object(views, '_es_admin_rentabilidad', return_value=True),
            patch.object(
                views,
                '_ordenes_filtradas_por_co',
                return_value=OrdenTrabajo.objects.all(),
            ),
            patch.object(views.messages, 'success'),
            patch.object(views.messages, 'error'),
        ):
            return getattr(views, nombre)(
                request,
                ot.pk,
                material_ot.pk,
            )

    def _crear_material_ot_consumido(self, cantidad='4.00'):
        from gestion_mantenimiento.Gestion_ot.views import (
            _guardar_material_ot_sin_reintento,
        )

        producto = self.crear_producto()
        material = self.crear_material()
        producto.material_asociado = material
        producto.save(update_fields=['material_asociado'])
        self.crear_movimiento(
            producto,
            self.bodega_principal,
            MovimientoInventario.ENTRADA,
            '10.000',
        )
        ot = self.crear_ot()
        material_ot = MaterialOT(
            orden_trabajo=ot,
            material=material,
            producto_almacen=producto,
            cantidad=Decimal(cantidad),
            costo_real=Decimal('0'),
        )
        material_ot, _ = _guardar_material_ot_sin_reintento(
            ot,
            material_ot,
            self.usuario,
        )
        return ot, producto, material_ot

    def test_reducing_ot_material_reintegrates_difference_to_origin_bodega(self):
        ot, producto, material_ot = self._crear_material_ot_consumido()

        response = self._llamar_vista_admin(
            'actualizar_material_ot_admin',
            ot,
            material_ot,
            {
                'cantidad': '2.00',
                'costo_real': '10.00',
                'precio_venta_aplicado': '14.29',
            },
        )

        material_ot.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(material_ot.cantidad, Decimal('2.00'))
        self.assertEqual(producto.stock_en_bodega(self.bodega_principal), Decimal('8.000'))
        reintegro = MovimientoInventario.objects.get(
            orden_trabajo=ot,
            origen_operacion=MovimientoInventario.REINTEGRO_OT,
        )
        self.assertEqual(reintegro.bodega, material_ot.bodega_origen)
        self.assertEqual(reintegro.cantidad, Decimal('2.00'))

    def test_deleting_ot_material_reintegrates_stock_to_origin_bodega(self):
        ot, producto, material_ot = self._crear_material_ot_consumido(cantidad='2.00')

        response = self._llamar_vista_admin(
            'eliminar_material_ot_admin',
            ot,
            material_ot,
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(MaterialOT.objects.filter(pk=material_ot.pk).exists())
        self.assertEqual(producto.stock_en_bodega(self.bodega_principal), Decimal('10.000'))
        reintegro = MovimientoInventario.objects.get(
            orden_trabajo=ot,
            origen_operacion=MovimientoInventario.REINTEGRO_OT,
        )
        self.assertEqual(reintegro.bodega, self.bodega_principal)
        self.assertEqual(reintegro.cantidad, Decimal('2.00'))


class AlmacenProViewsTests(TestCase):
    def setUp(self):
        self.usuario = get_user_model().objects.create_user(
            username='almacen-pro-admin',
            password='test-password',
        )
        self.usuario.groups.add(Group.objects.get_or_create(name='Admin')[0])
        self.client.force_login(self.usuario)
        self.categoria = CategoriaProducto.objects.create(
            nombre='Repuestos de prueba',
        )
        self.bodega_principal = Bodega.obtener_principal()

    def crear_producto(self, codigo, nombre):
        return Producto.objects.create(
            codigo=codigo,
            nombre=nombre,
            categoria=self.categoria,
            unidad_medida='Unidad',
        )

    def crear_entrada(self, producto, cantidad, costo='10.00', bodega=None):
        return MovimientoInventario.objects.create(
            producto=producto,
            bodega=bodega or self.bodega_principal,
            tipo=MovimientoInventario.ENTRADA,
            cantidad=Decimal(cantidad),
            costo_unitario=Decimal(costo),
            usuario=self.usuario,
        )

    def test_client_without_staff_access_is_denied_from_warehouse(self):
        cliente = get_user_model().objects.create_user(
            username='almacen-pro-cliente',
            password='test-password',
        )
        cliente.groups.add(Group.objects.get_or_create(name='Cliente')[0])
        self.client.force_login(cliente)

        self.assertEqual(
            self.client.get(reverse('almacen:panel_almacen')).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(reverse('almacen:lista_productos')).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(reverse('almacen:crear_producto')).status_code,
            403,
        )

    def test_technician_can_consult_inventory_transfers_and_kardex(self):
        tecnico = get_user_model().objects.create_user(
            username='almacen-pro-tecnico',
            password='test-password',
        )
        tecnico.groups.add(Group.objects.get_or_create(name='Tecnico')[0])
        self.client.force_login(tecnico)

        for route in (
            'almacen:lista_productos',
            'almacen:lista_transferencias',
            'almacen:lista_movimientos',
        ):
            with self.subTest(route=route):
                self.assertEqual(self.client.get(reverse(route)).status_code, 200)

    def test_admin_can_render_control_panel(self):
        producto = self.crear_producto('REP-PANEL-001', 'Filtro de panel')
        self.crear_entrada(producto, '4.000', '2500.00')

        response = self.client.get(reverse('almacen:panel_almacen'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Centro de Control')
        self.assertContains(response, 'REP-PANEL-001')
        self.assertEqual(response.context['referencias_activas'], 1)
        self.assertEqual(response.context['valor_total'], Decimal('10000.00'))

    def test_admin_can_render_phase_two_pages(self):
        producto = self.crear_producto('REP-UI-001', 'Producto UI')
        herramienta = HerramientaUnidad.objects.create(
            producto=producto,
            identificador_unico='HERR-UI-001',
        )
        proveedor = Proveedor.objects.create(nombre='Proveedor UI')
        bodega = Bodega.objects.create(
            nombre='Bodega satélite UI',
            tipo=Bodega.SATELITE,
            ubicacion_fisica='Estante UI',
        )
        rutas = (
            'almacen:panel_almacen',
            'almacen:lista_productos',
            'almacen:crear_producto',
            'almacen:lista_bodegas',
            'almacen:editar_bodega',
            'almacen:lista_proveedores',
            'almacen:editar_proveedor',
            'almacen:lista_recepciones',
            'almacen:crear_recepcion',
            'almacen:lista_transferencias',
            'almacen:crear_transferencia',
            'almacen:lista_conteos',
            'almacen:crear_conteo',
            'almacen:lista_movimientos',
            'almacen:detalle_herramienta',
            'almacen:editar_herramienta',
            'almacen:exportar_herramientas_excel',
        )
        argumentos = {
            'almacen:editar_bodega': [bodega.pk],
            'almacen:editar_proveedor': [proveedor.pk],
            'almacen:detalle_herramienta': [herramienta.pk],
            'almacen:editar_herramienta': [herramienta.pk],
        }

        for ruta in rutas:
            with self.subTest(ruta=ruta):
                response = self.client.get(
                    reverse(ruta, args=argumentos.get(ruta, [])),
                )
                self.assertEqual(response.status_code, 200)

        self.assertEqual(producto.tipo_producto, Producto.REPUESTO)

    def test_tool_lifecycle_detail_and_excel_export(self):
        producto = self.crear_producto('HER-LIFECYCLE-001', 'Taladro de prueba')
        producto.tipo_producto = Producto.HERRAMIENTA
        producto.save(update_fields=['tipo_producto'])
        herramienta = HerramientaUnidad.objects.create(
            producto=producto,
            identificador_unico='SERIE-LIFECYCLE-001',
            marca='Marca prueba',
            modelo='Modelo X',
        )
        tecnico = get_user_model().objects.create_user(
            username='tecnico-herramienta-fase3',
            first_name='Técnico',
            last_name='Fase Tres',
        )
        tecnico.groups.add(Group.objects.get_or_create(name='Tecnico')[0])
        estado_en_proceso = Estado.objects.get_or_create(nombre='en proceso')[0]
        ubicacion = Ubicacion.objects.create(
            nombre='Ubicación herramienta fase tres',
            codigo='UBI-HERR-F3',
        )
        equipo = Equipo.objects.create(
            nombre='Equipo herramienta fase tres',
            codigo='EQ-HERR-F3',
            ubicacion=ubicacion,
        )
        solicitud = Solicitud.objects.create(
            creado_por=tecnico.username,
            descripcion_problema='OT para herramienta fase tres',
            equipo=equipo,
            ubicacion=ubicacion,
            estado=estado_en_proceso,
        )
        ot = OrdenTrabajo.objects.create(
            solicitud=solicitud,
            tecnico_asignado=tecnico.username,
            estado=estado_en_proceso,
        )
        fecha_compromiso = (timezone.localdate() - timedelta(days=1)).isoformat()

        assign_response = self.client.post(
            reverse('almacen:asignar_herramienta', args=[herramienta.pk]),
            {
                'tecnico': tecnico.pk,
                'modalidad_entrega': HerramientaUnidad.PRESTAMO_TEMPORAL,
                'orden_trabajo': ot.pk,
                'fecha_compromiso_devolucion': fecha_compromiso,
                'condicion_entrega': HerramientaUnidad.BUENA,
                'observaciones': 'Entrega para OT fase tres',
            },
        )
        self.assertEqual(assign_response.status_code, 302)
        herramienta.refresh_from_db()
        historial = HistorialHerramienta.objects.get(herramienta=herramienta)
        self.assertEqual(herramienta.orden_trabajo_activa, ot)
        self.assertTrue(herramienta.prestamo_vencido)
        self.assertEqual(historial.entregado_por, self.usuario)
        self.assertEqual(historial.modalidad_entrega, HerramientaUnidad.PRESTAMO_TEMPORAL)

        overdue_response = self.client.get(
            reverse('almacen:lista_herramientas'),
            {'vencidas': '1'},
        )
        self.assertEqual(overdue_response.status_code, 200)
        self.assertContains(overdue_response, 'SERIE-LIFECYCLE-001')

        return_response = self.client.post(
            reverse('almacen:devolver_herramienta', args=[herramienta.pk]),
            {
                'condicion_devolucion': HerramientaUnidad.REQUIERE_MANTENIMIENTO,
                'bodega_destino': self.bodega_principal.pk,
                'enviar_a_reparacion': 'on',
                'observaciones': 'Requiere revisión',
            },
        )
        self.assertEqual(return_response.status_code, 302)
        herramienta.refresh_from_db()
        historial.refresh_from_db()
        self.assertEqual(herramienta.estado, HerramientaUnidad.EN_REPARACION)
        self.assertEqual(herramienta.ultimo_tecnico, tecnico)
        self.assertIsNotNone(herramienta.fecha_ultimo_uso)
        self.assertEqual(historial.recibido_por, self.usuario)
        self.assertIsNotNone(historial.fecha_devolucion)

        state_response = self.client.post(
            reverse('almacen:cambiar_estado_herramienta', args=[herramienta.pk]),
            {
                'estado': HerramientaUnidad.DISPONIBLE,
                'condicion_fisica': HerramientaUnidad.BUENA,
            },
        )
        self.assertEqual(state_response.status_code, 302)
        herramienta.refresh_from_db()
        self.assertEqual(herramienta.estado, HerramientaUnidad.DISPONIBLE)
        self.assertEqual(herramienta.condicion_fisica, HerramientaUnidad.BUENA)

        detail_response = self.client.get(
            reverse('almacen:detalle_herramienta', args=[herramienta.pk]),
        )
        self.assertEqual(detail_response.status_code, 200)
        self.assertContains(detail_response, 'Técnico Fase Tres')
        self.assertContains(detail_response, 'Historial cronológico')

        excel_response = self.client.get(
            reverse('almacen:exportar_herramientas_excel'),
            {'q': 'SERIE-LIFECYCLE-001'},
        )
        self.assertEqual(excel_response.status_code, 200)
        self.assertEqual(
            excel_response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        from openpyxl import load_workbook

        sheet = load_workbook(BytesIO(excel_response.content), read_only=True).active
        headers = [cell.value for cell in sheet[1]]
        self.assertIn('Último responsable', headers)
        self.assertIn('Fecha último uso', headers)
        self.assertEqual(sheet.max_row, 2)

    def test_admin_can_register_multi_item_receipt(self):
        producto_a = self.crear_producto('REP-REC-001', 'Filtro A')
        producto_b = self.crear_producto('REP-REC-002', 'Filtro B')

        response = self.client.post(
            reverse('almacen:crear_recepcion'),
            {
                'bodega_destino': self.bodega_principal.pk,
                'proveedor': '',
                'numero_factura': 'FAC-REC-001',
                'fecha_compra': '2026-12-01',
                'observaciones': 'Ingreso de prueba',
                'producto': [producto_a.pk, producto_b.pk],
                'cantidad': ['2.000', '3.000'],
                'costo_unitario': ['5.00', '7.00'],
            },
        )

        self.assertEqual(response.status_code, 302)
        recepcion = RecepcionCompra.objects.get(numero_factura='FAC-REC-001')
        self.assertEqual(recepcion.detalles.count(), 2)
        self.assertEqual(producto_a.stock_en_bodega(self.bodega_principal), Decimal('2'))
        self.assertEqual(producto_b.stock_en_bodega(self.bodega_principal), Decimal('3'))

    def test_admin_can_transfer_stock_to_technician_bag(self):
        producto = self.crear_producto('REP-TRF-001', 'Filtro traslado')
        self.crear_entrada(producto, '10.000')
        tecnico = get_user_model().objects.create_user(
            username='almacen-pro-recibe',
            password='test-password',
        )
        maletin = asegurar_maletin_tecnico(tecnico)

        response = self.client.post(
            reverse('almacen:crear_transferencia'),
            {
                'bodega_origen': self.bodega_principal.pk,
                'bodega_destino': maletin.pk,
                'responsable_recibe': tecnico.pk,
                'observaciones': 'Reposición semanal',
                'producto': [producto.pk],
                'cantidad': ['3.000'],
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(producto.stock_en_bodega(self.bodega_principal), Decimal('7'))
        self.assertEqual(producto.stock_en_bodega(maletin), Decimal('3'))
        self.assertEqual(TransferenciaBodega.objects.count(), 1)

    def test_admin_can_create_save_and_apply_blind_count(self):
        producto = self.crear_producto('REP-CNT-001', 'Filtro conteo')
        self.crear_entrada(producto, '10.000')

        response = self.client.post(
            reverse('almacen:crear_conteo'),
            {
                'bodega': self.bodega_principal.pk,
                'motivo': 'Conteo de prueba',
                'observaciones': '',
            },
        )
        self.assertEqual(response.status_code, 302)
        conteo = ConteoFisico.objects.get()
        detalle = conteo.detalles.get(producto=producto)
        self.assertFalse(detalle.contado)
        self.assertEqual(detalle.stock_sistema, Decimal('10'))

        save_response = self.client.post(
            reverse('almacen:detalle_conteo', args=[conteo.pk]),
            {
                'accion': 'guardar',
                f'stock_fisico_{detalle.pk}': '8.000',
            },
        )
        self.assertEqual(save_response.status_code, 302)
        detalle.refresh_from_db()
        self.assertTrue(detalle.contado)

        apply_response = self.client.post(
            reverse('almacen:detalle_conteo', args=[conteo.pk]),
            {
                'accion': 'aplicar',
                f'stock_fisico_{detalle.pk}': '8.000',
            },
        )
        self.assertEqual(apply_response.status_code, 302)
        conteo.refresh_from_db()
        self.assertEqual(conteo.estado, ConteoFisico.APLICADO)
        self.assertEqual(producto.stock_en_bodega(self.bodega_principal), Decimal('8'))
        self.assertEqual(
            MovimientoInventario.objects.get(conteo_fisico=conteo).cantidad,
            Decimal('-2.000'),
        )
