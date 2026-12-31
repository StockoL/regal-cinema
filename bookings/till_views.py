from datetime import timedelta
from itertools import groupby

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from concessions.services import (
    MAX_EACH,
    FoodOrderError,
    food_orders_closed,
    fulfilment_choices,
    menu,
    set_food_order,
)
from membership.promos import PromoRefused, find_promo
from membership.vouchers import VoucherRefused, find_voucher
from screenings.models import Screening
from staff.views import staff_permission_required
from venue.models import get_settings

from .basket import BasketError
from .models import Booking
from .services import (
    FoodChanged,
    HoldsExpired,
    HoldTimeUsedUp,
    PromoChanged,
    SeatsUnavailable,
    VoucherChanged,
    amend_booking,
    apply_membership,
    attach_customer,
    basket_lines,
    basket_total,
    cancel_pending_booking,
    drop_unusable_promo,
    drop_unusable_voucher,
    find_till_customer,
    promo_discount,
    seat_plan,
    seats_left,
    start_booking,
    take_payment_in_person,
    voucher_takes,
)
from .views import food_quantities, offered_ticket_types

# The till's own words for the shared refusals written to a customer,
# keyed by their reason code. The rule stays where it was; any code not
# here keeps the shared message (4.14).
STAFF_WORDING = {
    'members_only': "That code is for members. Attach the member's "
                    'account first.',
    'used_by_customer': 'This customer has already used this code.',
    'too_many': lambda refusal: (
        f'A booking can have up to {refusal.limit} '
        f"ticket{'' if refusal.limit == 1 else 's'}. Split a larger group "
        'into more than one booking.'
    ),
    'no_seat_delivery': 'Seat delivery is off for this screening. Choose '
                        'collection from the bar.',
    'no_fulfilment': 'Choose seat delivery or collection from the bar.',
    'too_many_each': lambda refusal: (
        f'A booking can have up to {refusal.limit} of each item.'
    ),
    'closed_since': lambda refusal: (
        f'Food and drink orders close {refusal.limit} minutes before the '
        'start, so the food has come off this sale.'
    ),
    'sold_out': lambda refusal: (
        f'{refusal.product} has sold out, so it has come off this sale.'
    ),
}


def for_staff(refusal):
    """A refusal's message as staff should read it, or None."""
    if refusal is None:
        return None
    wording = STAFF_WORDING.get(getattr(refusal, 'reason', ''), str(refusal))
    return wording(refusal) if callable(wording) else wording


# How far ahead the till lists screenings: a walk-up sale is nearly
# always for today, and sometimes for later in the week.
TILL_DAYS = 7


@staff_permission_required('bookings.create_in_venue_booking')
def till_screenings(request):
    """The first step of a sale at the till: the screenings staff can
    still sell, private ones included (4.14, 4.19)."""
    venue = get_settings()
    now = timezone.now()
    screenings = (
        Screening.objects
        .filter(cancelled_at__isnull=True,
                date_time__gt=now - timedelta(minutes=venue.trailer_minutes),
                date_time__date__lt=(timezone.localdate()
                                     + timedelta(days=TILL_DAYS)))
        .select_related('film', 'screen')
        .order_by('date_time')
    )
    rows = [
        {'screening': screening, 'seats_left': seats_left(screening),
         'online_closed': screening.online_sales_closed_under(venue)}
        for screening in screenings if screening.till_open_under(venue, now)
    ]
    # Grouped by day in the venue's time, for the list a phone shows in
    # place of the table (4.14).
    days = [
        {'date': date, 'rows': list(group)}
        for date, group in groupby(rows, key=lambda row: timezone.localdate(
            row['screening'].date_time))
    ]
    return render(request, 'bookings/staff/till_screenings.html', {
        'rows': rows, 'days': days,
        'online_paused': venue.online_sales_paused,
    })


def till_key_for(screening):
    """The session key for seats chosen at the till, kept apart from
    the online flow's so the two never mix in one browser."""
    return f'till:{screening.pk}'


def sale_key_for(screening):
    return f'till_sale:{screening.pk}'


def current_sale(request, screening):
    """The pending sale this till started for the screening, if any, so
    going back changes it instead of starting another."""
    reference = request.session.get(sale_key_for(screening))
    if not reference:
        return None
    return Booking.objects.filter(
        reference=reference, screening=screening,
        channel=Booking.Channel.IN_VENUE, status=Booking.Status.PENDING,
    ).first()


@staff_permission_required('bookings.create_in_venue_booking')
def till_seats(request, pk):
    """Choosing seats at the till, on the same seat map and the same
    rules about who holds what as the online flow (4.14)."""
    screening = get_object_or_404(
        Screening.objects.select_related('film', 'screen'), pk=pk
    )
    if not screening.till_open_under(get_settings()):
        messages.info(request,
                      'That screening can no longer be sold at the till.')
        return redirect('bookings_staff:till_screenings')
    error = None
    if request.method == 'POST':
        ids = [int(i) for i in request.POST.getlist('seats') if i.isdecimal()]
        if ids:
            request.session[till_key_for(screening)] = ids
            return redirect('bookings_staff:till_tickets', pk=screening.pk)
        error = 'Choose at least one seat.'
    booking = current_sale(request, screening)
    ticked = set(request.session.get(till_key_for(screening), []))
    if not ticked and booking:
        ticked = set(booking.holds.values_list('seat', flat=True))
    return render(request, 'bookings/staff/till_seats.html', {
        'screening': screening,
        'seat_areas': seat_plan(screening, own_booking=booking),
        'ticked': ticked,
        'error': error,
    })


@staff_permission_required('bookings.create_in_venue_booking')
def till_tickets(request, pk):
    """A ticket type for each chosen seat and any infants, then the
    seats are held for the sale through the same start_booking as
    online, with the same basket rules (4.14)."""
    screening = get_object_or_404(
        Screening.objects.select_related('film'), pk=pk
    )
    if not screening.till_open_under(get_settings()):
        messages.info(request,
                      'That screening can no longer be sold at the till.')
        return redirect('bookings_staff:till_screenings')
    key = till_key_for(screening)
    seats = list(
        screening.seats().filter(pk__in=request.session.get(key, []))
        .order_by('-area', 'row_index', 'column_index')
    )
    if not seats:
        return redirect('bookings_staff:till_seats', pk=screening.pk)
    offered = offered_ticket_types(screening)
    types_by_id = {str(ticket_type.pk): ticket_type
                   for ticket_type, _ in offered}
    booking = current_sale(request, screening)
    if request.method == 'POST':
        picked = {seat.pk: request.POST.get(f'type_{seat.pk}', '')
                  for seat in seats}
        infants = request.POST.get('infants', '0')
        infants = int(infants) if infants.isdecimal() else 0
    else:
        held = {hold.seat_id: str(hold.ticket_type_id)
                for hold in booking.holds.all()} if booking else {}
        picked = {seat.pk: held.get(seat.pk, '') for seat in seats}
        infants = booking.infant_count if booking else 0
    error = None
    if request.method == 'POST':
        choices = [(seat, types_by_id.get(picked[seat.pk]))
                   for seat in seats]
        if any(ticket_type is None for _, ticket_type in choices):
            error = 'Choose a ticket type for each seat.'
        else:
            if not request.session.session_key:
                request.session.save()
            try:
                if booking:
                    booking = amend_booking(booking, choices, infants,
                                            request.session.session_key)
                else:
                    booking = start_booking(
                        screening, choices, infants,
                        request.session.session_key,
                        channel=Booking.Channel.IN_VENUE,
                        created_by=request.user,
                    )
            except HoldTimeUsedUp:
                cancel_pending_booking(booking)
                messages.info(request, 'That sale had its 30 minutes, the '
                              'longest seats can be held. Choose the seats '
                              'again.')
                return redirect('bookings_staff:till_seats', pk=screening.pk)
            except BasketError as rule:
                error = for_staff(rule)
            except SeatsUnavailable as taken:
                request.session[key] = [seat.pk for seat in seats
                                        if seat not in taken.seats]
                names = ', '.join(seat.label for seat in taken.seats)
                messages.error(request, f'{names} has just been taken. The '
                               'other seats are still ticked.')
                return redirect('bookings_staff:till_seats', pk=screening.pk)
            else:
                del request.session[key]
                request.session[sale_key_for(screening)] = booking.reference
                return redirect('bookings_staff:till_summary',
                                reference=booking.reference)
    return render(request, 'bookings/staff/till_tickets.html', {
        'screening': screening,
        'seats': seats,
        'picked': picked,
        'ticket_types': offered,
        'infants': infants,
        'error': error,
    })


@staff_permission_required('bookings.create_in_venue_booking')
def till_summary(request, reference):
    """The order summary staff read back before taking the card: each
    seat with its ticket type and price, any infants and the total,
    worked out by the same pricing as online (4.10, 4.14). Seats whose
    hold ran out have to be chosen again."""
    booking = pending_till_sale(reference)
    # As online, a code or voucher that stopped applying comes off now,
    # with the reason, rather than showing as if it did.
    return render_summary(request, booking,
                          promo_error=for_staff(drop_unusable_promo(booking)),
                          voucher_error=drop_unusable_voucher(booking))


def pending_till_sale(reference):
    return get_object_or_404(
        Booking.objects.select_related('screening__film',
                                       'screening__screen', 'user'),
        reference=reference, channel=Booking.Channel.IN_VENUE,
        status=Booking.Status.PENDING,
    )


def render_summary(request, booking, **extra):
    holds = list(
        booking.holds.live().select_related('seat', 'ticket_type')
        .order_by('-seat__area', 'seat__row_index', 'seat__column_index')
    )
    expired = len(holds) < booking.seat_count
    venue = get_settings()
    if not expired:
        # As online, a membership that has started or ended since the
        # account was attached shows in the price now (4.10).
        apply_membership(booking)
    total = 0 if expired else basket_total(booking, holds)
    voucher_pence = voucher_takes(booking, total)
    return render(request, 'bookings/staff/till_summary.html', {
        'booking': booking,
        'screening': booking.screening,
        'expired': expired,
        'lines': [] if expired else basket_lines(booking, holds),
        'total_pence': total,
        'voucher_pence': voucher_pence,
        'to_pay_pence': total - voucher_pence,
        'promo_pence': 0 if expired else promo_discount(booking, holds),
        'food': booking.order_items.select_related('product'),
        'food_closed': food_orders_closed(booking.screening, venue),
        'food_on_sale': menu(booking).exists(),
        'cutoff_minutes': venue.food_order_cutoff_minutes,
        **extra,
    })


@staff_permission_required('bookings.create_in_venue_booking')
def till_food(request, reference):
    """Food and drink for a till sale, paid with the tickets, through
    the same set_food_order and cut-off as online (4.3, 4.14)."""
    booking = pending_till_sale(reference)
    venue = get_settings()
    if food_orders_closed(booking.screening, venue):
        return render(request, 'bookings/staff/till_food.html', {
            'booking': booking, 'closed': True,
            'cutoff_minutes': venue.food_order_cutoff_minutes,
        })
    chosen = dict(booking.order_items.values_list('product_id', 'quantity'))
    offered = fulfilment_choices(booking.screening)
    fulfilment = booking.food_fulfilment
    error = None
    if request.method == 'POST':
        fulfilment = request.POST.get('fulfilment', '')
        try:
            set_food_order(booking, food_quantities(request.POST),
                           fulfilment)
        except FoodOrderError as refused:
            error = for_staff(refused)
            chosen = {product.pk: request.POST.get(
                f'quantity_{product.pk}', '') for product in menu(booking)}
        else:
            return redirect('bookings_staff:till_summary',
                            reference=booking.reference)
    return render(request, 'bookings/staff/till_food.html', {
        'booking': booking,
        'products': menu(booking),
        'chosen': chosen,
        'fulfilment_options': [(choice, choice.label) for choice in offered],
        'fulfilment': fulfilment if fulfilment in offered else offered[0],
        'max_each': MAX_EACH,
        'error': error,
    })


@require_POST
@staff_permission_required('bookings.create_in_venue_booking')
def till_customer(request, reference):
    """Attach the account a customer gives the email of, for their
    member discount, or take it off (journey 14, "Member discount").
    """
    booking = pending_till_sale(reference)
    if request.POST.get('remove'):
        attach_customer(booking, None)
    else:
        email = request.POST.get('email', '')
        account = find_till_customer(email)
        if account is None:
            return render_summary(
                request, booking, email=email.strip(),
                customer_error='No customer account uses that address.',
            )
        attach_customer(booking, account)
    return redirect('bookings_staff:till_summary',
                    reference=booking.reference)


@require_POST
@staff_permission_required('bookings.create_in_venue_booking')
def till_promo(request, reference):
    """Enter a promo code for a till sale, or take it off, through the
    same find_promo as online (journey 5; 4.10)."""
    booking = pending_till_sale(reference)
    if request.POST.get('remove'):
        booking.promo_code = None
    else:
        code = request.POST.get('code', '')
        try:
            booking.promo_code = find_promo(code, booking)
        except PromoRefused as refused:
            return render_summary(request, booking,
                                  promo_error=for_staff(refused),
                                  promo_code=code)
    booking.save(update_fields=['promo_code'])
    return redirect('bookings_staff:till_summary',
                    reference=booking.reference)


@require_POST
@staff_permission_required('bookings.create_in_venue_booking')
def till_voucher(request, reference):
    """Enter a voucher code for a till sale, or take it off, through the
    same find_voucher as online. Nothing comes off its balance until the
    sale is confirmed (journey 5; 4.13)."""
    booking = pending_till_sale(reference)
    if request.POST.get('remove'):
        booking.voucher_used = None
    else:
        code = request.POST.get('code', '')
        try:
            booking.voucher_used = find_voucher(code)
        except VoucherRefused as refused:
            return render_summary(request, booking,
                                  voucher_error=str(refused),
                                  voucher_code=code)
    booking.voucher_applied_pence = 0
    booking.save(update_fields=['voucher_used', 'voucher_applied_pence'])
    return redirect('bookings_staff:till_summary',
                    reference=booking.reference)


@require_POST
@staff_permission_required('bookings.create_in_venue_booking')
def till_pay(request, reference):
    """"Card payment taken": pressed once the venue's terminal has
    approved the payment. Pressing it again changes nothing (4.14)."""
    booking = get_object_or_404(Booking, reference=reference,
                                channel=Booking.Channel.IN_VENUE)
    if booking.status == Booking.Status.PENDING:
        try:
            take_payment_in_person(booking)
        except HoldsExpired:
            return redirect('bookings_staff:till_summary',
                            reference=booking.reference)
        except FoodChanged as changed:
            # Nothing was taken for the food that's gone: back to the
            # summary to take the new total instead (4.13).
            for reason in changed.reasons:
                messages.warning(request, for_staff(reason))
            return redirect('bookings_staff:till_summary',
                            reference=booking.reference)
        except (PromoChanged, VoucherChanged) as changed:
            messages.warning(request, for_staff(changed))
            return redirect('bookings_staff:till_summary',
                            reference=booking.reference)
        request.session.pop(sale_key_for(booking.screening), None)
    return redirect('bookings_staff:till_paid', reference=booking.reference)


@require_POST
@staff_permission_required('bookings.create_in_venue_booking')
def till_cancel(request, reference):
    """The customer walked away before paying: the held seats go back
    on sale now rather than when the hold runs out (4.8 step 6)."""
    booking = get_object_or_404(Booking, reference=reference,
                                channel=Booking.Channel.IN_VENUE,
                                status=Booking.Status.PENDING)
    request.session.pop(sale_key_for(booking.screening), None)
    request.session.pop(till_key_for(booking.screening), None)
    cancel_pending_booking(booking)
    messages.success(request, 'Sale cancelled. Its seats are back on sale.')
    return redirect('bookings_staff:till_screenings')


@staff_permission_required('bookings.create_in_venue_booking')
def till_paid(request, reference):
    """The end of a till sale: the reference to read out, and what was
    sold and charged."""
    booking = get_object_or_404(
        Booking.objects.select_related('screening__film',
                                       'screening__screen'),
        reference=reference, channel=Booking.Channel.IN_VENUE,
        status=Booking.Status.PAID,
    )
    return render(request, 'bookings/staff/till_paid.html', {
        'booking': booking,
        'screening': booking.screening,
        'seat_bookings': booking.seats.live()
        .select_related('seat', 'ticket_type')
        .order_by('-seat__area', 'seat__row_index', 'seat__column_index'),
    })
