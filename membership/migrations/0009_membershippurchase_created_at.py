import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    """Purchases made before this get the time it runs, so an unpaid
    one is cleared seven days after it, not at once."""

    dependencies = [
        ('membership', '0008_give_manager_refund_membership'),
    ]

    operations = [
        migrations.AddField(
            model_name='membershippurchase',
            name='created_at',
            field=models.DateTimeField(
                auto_now_add=True, default=django.utils.timezone.now),
            preserve_default=False,
        ),
    ]
