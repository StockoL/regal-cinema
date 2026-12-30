from django.contrib.auth.management import create_permissions
from django.contrib.contenttypes.management import create_contenttypes
from django.db import migrations


def give_manager_promo_codes(apps, schema_editor):
    """An existing Manager group only got the permissions there were
    when it was made (staff/groups.py), so it's given the promo code
    ones here, made first, since Django only makes permissions after
    migrations. Front of house gets none of them (4.9)."""
    app_config = apps.get_app_config('membership')
    app_config.models_module = True
    create_contenttypes(app_config, apps=apps, verbosity=0)
    create_permissions(app_config, apps=apps, verbosity=0)
    manager = apps.get_model('auth', 'Group').objects.filter(
        name='Manager'
    ).first()
    if manager is not None:
        manager.permissions.add(
            *apps.get_model('auth', 'Permission').objects.filter(
                content_type__app_label='membership',
                codename__in=['add_promocode', 'change_promocode',
                              'view_promocode'],
            )
        )


class Migration(migrations.Migration):

    dependencies = [
        ('membership', '0010_promocode'),
    ]

    operations = [
        migrations.RunPython(give_manager_promo_codes,
                             migrations.RunPython.noop),
    ]
