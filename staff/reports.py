"""The reports, each worked out from the bookings and their lines when
it's asked for, so no figure is stored twice (architecture 4.9, 4.28).
Dates are the venue's own, both ends of a range included."""

from datetime import datetime, time, timedelta

from django.db.models import Count, DateField, Sum
from django.db.models.functions import Coalesce, Trunc
from django.utils import timezone

from bookings.models import Booking, SeatBooking


def day_bounds(start, end):
    """The moments a range of local dates begins and ends after."""
    first = timezone.make_aware(datetime.combine(start, time.min))
    after = timezone.make_aware(
        datetime.combine(end + timedelta(days=1), time.min))
    return first, after


def paid_between(start, end):
    """Every booking paid on these dates, whatever happened to it since:
    the money was taken that day, and refunds have their own dates."""
    first, after = day_bounds(start, end)
    return Booking.objects.filter(paid_at__gte=first, paid_at__lt=after)


def takings(start, end, period):
    """Bookings, card and voucher takings and their total for each day,
    week (from Monday) or month with any, from what each booking stored
    when it was paid (journey 17, "Live revenue")."""
    rows = (
        paid_between(start, end)
        .annotate(period=Trunc('paid_at', period, output_field=DateField(),
                               tzinfo=timezone.get_current_timezone()))
        .values('period')
        .annotate(bookings=Count('pk'),
                  card=Coalesce(Sum('amount_charged_pence'), 0),
                  voucher=Coalesce(Sum('voucher_applied_pence'), 0))
        .order_by('period')
    )
    return [{**row, 'total': row['card'] + row['voucher']} for row in rows]


# A booking still sold: paid, or paid and waiting on a cancellation
# request. Cancelled and refunded ones have let their seats go.
SOLD = [Booking.Status.PAID, Booking.Status.CANCELLATION_REQUESTED]


def ticket_mix(start, end):
    """Tickets still sold on bookings paid on these dates, by type, most
    sold first, with what they were sold for, and the infants on a lap
    on those bookings (journey 17, "Ticket mix")."""
    first, after = day_bounds(start, end)
    rows = (
        SeatBooking.objects.live()
        .filter(booking__paid_at__gte=first, booking__paid_at__lt=after)
        .values('ticket_type__name')
        .annotate(tickets=Count('pk'), value=Sum('price_pence'))
        .order_by('-tickets', 'ticket_type__name')
    )
    infants = (paid_between(start, end).filter(status__in=SOLD)
               .aggregate(infants=Coalesce(Sum('infant_count'), 0)))
    return list(rows), infants['infants']


def totals(rows, *keys):
    """The sum of each column named, for a report's totals row."""
    return {key: sum(row[key] for row in rows) for key in keys}
