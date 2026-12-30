"""The reports, each worked out from the bookings and their lines when
it's asked for, so no figure is stored twice (architecture 4.9, 4.28).
Dates are the venue's own, both ends of a range included."""

from datetime import datetime, time, timedelta

from django.db.models import Count, DateField, Q, Sum
from django.db.models.functions import Coalesce, Trunc
from django.utils import timezone

from bookings.models import Booking, SeatBooking
from concessions.models import OrderItem
from screenings.models import Screening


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


def food_sales(start, end):
    """Food and drink on bookings paid on these dates and still sold, by
    product, most sold first, at what was charged after each booking's
    food and drink discount. That discount is rounded per item, so the
    sum is taken here rather than in the database (4.10)."""
    first, after = day_bounds(start, end)
    items = OrderItem.objects.filter(
        booking__paid_at__gte=first, booking__paid_at__lt=after,
        booking__status__in=SOLD,
    ).select_related('product', 'booking')
    sold = {}
    for item in items:
        row = sold.setdefault(item.product_id, {
            'product': item.product.name, 'quantity': 0, 'value': 0})
        row['quantity'] += item.quantity
        row['value'] += item.charged_pence
    return sorted(sold.values(),
                  key=lambda row: (-row['quantity'], row['product']))


def discounts(start, end):
    """What promo codes and members' discounts took off, and what
    vouchers paid, on the same bookings as the takings, from the figures
    each stored. A member's ticket discount has no stored amount, as a
    ticket keeps only the price it sold for, so those bookings are
    counted instead (journey 17, "Discounts")."""
    bookings = paid_between(start, end)
    figures = bookings.aggregate(
        promo_bookings=Count('pk', filter=Q(promo_discount_pence__gt=0)),
        promo_pence=Coalesce(Sum('promo_discount_pence'), 0),
        member_bookings=Count('pk', filter=Q(ticket_discount_percent__gt=0)),
        free_tickets=Count('pk', filter=Q(free_ticket_used=True)),
        voucher_bookings=Count('pk', filter=Q(voucher_applied_pence__gt=0)),
        voucher_pence=Coalesce(Sum('voucher_applied_pence'), 0),
    )
    items = OrderItem.objects.filter(
        booking__in=bookings.filter(food_drink_discount_percent__gt=0),
    ).select_related('booking')
    figures['member_food_bookings'] = len(
        {item.booking_id for item in items})
    figures['member_food_pence'] = sum(
        item.line_total_pence - item.charged_pence for item in items)
    return figures


def no_show_percent(sold, checked_in):
    """The share of tickets sold whose party never checked in, to the
    nearest whole percent, or None when nothing was sold."""
    if not sold:
        return None
    return round((sold - checked_in) * 100 / sold)


def attendance(start, end):
    """Each screening starting on these dates and not cancelled, with
    its tickets still sold and how many of those were checked in. An
    infant has no seat, so isn't counted (4.28)."""
    first, after = day_bounds(start, end)
    live = Q(seat_bookings__released_at__isnull=True,
             seat_bookings__booking__status__in=SOLD)
    screenings = (
        Screening.objects.filter(date_time__gte=first, date_time__lt=after,
                                 cancelled_at__isnull=True)
        .select_related('film')
        .annotate(sold=Count('seat_bookings', filter=live),
                  checked_in=Count('seat_bookings', filter=live & Q(
                      seat_bookings__booking__checked_in_at__isnull=False)))
        .order_by('date_time')
    )
    return [{'screening': screening, 'sold': screening.sold,
             'checked_in': screening.checked_in,
             'no_show_percent': no_show_percent(screening.sold,
                                                screening.checked_in)}
            for screening in screenings]


def attendance_by(rows, group):
    """Attendance added up by 'film' (by title), 'day' (the local date)
    or 'all', with the no-show rate worked out again from the sums
    rather than averaged across screenings."""
    labels = {
        'film': lambda screening: screening.film.title,
        'day': lambda screening: timezone.localdate(screening.date_time),
        'all': lambda screening: None,
    }
    grouped = {}
    for row in rows:
        label = labels[group](row['screening'])
        sums = grouped.setdefault(label, {'label': label, 'sold': 0,
                                          'checked_in': 0})
        sums['sold'] += row['sold']
        sums['checked_in'] += row['checked_in']
    ordered = sorted(grouped.values(),
                     key=lambda sums: (sums['label'] is None, sums['label']))
    return [{**sums, 'no_show_percent': no_show_percent(
        sums['sold'], sums['checked_in'])} for sums in ordered]


def totals(rows, *keys):
    """The sum of each column named, for a report's totals row."""
    return {key: sum(row[key] for row in rows) for key in keys}
