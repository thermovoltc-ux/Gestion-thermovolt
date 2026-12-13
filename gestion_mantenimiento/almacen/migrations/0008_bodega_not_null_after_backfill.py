from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('almacen', '0007_backfill_bodega_principal_y_ultimo_tecnico'),
    ]

    operations = [
        migrations.AlterField(
            model_name='herramientaunidad',
            name='bodega',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name='herramientas',
                to='almacen.bodega',
            ),
        ),
        migrations.AlterField(
            model_name='movimientoinventario',
            name='bodega',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name='movimientos',
                to='almacen.bodega',
            ),
        ),
    ]
