from django.contrib.auth.management import create_permissions
from django.contrib.contenttypes.management import create_contenttypes
from django.db import migrations


def give_groups_concessions_permissions(apps, schema_editor):
    """A venue's groups may already exist, made before food and drink
    did, and groups are only filled in when first made
    (staff/groups.py). So this app adds its own permissions to them,
    making them first, since Django only makes permissions after
    migrations: serve_orders for Front of House, and all of them for
    the Manager."""
    app_config = apps.get_app_config('concessions')
    app_config.models_module = True
    create_contenttypes(app_config, apps=apps, verbosity=0)
    create_permissions(app_config, apps=apps, verbosity=0)
    Group = apps.get_model('auth', 'Group')
    permissions = apps.get_model('auth', 'Permission').objects.filter(
        content_type__app_label='concessions'
    )
    front = Group.objects.filter(name='FrontOfHouse').first()
    if front is not None:
        front.permissions.add(permissions.get(codename='serve_orders'))
    manager = Group.objects.filter(name='Manager').first()
    if manager is not None:
        manager.permissions.add(*permissions)


class Migration(migrations.Migration):

    dependencies = [
        ('concessions', '0003_serve_orders_permission'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [
        migrations.RunPython(give_groups_concessions_permissions,
                             migrations.RunPython.noop),
    ]
