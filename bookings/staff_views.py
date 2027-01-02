import csv
from datetime import date, timedelta

from django.contrib import messages
from django.db.models import Count, Prefetch, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from concessions.models import OrderItem
from concessions.services import STARTED, StartedFoodNeedsNote
from payments.base import PaymentUnavailable
from screenings.models import Screening
from screenings.templatetags.screenings_extras import pounds
from staff.models import AuditLogEntry
from staff.views import staff_permission_required
from venue.models import get_settings

from .attention import (
    duplicate_payments,
    failed_refunds,
    low_stock,
    open_disputes,
    stuck_payments,
    unsent_emails,
)
from .balance import balance_prefetch, refund_balance
from .emails import send_again
from .forms import CancelScreeningForm, PartRefundForm
from .models import (
    Booking,
    Cancellation,
    OutboundEmail,
    Refund,
    SeatBooking,
)
from .part_refunds import PartRefundNotAllowed, refund_part
from .screening_cancellation import (
    STILL_SOLD,
    ScreeningAlreadyStarted,
    cancel_screening,
    choice_deadline,
)
from .services import (
    CancellationNotAllowed,
    CardRefundNotPossible,
    CheckInRefused,
    approve_cancellation,
    booking_value,
    card_refund_possible,
    check_in,
    decline_cancellation,
    find_bookings,
    impossible_reference,
    recheck_payment,
    recheck_too_soon,
    refund_cancellation,
    retry_refund,
)

DECISIONS = [
    AuditLogEntry.Action.CANCELLATION_DECLINED,
    AuditLogEntry.Action.BOOKING_CANCELLED,
    AuditLogEntry.Action.VOUCHER_ISSUED,
    AuditLogEntry.Action.REFUND,
]


@staff_permission_required('bookings.cancel_booking')
def cancellation_list(request):
    """Customers' requests waiting for a decision, oldest first, with
    the recent decisions from the audit log (4.22; wireframe 21)."""
    waiting = (
        Cancellation.objects.filter(status=Cancellation.Status.REQUESTED)
        .select_related('booking__screening__film', 'booking__user')
        .prefetch_related(Prefetch(
            'booking__seats',
            queryset=SeatBooking.objects.select_related('seat',
                                                        'ticket_type'),
        ), Prefetch(
            'booking__order_items',
            queryset=OrderItem.objects.select_related('product'),
        ), *balance_prefetch('booking__', seats=False))
        .order_by('requested_at')
    )
    venue = get_settings()
    fee = venue.cancellation_fee_pence
    for cancellation in waiting:
        # What approving or refunding would pay: what is left after any
        # part refund (4.22, 4.32).
        cancellation.balance = refund_balance(cancellation.booking)
        charged = cancellation.booking.amount_charged_pence
        cancellation.voucher_pence = (
            None if charged is None
            else max(cancellation.balance.left - fee, 0)
        )
        cancellation.card_refund = card_refund_possible(cancellation.booking)
        # Food the venue has started on needs a Manager's note (4.3).
        cancellation.food_started = any(
            item.status in STARTED
            for item in cancellation.booking.order_items.all()
        )
    recent = (
        AuditLogEntry.objects.filter(action_type__in=DECISIONS)
        .select_related('actor', 'related_booking')[:10]
    )
    return render(request, 'bookings/staff/cancellation_list.html', {
        'venue': venue,
        'waiting': waiting,
        'fee_pence': fee,
        'recent': recent,
    })


@require_POST
@staff_permission_required('bookings.cancel_booking')
def cancellation_approve(request, pk):
    """Approve one request: the customer gets a voucher and the seats go
    back on sale (4.22). Approving issues the voucher, so this needs
    cancel_booking, not issue_voucher."""
    cancellation = get_object_or_404(Cancellation, pk=pk)
    reference = cancellation.booking.reference
    try:
        cancellation = approve_cancellation(
            cancellation, request.user, request.POST.get('note', ''),
            food_note=request.POST.get('food_note', ''),
        )
    except StartedFoodNeedsNote:
        if request.user.has_perm('concessions.cancel_started_food'):
            messages.error(request, f'Write a note about the food already '
                                    f'started to approve {reference}.')
        else:
            messages.error(request, f'{reference} has food already being '
                                    f'prepared or delivered, so it needs a '
                                    f'Manager to approve it with a note '
                                    f'about the food.')
    except ValueError:
        messages.error(request, f'Write a note to the customer to approve '
                                f'{reference}.')
    except CancellationNotAllowed:
        messages.error(request, f'The request for {reference} has already '
                                f'been decided.')
    else:
        voucher = cancellation.booking.vouchers_issued.get()
        messages.success(request, f'Approved {reference}. Voucher '
                                  f'{voucher.code} has been emailed to the '
                                  f'customer.')
    return redirect('bookings_staff:cancellation_list')


@require_POST
@staff_permission_required('bookings.refund_booking')
def cancellation_refund(request, pk):
    """Refund one request to the card instead of giving a voucher, the
    Manager's exception in 4.22 (journey 15)."""
    cancellation = get_object_or_404(Cancellation, pk=pk)
    booking = cancellation.booking
    reference = booking.reference
    try:
        refund_cancellation(
            cancellation, request.user, request.POST.get('note', ''),
            food_note=request.POST.get('food_note', ''),
        )
    except StartedFoodNeedsNote:
        messages.error(request, f'Write a note about the food already '
                                f'started to refund {reference}.')
    except ValueError:
        messages.error(request, f'Write a note to the customer to refund '
                                f'{reference}.')
    except CancellationNotAllowed:
        messages.error(request, f'The request for {reference} has already '
                                f'been decided.')
    except CardRefundNotPossible:
        messages.error(request, f"{reference} wasn't paid by card online, "
                                f"so refund it at the venue's card "
                                f"terminal or issue a voucher.")
    else:
        back = []
        if booking.amount_charged_pence:
            back.append(f'{pounds(booking.amount_charged_pence)} goes back '
                        f'to the card')
        if booking.voucher_applied_pence:
            back.append(f'{pounds(booking.voucher_applied_pence)} is back '
                        f'on their voucher')
        messages.success(request, f'Refunded {reference}: '
                                  f'{" and ".join(back)}.')
    return redirect('bookings_staff:cancellation_list')


@require_POST
@staff_permission_required('bookings.cancel_booking')
def cancellation_decline(request, pk):
    """Decline one request, with the note the customer will see."""
    cancellation = get_object_or_404(Cancellation, pk=pk)
    reference = cancellation.booking.reference
    try:
        decline_cancellation(cancellation, request.user,
                             request.POST.get('note', ''))
    except ValueError:
        messages.error(request, f'Write a note to the customer to decline '
                                f'{reference}.')
    except CancellationNotAllowed:
        messages.error(request, f'The request for {reference} has already '
                                f'been decided.')
    else:
        messages.success(request, f'Declined the request for {reference}. '
                                  f'The customer has been told.')
    return redirect('bookings_staff:cancellation_list')


@staff_permission_required('bookings.view_bookings')
def check_in_search(request):
    """The door: find a booking by reference or email and let the party
    in (journey 14; 4.32; wireframe 22)."""
    query = request.GET.get('q', '').strip()
    found = []
    if query:
        found = find_bookings(query).prefetch_related(Prefetch(
            'seats', queryset=SeatBooking.objects.live()
            .select_related('seat', 'ticket_type')
            .order_by('-seat__area', 'seat__row_index', 'seat__column_index'),
        ))
    return render(request, 'bookings/staff/check_in.html', {
        'query': query,
        'found': found,
        'can_check_in': request.user.has_perm('bookings.check_in_booking'),
        'impossible_reference': impossible_reference(query),
    })


@require_POST
@staff_permission_required('bookings.check_in_booking')
def check_in_booking(request, reference):
    """Check one party in, then come back to the same search."""
    booking = get_object_or_404(Booking, reference=reference)
    try:
        check_in(booking, request.user)
    except CheckInRefused:
        if booking.checked_in_at:
            messages.error(request, f'{reference} is already checked in.')
        else:
            messages.error(request, f"{reference} isn't paid, so it can't "
                                    f'be checked in.')
    else:
        messages.success(request, f'Checked in {reference}.')
    return redirect(f"{reverse('bookings_staff:check_in')}?q={reference}")


@staff_permission_required('bookings.view_attention')
def attention(request):
    """What needs a person, each with its action beside it (4.32)."""
    lists = {
        'stuck_payments': list(stuck_payments()),
        'unsent_emails': list(unsent_emails()),
        'failed_refunds': list(failed_refunds()),
        'open_disputes': list(open_disputes()),
        'duplicate_payments': list(duplicate_payments()),
        'low_stock': list(low_stock()),
    }
    total = sum(len(items) for items in lists.values())
    return render(request, 'bookings/staff/attention.html',
                  {**lists, 'total': total})


@require_POST
@staff_permission_required('bookings.view_attention')
def send_email_again(request, pk):
    """Send an unsent email again from the needs-attention page (4.20)."""
    email = get_object_or_404(OutboundEmail, pk=pk)
    if email.status == OutboundEmail.Status.SENT:
        messages.info(request, f'The email to {email.recipient} was '
                               f'already sent.')
    else:
        email = send_again(email.pk)
        if email.status == OutboundEmail.Status.SENT:
            messages.success(request, f'Sent the email to {email.recipient}.')
        else:
            messages.error(request, f'The email to {email.recipient} still '
                                    f'could not be sent: {email.last_error}')
    return redirect('bookings_staff:attention')


@require_POST
@staff_permission_required('bookings.refund_booking')
def try_refund_again(request, pk):
    """Send a refund Stripe refused again, from the needs-attention
    page (4.13)."""
    refund = get_object_or_404(Refund, pk=pk)
    amount = pounds(refund.amount_pence)
    if refund.status != Refund.Status.FAILED:
        messages.info(request, f'The refund of {amount} has not failed, so '
                               f'it was not sent again.')
    else:
        refund = retry_refund(refund, request.user)
        if refund.status == Refund.Status.SUCCEEDED:
            messages.success(request, f'The refund of {amount} went through.')
        else:
            messages.error(request, f'Stripe refused it again: '
                                    f'{refund.error}')
    return redirect('bookings_staff:attention')


@require_POST
@staff_permission_required('bookings.view_attention')
def check_with_stripe(request, reference):
    """Ask Stripe about a payment whose webhook never came, then go back
    to the needs-attention page that lists them (4.32)."""
    booking = get_object_or_404(Booking, reference=reference)
    if booking.status != Booking.Status.PENDING:
        messages.error(request, f'{reference} is not waiting for payment.')
    elif recheck_too_soon(booking):
        messages.error(request, f'{reference} started paying less than five '
                                f'minutes ago. Give Stripe a little longer.')
    else:
        recheck_message(request, booking)
    return redirect('bookings_staff:attention')


def recheck_message(request, booking):
    """Ask Stripe, and tell staff what it said."""
    reference = booking.reference
    try:
        paid = recheck_payment(
            booking, request.user,
            'Paid on Stripe with no webhook. Found by Check with Stripe.',
        )
    except PaymentUnavailable:
        messages.error(request, 'The site could not reach Stripe. Try '
                                'again in a minute.')
        return
    if not paid:
        messages.info(request, f'Stripe says {reference} has not been paid.')
        return
    booking.refresh_from_db()
    if booking.status == Booking.Status.REFUNDED:
        messages.error(request, f'{reference} was paid after its seats '
                                f'had gone, so the payment is being '
                                f'refunded.')
    else:
        messages.success(request, f'Stripe says {reference} was paid, '
                                  f'so it is now confirmed.')


# The bookings that will be at the door: a request still waiting stands
# until staff decide (4.22).
AT_THE_DOOR = [Booking.Status.PAID, Booking.Status.CANCELLATION_REQUESTED]


def guests(screening):
    """A screening's bookings for the door, with their seats, and their
    food with its refunds, so a line refunded on its own is marked."""
    return list(
        screening.bookings.filter(status__in=AT_THE_DOOR)
        .select_related('user', 'checked_in_by')
        .prefetch_related(Prefetch(
            'seats', queryset=SeatBooking.objects.live()
            .select_related('seat', 'ticket_type')
            .order_by('-seat__area', 'seat__row_index', 'seat__column_index'),
        ), Prefetch(
            'order_items',
            queryset=OrderItem.objects.select_related('product')
            .prefetch_related('refunds'),
        ))
        .order_by('reference')
    )


def food_summary(booking):
    """A booking's food on one line, for the guest list's file, with a
    line refunded on its own marked (4.32)."""
    items = booking.order_items.all()
    if not items:
        return ''
    return (f'{booking.get_food_fulfilment_display()}: '
            + '; '.join(
                f'{item.quantity} × {item.product.name}'
                + ('. Refunded' if item.is_refunded
                   else f'. {item.product.id_note}' if item.product.id_note
                   else '')
                for item in items
            ))


@staff_permission_required('bookings.view_bookings')
def guest_list(request, pk):
    """Everyone expected at one screening, to print or take to the door
    if the site is down (journey 14; 4.32)."""
    screening = get_object_or_404(
        Screening.objects.select_related('film', 'screen'), pk=pk
    )
    bookings = guests(screening)
    for booking in bookings:
        booking.part_refundable = (booking.status == Booking.Status.PAID
                                   and card_refund_possible(booking))
    return render(request, 'bookings/staff/guest_list.html', {
        'screening': screening,
        'bookings': bookings,
        'seat_count': sum(len(b.seats.all()) for b in bookings),
        'checked_in_count': sum(1 for b in bookings if b.checked_in_at),
        'can_cancel': (not screening.is_cancelled
                       and screening.date_time > timezone.now()),
    })


def part_refund_state(booking, tickets, food):
    """Whether a booking can be part refunded here: 'open', 'done'
    with nothing left on it, 'terminal' when it was paid at the box
    office, or 'not_paid' for one that isn't paid (4.32)."""
    if booking.status == Booking.Status.REFUNDED or not (tickets or food):
        return 'done'
    if not card_refund_possible(booking):
        return 'terminal'
    if booking.status != Booking.Status.PAID:
        return 'not_paid'
    return 'open'


@staff_permission_required('bookings.refund_booking')
def part_refund(request, reference):
    """A Manager refunds single tickets or food lines of a paid booking,
    with a reason, from the guest list (journey 15, "Part refund"; 4.32).
    Only lines not yet refunded are offered. refund_part works out where
    the money goes and refuses a line refunded since the page loaded."""
    booking = get_object_or_404(
        Booking.objects.select_related('screening__film', 'screening__screen',
                                       'user'),
        reference=reference,
    )
    tickets = list(
        booking.seats.filter(released_at__isnull=True, refunds__isnull=True)
        .select_related('seat', 'ticket_type')
        .order_by('-seat__area', 'seat__row_index', 'seat__column_index')
    )
    food = list(booking.order_items.filter(refunds__isnull=True)
                .select_related('product'))
    for item in food:
        item.booking = booking
    state = part_refund_state(booking, tickets, food)
    form = PartRefundForm(request.POST or None, tickets=tickets, food=food)
    if request.method == 'POST' and state == 'open' and form.is_valid():
        try:
            refund_part(
                booking, request.user, form.cleaned_data['reason'],
                tickets=[t for t in tickets
                         if t.pk in form.cleaned_data['tickets']],
                food=[i for i in food if i.pk in form.cleaned_data['food']],
            )
        except PartRefundNotAllowed as refused:
            form.add_error(None, str(refused))
        else:
            messages.success(request,
                             f'Part of {booking.reference} has been refunded.')
            return redirect('bookings_staff:guest_list',
                            pk=booking.screening.pk)
    return render(request, 'bookings/staff/part_refund.html', {
        'booking': booking,
        'screening': booking.screening,
        'form': form,
        'state': state,
        'left': refund_balance(booking).left,
        'happened': booking.screening.date_time <= timezone.now(),
    })


@staff_permission_required('screenings.cancel_screening')
def cancel_screening_page(request, pk):
    """Cancel a whole screening, with a reason: every booking is
    cancelled and each customer chooses a refund or a voucher (4.11).
    The page says how many bookings it touches before anything
    happens."""
    screening = get_object_or_404(
        Screening.objects.select_related('film', 'screen'), pk=pk
    )
    sold = screening.bookings.filter(status__in=STILL_SOLD)
    if screening.is_cancelled and not sold.exists():
        return redirect('bookings_staff:screening_cancelled',
                        pk=screening.pk)
    # Once cancelled, running it again only picks up bookings that
    # failed the first time, so the start time no longer matters.
    started = (not screening.is_cancelled
               and screening.date_time <= timezone.now())
    form = CancelScreeningForm(request.POST or None)
    if request.method == 'POST' and not started and form.is_valid():
        try:
            cancel_screening(screening, request.user,
                             form.cleaned_data['reason'],
                             site=request.build_absolute_uri('/'))
        except ScreeningAlreadyStarted:
            started = True
        else:
            messages.success(request, 'The screening is cancelled.')
            return redirect('bookings_staff:screening_cancelled',
                            pk=screening.pk)
    return render(request, 'bookings/staff/cancel_screening.html', {
        'screening': screening,
        'form': form,
        'started': started,
        'booking_count': sold.count(),
        'box_office_count': sold.filter(
            payment_method=Booking.PaymentMethod.CARD_IN_PERSON).count(),
    })


def cancelled_outcome(cancellation):
    """What has happened to one booking of a cancelled screening, as a
    short code for the summary page, with the refund, voucher or date it
    needs (4.11)."""
    booking = cancellation.booking
    if not booking_value(booking):
        return {'state': 'nothing'}
    if cancellation.outcome == Cancellation.Outcome.REFUND:
        # The cancellation's own refund, not an earlier part refund of
        # one ticket or food line (4.32).
        refunds = sorted((r for r in booking.refunds.all()
                          if not (r.seat_booking_id or r.order_item_id)),
                         key=lambda r: r.created_at)
        return {'state': 'refund', 'refund': refunds[-1] if refunds else None}
    if cancellation.outcome == Cancellation.Outcome.VOUCHER:
        vouchers = booking.vouchers_issued.all()
        return {'state': 'voucher', 'voucher': vouchers[0]}
    balance = refund_balance(booking)
    if not balance.left:
        return {'state': 'refunded_before'}
    if not card_refund_possible(booking):
        return {'state': 'box_office', 'left': balance.left}
    return {'state': 'waiting', 'deadline': choice_deadline(cancellation)}


@staff_permission_required('screenings.cancel_screening')
def screening_cancelled(request, pk):
    """Each booking of a cancelled screening with the customer's
    choice, the refunds staff still make at the terminal, and any
    booking that couldn't be cancelled, to try again (4.11)."""
    screening = get_object_or_404(
        Screening.objects.select_related('film', 'screen'), pk=pk,
        cancelled_at__isnull=False,
    )
    cancellations = (
        Cancellation.objects
        .filter(booking__screening=screening,
                kind=Cancellation.Kind.SCREENING_CANCELLED)
        .select_related('booking__user')
        .prefetch_related('booking__vouchers_issued', 'booking__seats',
                          *balance_prefetch('booking__', seats=False))
        .order_by('booking__reference')
    )
    rows = [{'booking': c.booking, 'value': booking_value(c.booking),
             **cancelled_outcome(c)} for c in cancellations]
    return render(request, 'bookings/staff/screening_cancelled.html', {
        'screening': screening,
        'rows': rows,
        'failed_count': screening.bookings.filter(
            status__in=STILL_SOLD).count(),
    })


@staff_permission_required('bookings.view_bookings')
def guest_list_download(request, pk):
    """The guest list as a CSV file, to keep or print if the site goes
    down before the door opens (4.32)."""
    screening = get_object_or_404(Screening.objects.select_related('film'),
                                  pk=pk)
    name = (f'guest-list-{screening.film.slug}-'
            f'{timezone.localdate(screening.date_time).isoformat()}.csv')
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{name}"'
    writer = csv.writer(response)
    writer.writerow(['Reference', 'Customer', 'Seats', 'Under 2s',
                     'Food and drink', 'Status', 'Checked in'])
    for booking in guests(screening):
        seats = '; '.join(
            f'{sold.seat.label}, {sold.ticket_type.name}'
            + (f'. {sold.ticket_type.proof_reminder}'
               if sold.ticket_type.proof_reminder else '')
            for sold in booking.seats.all()
        )
        checked_in = (
            timezone.localtime(booking.checked_in_at).strftime('%H:%M')
            if booking.checked_in_at else ''
        )
        writer.writerow([
            booking.reference,
            booking.user.email if booking.user else 'At the venue',
            seats, booking.infant_count, food_summary(booking),
            booking.get_status_display(),
            checked_in,
        ])
    return response


@staff_permission_required('bookings.view_bookings')
def screening_list(request):
    """One day's screenings, today by default, each with its bookings
    and a link to its guest list (4.32). Staff see private and
    cancelled screenings too, labelled."""
    try:
        day = date.fromisoformat(request.GET.get('date', ''))
    except ValueError:
        day = timezone.localdate()
    screenings = (
        Screening.objects.filter(date_time__date=day)
        .select_related('film', 'screen')
        .annotate(booking_count=Count(
            'bookings', filter=Q(bookings__status__in=AT_THE_DOOR),
        ))
        .order_by('date_time')
    )
    return render(request, 'bookings/staff/screening_list.html', {
        'day': day,
        'previous_day': day - timedelta(days=1),
        'next_day': day + timedelta(days=1),
        'screenings': screenings,
    })
