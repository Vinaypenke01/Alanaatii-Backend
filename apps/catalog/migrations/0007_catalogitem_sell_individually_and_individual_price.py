from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('catalog', '0006_remove_catalogitem_price_per_unit_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='catalogitem',
            name='individual_price',
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text='Optional standalone price when sold individually; defaults to base price if blank',
                max_digits=10,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='catalogitem',
            name='sell_individually',
            field=models.BooleanField(
                default=False,
                help_text='If true, this item is displayed on the public /products store for individual purchase',
            ),
        ),
        migrations.AddIndex(
            model_name='catalogitem',
            index=models.Index(fields=['is_active', 'sell_individually'], name='catalog_ite_is_acti_sell_ind_idx'),
        ),
    ]
