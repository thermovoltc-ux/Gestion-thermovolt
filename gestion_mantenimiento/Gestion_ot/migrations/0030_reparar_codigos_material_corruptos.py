import re
import unicodedata

from django.db import migrations


CATEGORY_PREFIXES = {
    'repuestos': 'R',
    'servicios': 'S',
    'maquinaria': 'M',
    'frio': 'F',
    'locativos': 'L',
}
CONNECTORS = {
    'DE', 'DEL', 'LA', 'LAS', 'EL', 'LOS', 'Y', 'EN',
    'PARA', 'CON', 'POR', 'A',
}
VALID_CODE = re.compile(r'([A-Z]{2,4})(\d{1,4})')
CORRUPT_CODE_PATTERN = r'^[A-Z]+\d{6,}$'


def _initials(name):
    normalized = unicodedata.normalize('NFKD', name)
    ascii_name = normalized.encode('ascii', 'ignore').decode('ascii')
    words = re.findall(r'[A-Z]+', ascii_name.upper())
    useful_words = [word for word in words if word not in CONNECTORS]
    if len(useful_words) >= 2:
        return ''.join(word[0] for word in useful_words[:2])
    if useful_words:
        return useful_words[0][:3]
    if words:
        return words[0][:3]
    return 'GEN'


def forwards(apps, schema_editor):
    Material = apps.get_model('Gestion_ot', 'Material')
    Producto = apps.get_model('almacen', 'Producto')
    MaterialOT = apps.get_model('Gestion_ot', 'MaterialOT')
    db_alias = schema_editor.connection.alias

    corrupted = list(
        Material.objects.using(db_alias)
        .filter(codigo__regex=CORRUPT_CODE_PATTERN)
        .order_by('pk')
    )
    next_by_category = {}

    for material in corrupted:
        category = material.categoria
        prefix = CATEGORY_PREFIXES.get(category)
        if prefix is None:
            raise RuntimeError(
                f'Categoría de material no soportada al reparar {material.codigo}: {category}'
            )

        if category not in next_by_category:
            max_sequence = 0
            existing_codes = Material.objects.using(db_alias).filter(
                categoria=category,
            ).values_list('codigo', flat=True)
            for existing_code in existing_codes:
                match = VALID_CODE.fullmatch(existing_code)
                if match and match.group(1).startswith(prefix):
                    max_sequence = max(max_sequence, int(match.group(2)))
            next_by_category[category] = max_sequence + 1

        sequence = next_by_category[category]
        base = f'{prefix}{_initials(material.nombre)}'
        while sequence <= 9999:
            new_code = f'{base}{sequence:03d}'
            if not Material.objects.using(db_alias).filter(codigo=new_code).exists():
                break
            sequence += 1
        if sequence > 9999:
            raise RuntimeError(
                f'No hay consecutivos disponibles para reparar {material.codigo}.'
            )

        old_code = material.codigo
        Material.objects.using(db_alias).filter(pk=material.pk).update(
            codigo=new_code,
        )
        MaterialOT.objects.using(db_alias).filter(
            material_id=material.pk,
            codigo_snapshot=old_code,
        ).update(codigo_snapshot=new_code)

        linked_product = Producto.objects.using(db_alias).filter(
            material_asociado_id=material.pk,
            codigo=old_code,
        ).first()
        if linked_product and not Producto.objects.using(db_alias).filter(
            codigo=new_code,
        ).exclude(pk=linked_product.pk).exists():
            Producto.objects.using(db_alias).filter(
                pk=linked_product.pk,
            ).update(codigo=new_code)

        next_by_category[category] = sequence + 1


class Migration(migrations.Migration):

    dependencies = [
        ('Gestion_ot', '0029_materialot_bodega_origen'),
        ('almacen', '0009_detalleconteofisico_contado'),
    ]

    operations = [
        migrations.RunPython(forwards),
    ]
