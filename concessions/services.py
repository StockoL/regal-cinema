from datetime import timedelta

from django.utils import timezone

from .models import Product


def menu():
    """What can be ordered online now: products still sold and not
    sold out today, drinks first, then by name (4.3)."""
    return Product.objects.filter(is_active=True, is_available=True)


def food_orders_closed(screening, venue):
    """Orders close the venue's cutoff before the listed start, 90
    minutes by default, so the bar has time to plan (4.3, 4.23)."""
    cutoff = screening.date_time - timedelta(
        minutes=venue.food_order_cutoff_minutes
    )
    return timezone.now() >= cutoff
