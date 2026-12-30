"""Promo codes at checkout (architecture 4.2, 4.10, journey 5). Kept
apart from services.py, which imports from bookings, so that bookings
can use it."""
from django.db.models import Q
from django.utils import timezone

from bookings.models import Booking, SeatHold

from .models import PromoCode


class PromoRefused(Exception):
    """A code that doesn't apply, with the reason in words."""


def uses(promo, booking):
    """The other bookings that have used a code: paid ones, and pending
    ones still holding their seats. Worked out each time, never kept as
    a counter (4.2)."""
    holding = SeatHold.objects.live().values('booking')
    return (Booking.objects.filter(promo_code=promo)
            .filter(Q(status__in=[Booking.Status.PAID,
                                  Booking.Status.CANCELLATION_REQUESTED])
                    | Q(status=Booking.Status.PENDING, pk__in=holding))
            .exclude(pk=booking.pk))


def find_promo(code, booking):
    """The promo code typed if it can be used on this booking now,
    matched in any case and with spaces ignored. Raises PromoRefused
    saying why not."""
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
    used = uses(promo, booking)
    if promo.max_uses is not None and used.count() >= promo.max_uses:
        raise PromoRefused('That code has been used up.')
    if (promo.max_uses_per_user is not None and booking.user_id
            and used.filter(user=booking.user_id).count()
            >= promo.max_uses_per_user):
        raise PromoRefused("You've already used this code.")
    return promo
