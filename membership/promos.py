"""Promo codes at checkout (architecture 4.2, 4.10, journey 5). Kept
apart from services.py, which imports from bookings, so that bookings
can use it."""
from django.utils import timezone

from .models import PromoCode


class PromoRefused(Exception):
    """A code that doesn't apply, with the reason in words."""


def find_promo(code):
    """The promo code typed if it's running now, matched in any case
    and with spaces ignored. Raises PromoRefused saying why not."""
    code = ''.join(code.split()).upper()
    if not code:
        raise PromoRefused('Enter a promo code.')
    promo = PromoCode.objects.filter(code=code).first()
    if promo is None:
        raise PromoRefused(
            "There's no promo code like that. Check it and try again.")
    if not promo.is_active:
        raise PromoRefused("That code isn't running at the moment.")
    now = timezone.now()
    if promo.valid_from and promo.valid_from > now:
        when = timezone.localtime(promo.valid_from)
        raise PromoRefused(f'That code starts on {when.day} {when:%B %Y}.')
    if promo.valid_until and promo.valid_until <= now:
        raise PromoRefused('That code has expired.')
    return promo
