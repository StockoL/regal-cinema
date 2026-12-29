from django.db import migrations


def give_existing_users_profiles(apps, schema_editor):
    """Accounts made before profiles existed get one now, with no
    membership. New accounts get theirs from a signal (4.16)."""
    User = apps.get_model('accounts', 'User')
    Profile = apps.get_model('accounts', 'Profile')
    Profile.objects.bulk_create(
        Profile(user=user)
        for user in User.objects.filter(profile__isnull=True)
    )


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0006_profile'),
    ]

    operations = [
        migrations.RunPython(give_existing_users_profiles,
                             migrations.RunPython.noop),
    ]
