from django.contrib.auth.management import create_permissions
from django.contrib.contenttypes.management import create_contenttypes
from django.db import migrations


def give_manager_refund_membership(apps, schema_editor):
    """An existing Manager group only got the permissions there were
    when it was made (staff/groups.py), so it's given the new one here,
    made first, since Django only makes permissions after migrations."""
    app_config = apps.get_app_config('membership')
    app_config.models_module = True
    create_contenttypes(app_config, apps=apps, verbosity=0)
    create_permissions(app_config, apps=apps, verbosity=0)
    manager = apps.get_model('auth', 'Group').objects.filter(
        name='Manager'
    ).first()
    if manager is not None:
        manager.permissions.add(
            apps.get_model('auth', 'Permission').objects.get(
                content_type__app_label='membership',
                codename='refund_membership',
            )
        )


class Migration(migrations.Migration):

    dependencies = [
        ('membership', '0007_membershippurchase_refund_permission'),
    ]

    operations = [
        migrations.RunPython(give_manager_refund_membership,
                             migrations.RunPython.noop),
    ]
