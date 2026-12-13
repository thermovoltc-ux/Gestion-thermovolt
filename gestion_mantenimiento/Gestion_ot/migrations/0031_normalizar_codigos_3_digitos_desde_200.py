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
VALID_CODE = re.compile(r'^[A-Z]{2,4}([0-9]{3})$')


def _initials(name):
    normalized = unicodedata.normalize('NFKD', name)
    ascii_name = normalized.encode('ascii', 'ignore').decode('ascii')
    words = re.findall(r'[A-Z]+', ascii_name.upper())
    useful_words = [word for word in words if word not in CONNECTORS]
    if len(useful_words) >= 2:
        return ''.join(word[0] for word in useful_words[:2])
    if useful_words:
        return useful_words[0][:3]
    return 'GEN'


def forwards(apps, schema_editor):
    Material = apps.get_model('Gestion_ot', 'Material')
    Producto = apps.get_model('almacen', 'Producto')
    MaterialOT = apps.get_model('Gestion_ot', 'MaterialOT')
    db_alias = schema_editor.connection.alias

    invalid_materials = (
        Material.objects.using(db_alias)
        .exclude(codigo__regex=VALID_CODE.pattern)
        .order_by('pk')
    )
    next_by_category = {}

    for material in invalid_materials.iterator():
        category = material.categoria
        prefix = CATEGORY_PREFIXES.get(category)
        if prefix is None:
            raise RuntimeError(
                f'Categoría de material no soportada al normalizar {material.codigo}: {category}'
            )

        if category not in next_by_category:
            valid_sequences = []
            existing_codes = Material.objects.using(db_alias).filter(
                categoria=category,
            ).values_list('codigo', flat=True)
            for existing_code in existing_codes:
                match = VALID_CODE.fullmatch(existing_code)
                if match:
                    sequence = int(match.group(1))
                    if 200 <= sequence <= 999:
                        valid_sequences.append(sequence)
            next_by_category[category] = max(valid_sequences, default=199) + 1

        base = f'{prefix}{_initials(material.nombre)}'
        sequence = next_by_category[category]
        while sequence <= 999:
            new_code = f'{base}{sequence:03d}'
            if not Material.objects.using(db_alias).filter(codigo=new_code).exists():
                break
            sequence += 1

        if sequence > 999:
            for sequence in range(200, 1000):
                new_code = f'{base}{sequence:03d}'
                if not Material.objects.using(db_alias).filter(codigo=new_code).exists():
                    break
            else:
                raise RuntimeError(
                    f'No hay consecutivos disponibles para normalizar {material.codigo}.'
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
        ('Gestion_ot', '0030_reparar_codigos_material_corruptos'),
        ('almacen', '0009_detalleconteofisico_contado'),
    ]

    operations = [
        migrations.RunPython(forwards),
    ]
