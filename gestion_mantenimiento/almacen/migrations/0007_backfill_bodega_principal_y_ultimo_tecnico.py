from django.db import migrations
from django.db.models.functions import Coalesce


def backfill_bodega_principal_y_ultimo_tecnico(apps, schema_editor):
    Bodega = apps.get_model('almacen', 'Bodega')
    HerramientaUnidad = apps.get_model('almacen', 'HerramientaUnidad')
    HistorialHerramienta = apps.get_model('almacen', 'HistorialHerramienta')
    MovimientoInventario = apps.get_model('almacen', 'MovimientoInventario')
    db_alias = schema_editor.connection.alias

    principal = Bodega.objects.using(db_alias).filter(es_principal=True).first()
    if principal is None:
        principal, _ = Bodega.objects.using(db_alias).get_or_create(
            codigo='BOD-PRINCIPAL',
            defaults={
                'nombre': 'Bodega Principal',
                'tipo': 'PRINCIPAL',
                'es_principal': True,
            },
        )
        if not principal.es_principal:
            principal.nombre = 'Bodega Principal'
            principal.tipo = 'PRINCIPAL'
            principal.es_principal = True
            principal.save(
                using=db_alias,
                update_fields=['nombre', 'tipo', 'es_principal'],
            )

    MovimientoInventario.objects.using(db_alias).filter(
        bodega__isnull=True,
    ).update(bodega_id=principal.pk)
    HerramientaUnidad.objects.using(db_alias).filter(
        bodega__isnull=True,
    ).update(bodega_id=principal.pk)

    herramientas = HerramientaUnidad.objects.using(db_alias).filter(
        ultimo_tecnico__isnull=True,
    ).values_list('pk', flat=True)
    for herramienta_id in herramientas.iterator(chunk_size=500):
        historial = HistorialHerramienta.objects.using(db_alias).filter(
            herramienta_id=herramienta_id,
        ).annotate(
            fecha_uso=Coalesce('fecha_devolucion', 'fecha_asignacion'),
        ).order_by('-fecha_uso', '-pk').first()
        if historial:
            HerramientaUnidad.objects.using(db_alias).filter(
                pk=herramienta_id,
            ).update(
                ultimo_tecnico_id=historial.tecnico_id,
                fecha_ultimo_uso=historial.fecha_devolucion or historial.fecha_asignacion,
            )


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0006_bodega_conteofisico_proveedor_and_more'),
    ]

    operations = [
        migrations.RunPython(
            backfill_bodega_principal_y_ultimo_tecnico,
            migrations.RunPython.noop,
        ),
    ]
