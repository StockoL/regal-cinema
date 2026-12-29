from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Profile, User


@receiver(post_save, sender=User)
def make_profile(sender, instance, created, raw=False, **kwargs):
    """Every new account gets its profile at once (4.16). Not while a
    fixture is loading, which brings its own rows."""
    if created and not raw:
        Profile.objects.create(user=instance)
