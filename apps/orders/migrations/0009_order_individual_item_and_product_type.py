from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('catalog', '0007_catalogitem_sell_individually_and_individual_price'),
        ('orders', '0008_add_custom_gift_name_to_order'),
    ]

    operations = [
        migrations.AddField(
            model_name='order',
            name='individual_item',
            field=models.ForeignKey(
                blank=True,
                help_text='Standalone catalog item purchased via /products quick checkout',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='individual_orders',
                to='catalog.catalogitem',
            ),
        ),
        migrations.AlterField(
            model_name='order',
            name='product_type',
            field=models.CharField(
                choices=[
                    ('script', 'Only Script'),
                    ('letterPaper', 'Only Letter Paper'),
                    ('letter', 'Only Letter'),
                    ('letterBox', 'Letter + Box'),
                    ('letterBoxGift', 'Letter + Box + Gift'),
                    ('individual', 'Individual Product'),
                ],
                max_length=20,
            ),
        ),
    ]
