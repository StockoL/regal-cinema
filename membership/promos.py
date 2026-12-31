"""Promo codes at checkout (architecture 4.2, 4.10, journey 5). Kept
apart from services.py, which imports from bookings, so that bookings
can use it."""
from django.db.models import Q
from django.utils import timezone

from bookings.models import Booking, SeatHold
from bookings.pricing import apply_discount

from .models import PromoCode


class PromoRefused(Exception):
    """A code that doesn't apply, with the reason in words for the
    customer and as a short code, so the till can word it for staff
    without repeating the rule (4.14)."""

    def __init__(self, message, reason):
        super().__init__(message)
        self.reason = reason


def in_words(items):
    """A list as it's said: "Monday", "Monday and Tuesday", "Monday,
    Tuesday and Friday"."""
    if len(items) == 1:
        return items[0]
    return f'{", ".join(items[:-1])} and {items[-1]}'


def uses(promo, booking):
    """The other bookings that have used a code: paid ones, and pending
    ones that reached Pay and still hold their seats, as Pay reserves a
    use. Entering a code reserves nothing, so two customers who have
    both entered the last use don't block each other. Worked out each
    time, never kept as a counter (4.2)."""
    holding = SeatHold.objects.live().filter(
        price_pence__isnull=False).values('booking')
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
        raise PromoRefused('Enter a promo code.', 'blank')
    promo = PromoCode.objects.filter(code=code).first()
    if promo is None:
        raise PromoRefused(
            "There's no promo code like that. Check it and try again.",
            'unknown')
    if not promo.is_active:
        raise PromoRefused("That code isn't running at the moment.",
                           'inactive')
    now = timezone.now()
    if promo.valid_from and promo.valid_from > now:
        when = timezone.localtime(promo.valid_from)
        raise PromoRefused(f'That code starts on {when.day} {when:%B %Y}.',
                           'not_started')
    if promo.valid_until and promo.valid_until <= now:
        raise PromoRefused('That code has expired.', 'expired')
    screening = booking.screening
    if promo.film_id and promo.film_id != screening.film_id:
        raise PromoRefused(f'That code is only for {promo.film.title}.',
                           'other_film')
    if promo.screening_id and promo.screening_id != screening.pk:
        raise PromoRefused('That code is for a different showing.',
                           'other_screening')
    weekday = timezone.localtime(screening.date_time).weekday()
    if promo.weekdays and weekday not in promo.weekdays:
        days = in_words([PromoCode.Weekday(day).label
                         for day in sorted(promo.weekdays)])
        raise PromoRefused(f'That code is only for {days} showings.',
                           'weekday')
    types = set(promo.ticket_types.values_list('pk', flat=True))
    if types and not types & {hold.ticket_type_id
                              for hold in booking.holds.all()}:
        raise PromoRefused(
            "That code doesn't apply to any of these tickets.",
            'ticket_types')
    if promo.members_only and not (
            booking.user and booking.user.profile.current_tier()):
        raise PromoRefused(
            'That code is for members. Log in or join to use it.',
            'members_only')
    used = uses(promo, booking)
    if promo.max_uses is not None and used.count() >= promo.max_uses:
        raise PromoRefused('That code has been used up.', 'used_up')
    if (promo.max_uses_per_user is not None and booking.user_id
            and used.filter(user=booking.user_id).count()
            >= promo.max_uses_per_user):
        raise PromoRefused("You've already used this code.",
                           'used_by_customer')
    return promo


def promo_prices(promo, list_prices):
    """Each ticket type's price with the code, from {ticket type id:
    list price}, for the types it covers. A percentage is rounded half
    up, and a fixed amount comes off each ticket, never below zero
    (4.10)."""
    covered = set(promo.ticket_types.values_list('pk', flat=True))
    prices = {}
    for type_id, price in list_prices.items():
        if covered and type_id not in covered:
            continue
        if promo.kind == PromoCode.Kind.PERCENT:
            prices[type_id] = apply_discount(price, promo.amount)
        else:
            prices[type_id] = max(price - promo.amount, 0)
    return prices
