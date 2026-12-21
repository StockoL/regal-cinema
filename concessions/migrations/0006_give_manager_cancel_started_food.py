from django.contrib.auth.management import create_permissions
from django.contrib.contenttypes.management import create_contenttypes
from django.db import migrations


def give_manager_cancel_started_food(apps, schema_editor):
    """A venue's Manager group may already exist, and groups are only
    filled in when first made (staff/groups.py), so this adds the new
    permission to it, making the permission first, since Django only
    makes permissions after migrations. Front of House don't get it."""
    app_config = apps.get_app_config('concessions')
    app_config.models_module = True
    create_contenttypes(app_config, apps=apps, verbosity=0)
    create_permissions(app_config, apps=apps, verbosity=0)
    manager = apps.get_model('auth', 'Group').objects.filter(
        name='Manager'
    ).first()
    if manager is not None:
        manager.permissions.add(
            apps.get_model('auth', 'Permission').objects.get(
                content_type__app_label='concessions',
                codename='cancel_started_food',
            )
        )


class Migration(migrations.Migration):

    dependencies = [
        ('concessions', '0005_cancel_started_food_permission'),
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [
        migrations.RunPython(give_manager_cancel_started_food,
                             migrations.RunPython.noop),
    ]
