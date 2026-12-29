import django.utils.timezone
from django.db import migrations, models


def put_existing_screenings_on_sale(apps, schema_editor):
    """Every screening so far was made before priority booking, when a
    blank on-sale time meant nothing. Blank now means Friends only, so
    these are put on general sale from now, as they already were."""
    Screening = apps.get_model('screenings', 'Screening')
    Screening.objects.filter(public_onsale_at__isnull=True).update(
        public_onsale_at=django.utils.timezone.now())


class Migration(migrations.Migration):

    dependencies = [
        ('screenings', '0021_screening_table_service_enabled'),
    ]

    operations = [
        migrations.AlterField(
            model_name='screening',
            name='public_onsale_at',
            field=models.DateTimeField(
                blank=True, default=django.utils.timezone.now, null=True),
        ),
        migrations.RunPython(put_existing_screenings_on_sale,
                             migrations.RunPython.noop),
    ]
