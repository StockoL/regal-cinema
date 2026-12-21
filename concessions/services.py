from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import OrderItem, Product

# The most of one item a booking can take.
MAX_EACH = 10


class FoodOrderError(Exception):
    """A food order that can't be taken, with the reason to show."""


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


def set_food_order(booking, quantities):
    """Replace the booking's food with these quantities, keyed by
    product id. Each line copies the price and VAT rate of the moment,
    so a later change never alters it (4.3). A zero leaves it out."""
    wanted = {pk: quantity for pk, quantity in quantities.items()
              if quantity}
    if any(not 0 < quantity <= MAX_EACH for quantity in wanted.values()):
        raise FoodOrderError(f'You can order up to {MAX_EACH} of each item.')
    products = menu().in_bulk(wanted)
    for pk in wanted:
        if pk not in products:
            gone = Product.objects.filter(pk=pk).first()
            raise FoodOrderError(
                f"Sorry, {gone or 'that item'} isn't available now."
            )
    with transaction.atomic():
        booking.order_items.all().delete()
        OrderItem.objects.bulk_create(
            OrderItem(booking=booking, product=products[pk],
                      quantity=quantity,
                      unit_price_pence=products[pk].price_pence,
                      vat_rate_percent=products[pk].vat_rate_percent)
            for pk, quantity in wanted.items()
        )
