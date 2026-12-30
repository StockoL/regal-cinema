"""The reports, each worked out from the bookings and their lines when
it's asked for, so no figure is stored twice (architecture 4.9, 4.28).
Dates are the venue's own, both ends of a range included."""

from datetime import datetime, time, timedelta

from django.db.models import Count, DateField, Q, Sum
from django.db.models.functions import Coalesce, Trunc
from django.utils import timezone

from bookings.models import Booking, Refund, SeatBooking
from concessions.models import OrderItem
from membership.models import MembershipPurchase
from screenings.models import Screening
from screenings.services import layout_seats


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


def reconciliation(start, end):
    """For each day with payments: bookings, card and voucher takings,
    what Stripe kept and what the venue received, from what each booking
    stored, and how many card payments are still waiting for Stripe to
    say its fee (4.28). The totals are the sums over the same bookings
    as the takings, and a test proves it."""
    waiting = Q(amount_charged_pence__gt=0, stripe_fee_pence__isnull=True)
    rows = (
        paid_between(start, end)
        .annotate(period=Trunc('paid_at', 'day', output_field=DateField(),
                               tzinfo=timezone.get_current_timezone()))
        .values('period')
        .annotate(bookings=Count('pk'),
                  card=Coalesce(Sum('amount_charged_pence'), 0),
                  voucher=Coalesce(Sum('voucher_applied_pence'), 0),
                  fee=Coalesce(Sum('stripe_fee_pence'), 0),
                  net=Coalesce(Sum('stripe_net_pence'), 0),
                  fee_unknown=Count('pk', filter=waiting))
        .order_by('period')
    )
    return list(rows)


# Refunds of a second payment for a booking, money that was never
# counted as taken (4.32).
SECOND_PAYMENT = [Refund.DUPLICATE_PAYMENT, Refund.OUT_OF_DATE_PAYMENT]


def refunds_and_disputes(start, end):
    """Booking refunds made on these dates and disputes opened on them.
    A refund keeps only when it was made, not when Stripe confirmed it,
    so that's its date. Refunds of second payments are kept apart, and
    pending or failed ones are counted but not added in (4.28)."""
    first, after = day_bounds(start, end)
    refunds = Refund.objects.filter(
        booking__isnull=False, created_at__gte=first, created_at__lt=after)
    done = Q(status=Refund.Status.SUCCEEDED)
    second = Q(reason__in=SECOND_PAYMENT)
    figures = refunds.aggregate(
        refunds=Count('pk', filter=done & ~second),
        refunded_pence=Coalesce(Sum('amount_pence', filter=done & ~second),
                                0),
        second_refunds=Count('pk', filter=done & second),
        second_refunded_pence=Coalesce(
            Sum('amount_pence', filter=done & second), 0),
        unsettled_refunds=Count('pk', filter=~done),
    )
    figures.update(Booking.objects.filter(
        disputed_at__gte=first, disputed_at__lt=after,
    ).aggregate(
        disputes=Count('pk'),
        disputed_pence=Coalesce(Sum('amount_charged_pence'), 0),
        disputes_closed=Count('pk', filter=Q(dispute_closed_at__isnull=False)),
    ))
    card = paid_between(start, end).aggregate(
        card=Coalesce(Sum('amount_charged_pence'), 0))['card']
    figures['card_less_refunds_pence'] = card - figures['refunded_pence']
    return figures


def memberships(start, end):
    """Memberships paid for by card on these dates, whatever happened to
    them since, and membership refunds made on them, kept apart from the
    bookings so the card total can be matched to Stripe (4.28)."""
    first, after = day_bounds(start, end)
    figures = MembershipPurchase.objects.filter(
        purchased_at__gte=first, purchased_at__lt=after,
    ).aggregate(memberships=Count('pk'),
                membership_pence=Coalesce(Sum('amount_paid_pence'), 0))
    figures.update(Refund.objects.filter(
        membership_purchase__isnull=False, status=Refund.Status.SUCCEEDED,
        created_at__gte=first, created_at__lt=after,
    ).aggregate(membership_refunds=Count('pk'),
                membership_refunded_pence=Coalesce(Sum('amount_pence'), 0)))
    return figures


# Order sizes by what the card paid: (label, up to but not including).
ORDER_SIZES = [('Under £10', 1000), ('£10 to £19.99', 2000),
               ('£20 to £39.99', 4000), ('£40 or more', None)]


def fee_rate(card, fee):
    """What Stripe kept as a percentage of the card takings, to one
    decimal place, or None when there's no fee to compare."""
    if fee is None or not card:
        return None
    return round(fee * 100 / card, 1)


def payment_cost(start, end):
    """The effective fee rate on bookings paid on these dates, by month,
    by order size and by payment method. Online card payments count
    once Stripe has said its fee, and how many are still waiting is
    given too; other methods have no Stripe fee (4.28)."""
    bookings = paid_between(start, end).filter(amount_charged_pence__gt=0)
    online = Q(payment_method=Booking.PaymentMethod.CARD_ONLINE)
    known = list(bookings.filter(online, stripe_fee_pence__isnull=False)
                 .values('paid_at', 'amount_charged_pence',
                         'stripe_fee_pence'))
    groups = {'month': {}, 'size': {}}
    for booking in known:
        month = timezone.localdate(booking['paid_at']).replace(day=1)
        size = next(label for label, below in ORDER_SIZES
                    if below is None
                    or booking['amount_charged_pence'] < below)
        for group, label in (('month', month), ('size', size)):
            sums = groups[group].setdefault(label, {'label': label,
                                                    'card': 0, 'fee': 0})
            sums['card'] += booking['amount_charged_pence']
            sums['fee'] += booking['stripe_fee_pence']
    sizes = [label for label, _ in ORDER_SIZES]
    figures = {
        'month': sorted(groups['month'].values(),
                        key=lambda sums: sums['label']),
        'size': sorted(groups['size'].values(),
                       key=lambda sums: sizes.index(sums['label'])),
        'method': [],
        'waiting': bookings.filter(online,
                                   stripe_fee_pence__isnull=True).count(),
    }
    for method in Booking.PaymentMethod:
        if method == Booking.PaymentMethod.CARD_ONLINE:
            card = sum(booking['amount_charged_pence'] for booking in known)
            fee = sum(booking['stripe_fee_pence'] for booking in known)
        else:
            card = bookings.filter(payment_method=method).aggregate(
                card=Coalesce(Sum('amount_charged_pence'), 0))['card']
            fee = None
        if card:
            figures['method'].append({'label': method.label, 'card': card,
                                      'fee': fee})
    for group in ('month', 'size', 'method'):
        for sums in figures[group]:
            sums['rate'] = fee_rate(sums['card'], sums['fee'])
    return figures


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
        .select_related('film').prefetch_related('closed_areas')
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


GROUPS = {
    'film': lambda screening: screening.film.title,
    'day': lambda screening: timezone.localdate(screening.date_time),
    'all': lambda screening: None,
}


def add_up(rows, group, keys):
    """Per-screening rows summed by 'film' (by title), 'day' (the local
    date) or 'all', in order of their label."""
    grouped = {}
    for row in rows:
        label = GROUPS[group](row['screening'])
        sums = grouped.setdefault(label, dict.fromkeys(keys, 0))
        sums['label'] = label
        for key in keys:
            sums[key] += row[key]
    return sorted(grouped.values(),
                  key=lambda sums: (sums['label'] is None, sums['label']))


def attendance_by(rows, group):
    """Attendance added up by film, day or the whole range, with the
    no-show rate worked out again from the sums rather than averaged
    across screenings."""
    return [{**sums, 'no_show_percent': no_show_percent(
        sums['sold'], sums['checked_in'])}
        for sums in add_up(rows, group, ('sold', 'checked_in'))]


def percent_of(part, whole):
    """part as a whole percent of whole, or None when whole is 0."""
    return round(part * 100 / whole) if whole else None


def bookable_seats(screening):
    """The seats a screening could sell: the screen's seats in use for
    its layout, less any area closed for it (4.1). Uses the prefetched
    closed areas and the cached layout, so it adds no query per
    screening."""
    closed = {area.area for area in screening.closed_areas.all()}
    return sum(1 for seat in layout_seats(screening.screen_id,
                                          screening.layout_id)
               if seat.area not in closed)


def occupancy(rows):
    """The attendance rows with each screening's bookable seats and the
    share of them sold (4.28, journey 17, "Occupancy")."""
    result = []
    for row in rows:
        bookable = bookable_seats(row['screening'])
        result.append({'screening': row['screening'], 'sold': row['sold'],
                       'bookable': bookable,
                       'percent': percent_of(row['sold'], bookable)})
    return result


def occupancy_by(rows, group):
    """Occupancy added up by film, day or the whole range, its share
    worked out again from the sums."""
    return [{**sums, 'percent': percent_of(sums['sold'], sums['bookable'])}
            for sums in add_up(rows, group, ('sold', 'bookable'))]


def totals(rows, *keys):
    """The sum of each column named, for a report's totals row."""
    return {key: sum(row[key] for row in rows) for key in keys}
