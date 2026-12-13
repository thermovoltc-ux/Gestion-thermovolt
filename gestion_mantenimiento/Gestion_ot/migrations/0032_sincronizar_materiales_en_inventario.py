from django.db import migrations


def forwards(apps, schema_editor):
    Material = apps.get_model('Gestion_ot', 'Material')
    CategoriaProducto = apps.get_model('almacen', 'CategoriaProducto')
    Producto = apps.get_model('almacen', 'Producto')
    database = schema_editor.connection.alias
    productos = Producto.objects.using(database)
    categoria = None

    for material in Material.objects.using(database).order_by('pk').iterator(
        chunk_size=500,
    ):
        if productos.filter(material_asociado_id=material.pk).exists():
            continue

        producto_existente = productos.filter(
            tipo_producto='REPUESTO',
            material_asociado__isnull=True,
            nombre__iexact=material.nombre,
        ).order_by('pk').first()
        if producto_existente:
            producto_existente.material_asociado_id = material.pk
            producto_existente.save(update_fields=['material_asociado'])
            continue

        codigo = (material.codigo or '').strip()
        if not codigo or productos.filter(codigo=codigo).exists():
            codigo = f'MAT-{material.pk}'
            sufijo = 1
            while productos.filter(codigo=codigo).exists():
                codigo = f'MAT-{material.pk}-{sufijo}'
                sufijo += 1

        if categoria is None:
            categoria, _ = CategoriaProducto.objects.using(database).get_or_create(
                nombre='Repuestos',
                defaults={
                    'descripcion': (
                        'Productos importados del catálogo de materiales.'
                    ),
                },
            )

        productos.create(
            codigo=codigo,
            nombre=material.nombre,
            categoria_id=categoria.pk,
            unidad_medida='Unidad',
            stock_minimo=0,
            material_asociado_id=material.pk,
            tipo_producto='REPUESTO',
            activo=True,
        )


class Migration(migrations.Migration):

    dependencies = [
        ('Gestion_ot', '0031_normalizar_codigos_3_digitos_desde_200'),
        ('almacen', '0009_detalleconteofisico_contado'),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
