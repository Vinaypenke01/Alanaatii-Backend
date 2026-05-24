from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('admin_ops', '0007_sitesettings_script_submission_deadline_days_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='sitesettings',
            name='admin_notification_email',
            field=models.EmailField(default='admin@alanaatii.com', help_text='Email recipient for internal administrative notifications and alerts', max_length=150),
        ),
    ]
