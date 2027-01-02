import hashlib
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from accounts.models import Profile, User, get_system_user
from accounts.services import is_customer_account
from concessions.services import cancel_started_food, drop_unavailable_food
from membership.models import (
    MEMBERSHIP_LENGTH,
    MembershipPurchase,
    PromoCode,
    Voucher,
)
from membership.promos import PromoRefused, find_promo, promo_prices
from membership.vouchers import VoucherRefused, find_voucher
from payments import get_provider
from payments.base import FeeUnavailable, RefundFailed
from screenings.models import Seat
from screenings.templatetags.screenings_extras import pounds
from screenings.services import layout_seats
from staff.audit import log_action
from staff.models import AuditLogEntry
from venue.models import get_settings

from .balance import refund_balance
from .basket import check_basket
from .emails import (
    queue_booking_confirmation,
    queue_cancellation_approved,
    queue_cancellation_declined,
    queue_cancellation_refunded,
    queue_late_payment_refund,
)
from .models import (
    REFERENCE_CHARACTERS,
    Booking,
    Cancellation,
    Refund,
    SeatBooking,
    SeatHold,
)
from .pricing import apply_discount


class SeatsUnavailable(Exception):
    """Some chosen seats can't be held: taken by someone else, closed
    for this screening, or out of use. Names them, so the page can mark
    just those and keep the customer's other choices (4.8 step 4)."""

    def __init__(self, seats):
        super().__init__(f'{len(seats)} seat(s) unavailable')
        self.seats = seats


# The longest a customer can keep seats in total, however often they
# amend. Fixed, not a venue setting: it matches the shortest session
# Stripe Checkout allows, so the one extension at Pay always covers a
# whole session (4.8, 4.23).
HOLD_CAP_MINUTES = 30


class HoldTimeUsedUp(Exception):
    """The booking has had its 30 minutes, so the customer chooses
    their seats again from the start."""


def check_ticket_types(screening, choices):
    offered = set(screening.film.ticket_types())
    if any(ticket_type not in offered for _, ticket_type in choices):
        raise ValueError("A ticket type isn't offered for this film.")


def hold_seats(screening, choices, session_key, user=None, expires_at=None):
    """Hold every chosen seat with its ticket type, or none of them
    (architecture 4.8 step 3). choices is a list of (seat, ticket_type).

    Shared by the online flow and the staff till (4.14), so the online
    sales cut-off is checked by the online flow before calling this.
    The database constraint is the final word if two customers race for
    a seat between the check and the insert.
    """
    check_ticket_types(screening, choices)

    with transaction.atomic():
        now = timezone.now()
        screening.holds.filter(expires_at__lte=now).delete()
        available = set(screening.seats())
        held = set(screening.holds.values_list('seat', flat=True))
        held |= set(
            screening.seat_bookings.live().values_list('seat', flat=True)
        )
        unavailable = [
            seat for seat, _ in choices
            if seat not in available or seat.pk in held
        ]
        if unavailable:
            raise SeatsUnavailable(unavailable)
        if expires_at is None:
            expires_at = now + timedelta(
                minutes=get_settings().seat_hold_minutes
            )
        try:
            with transaction.atomic():
                return SeatHold.objects.bulk_create([
                    SeatHold(
                        screening=screening, seat=seat,
                        ticket_type=ticket_type, session_key=session_key,
                        user=user, expires_at=expires_at,
                    )
                    for seat, ticket_type in choices
                ])
        except IntegrityError:
            # Someone held one of these seats in the moment since the
            # check. Name whichever are now taken.
            taken = set(screening.holds.values_list('seat', flat=True))
            raise SeatsUnavailable(
                [seat for seat, _ in choices if seat.pk in taken]
            ) from None


def start_booking(screening, choices, infants, session_key, user=None,
                  channel=Booking.Channel.ONLINE, created_by=None):
    """Proceed to checkout: check the basket, hold the seats and make
    the pending booking that holds everything else, in one transaction,
    so a refusal at any step leaves nothing behind (4.2, 4.8 step 3).
    A sale at the till passes its channel and the staff member taking
    it (4.14). Raises BasketError or SeatsUnavailable."""
    check_basket(
        screening.film, [ticket_type for _, ticket_type in choices], infants,
        max_tickets=get_settings().max_tickets_per_booking,
    )
    with transaction.atomic():
        holds = hold_seats(screening, choices, session_key, user=user)
        booking = Booking.objects.create(
            screening=screening, user=user, infant_count=infants,
            seat_count=len(choices), channel=channel, created_by=created_by,
        )
        SeatHold.objects.filter(pk__in=[hold.pk for hold in holds]).update(
            booking=booking
        )
    return booking


class SeatsLost(Exception):
    """Another sale took one of the booking's seats, so none of them
    were sold. Once payments arrive, this is the automatic refund path
    (4.13)."""


def confirm_booking(booking):
    """Everything that happens together when a booking is paid, in one
    transaction: its holds become SeatBooking rows at the prices fixed
    when Pay was chosen, with the VAT rate snapshotted, what was
    reserved at Pay comes off its voucher, and the booking is marked
    paid. Calling it again for a paid booking changes nothing (4.32).
    Raises SeatsLost, and saves nothing, if any seat has gone."""
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        if booking.status != Booking.Status.PENDING:
            return booking
        holds = list(booking.holds.select_related('ticket_type'))
        if len(holds) != booking.seat_count:
            raise SeatsLost()
        # A hold only lacks a price if it never went through Pay, as
        # when a test confirms directly.
        prices = [hold.price_pence for hold in holds]
        if None in prices:
            prices = seat_prices(booking, holds)
        try:
            with transaction.atomic():
                SeatBooking.objects.bulk_create([
                    SeatBooking(
                        booking=booking, screening=booking.screening,
                        seat=hold.seat, ticket_type=hold.ticket_type,
                        price_pence=price,
                        vat_rate_percent=hold.ticket_type.vat_rate_percent,
                    )
                    for hold, price in zip(holds, prices)
                ])
        except IntegrityError:
            raise SeatsLost() from None
        booking.holds.all().delete()
        booking.voucher_applied_pence = take_voucher(booking)
        booking.status = Booking.Status.PAID
        booking.paid_at = timezone.now()
        booking.save(update_fields=['status', 'paid_at',
                                    'voucher_applied_pence'])
        log_free_promo(booking)
        queue_booking_confirmation(booking)
    return booking


def log_free_promo(booking):
    """A code that takes 100% off is allowed, and each booking it makes
    free is logged, so free tickets never go unseen (4.2)."""
    promo = booking.promo_code
    if promo and promo.kind == promo.Kind.PERCENT and promo.amount == 100:
        log_action(
            get_system_user(), AuditLogEntry.Action.PROMO_CODE_FREE,
            f'{promo.code} took 100% off the tickets, '
            f'{pounds(booking.promo_discount_pence)} in all.',
            booking=booking,
        )


def take_voucher(booking):
    """Take what was reserved at Pay off the booking's voucher, inside
    confirmation's transaction (4.13 step 5), and return it. The voucher
    is locked first and never goes below zero, so a payment that came
    after its reservation lapsed takes only what's left. One that
    expired while the customer was paying is still taken, since it was
    good when they pressed Pay."""
    if booking.voucher_used_id is None:
        return 0
    voucher = Voucher.objects.select_for_update().get(
        pk=booking.voucher_used_id)
    applied = min(booking.voucher_applied_pence,
                  voucher.remaining_value_pence)
    voucher.remaining_value_pence -= applied
    voucher.save(update_fields=['remaining_value_pence'])
    return applied


def record_payment_fee(booking_pk):
    """Store what Stripe kept from a paid booking and what reached the
    venue. Run after the booking is confirmed and committed, so if the
    lookup fails the booking still stands and the fee is filled in by a
    later try (4.13)."""
    booking = Booking.objects.get(pk=booking_pk)
    try:
        fee = get_provider().payment_fee(booking.stripe_payment_intent_id)
    except FeeUnavailable:
        return
    booking.stripe_fee_pence = fee.fee_pence
    booking.stripe_net_pence = fee.net_pence
    booking.save(update_fields=['stripe_fee_pence', 'stripe_net_pence'])


def refund_late_payment(booking):
    """A payment arrived after the booking's seats were sold to someone
    else (4.13). The booking is marked refunded and what was charged is
    refunded, so the customer is never left paying for seats they don't
    have."""
    booking.holds.all().delete()
    booking.status = Booking.Status.REFUNDED
    booking.save(update_fields=['status'])
    queue_late_payment_refund(booking)
    return queue_refund(
        booking, booking.stripe_payment_intent_id,
        booking.amount_charged_pence,
        'Paid after the seats were sold to someone else',
    )


def refund_duplicate_payment(booking, payment_intent_id, amount_pence):
    """A second payment arrived for a booking already settled, such as
    a customer paying on two sessions (4.32, "Paying twice"). It's
    refunded against itself and the booking is left as it was."""
    return queue_refund(booking, payment_intent_id, amount_pence,
                        Refund.DUPLICATE_PAYMENT)


def basket_fingerprint(booking, holds):
    """A hash of everything the customer is buying: each seat with its
    ticket type and fixed price, the food as charged and how it's
    served, the infants and the voucher. Any change after Pay gives a
    different hash (4.32)."""
    basket = [
        sorted((hold.seat_id, hold.ticket_type_id, hold.price_pence)
               for hold in holds),
        sorted((item.product_id, item.quantity, item.charged_pence)
               for item in booking.order_items.all()),
        booking.food_fulfilment, booking.infant_count,
        booking.voucher_used_id,
    ]
    return hashlib.sha256(repr(basket).encode()).hexdigest()


def settle_payment(booking, payment_intent_id, amount_pence, *,
                   session_id):
    """Act on Stripe's word that a booking's session was paid, whether
    it came by webhook or by asking Stripe (4.32). A pending booking is
    confirmed, or refunded if its seats have gone. A payment that isn't
    for the booking's current session, or not for the amount and basket
    agreed at Pay, is refunded and the booking stays pending, so a
    booking is only ever confirmed for what was paid. A settled booking
    paid again by a different payment has that payment refunded. The
    booking is locked first, so two reports of one payment act once.
    Returns whether this call confirmed the booking."""
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        if booking.status != Booking.Status.PENDING:
            if payment_intent_id != booking.stripe_payment_intent_id:
                refund_duplicate_payment(booking, payment_intent_id,
                                         amount_pence)
            return False
        holds = list(booking.holds.all())
        # Fewer holds than seats means seats were lost, which confirming
        # finds and refunds as a late payment.
        changed = (len(holds) == booking.seat_count
                   and basket_fingerprint(booking, holds)
                   != booking.checkout_fingerprint)
        if (session_id != booking.stripe_checkout_session_id
                or amount_pence != booking.checkout_amount_pence
                or changed):
            queue_refund(booking, payment_intent_id, amount_pence,
                         Refund.OUT_OF_DATE_PAYMENT)
            return False
        # Recorded before confirming, so a refund can find the payment
        # even if the seats turn out to be lost.
        booking.stripe_payment_intent_id = payment_intent_id
        booking.amount_charged_pence = amount_pence
        booking.save(update_fields=['stripe_payment_intent_id',
                                    'amount_charged_pence'])
        try:
            confirm_booking(booking)
        except SeatsLost:
            refund_late_payment(booking)
            return False
        transaction.on_commit(lambda: record_payment_fee(booking.pk))
        return True


# The webhook usually comes within seconds, so it gets this long before
# staff can ask Stripe themselves (4.32).
RECHECK_AFTER = timedelta(minutes=5)


def recheck_too_soon(booking):
    """Whether the booking's session is too new for staff to ask Stripe
    about yet."""
    return (booking.checkout_started_at is None
            or timezone.now() - booking.checkout_started_at < RECHECK_AFTER)


def recheck_payment(booking, actor, reason):
    """Ask Stripe whether the booking's session was paid, for when its
    webhook never came (4.32). A paid session is settled just as the
    webhook would settle it, so running this alongside the webhook acts
    once. A booking this confirms is logged under the actor, staff or
    the system user. Returns whether Stripe said it was paid."""
    if not booking.stripe_checkout_session_id:
        return False
    session = get_provider().get_checkout_session(
        booking.stripe_checkout_session_id
    )
    if not session.paid:
        return False
    with transaction.atomic():
        if settle_payment(booking, session.payment_intent_id,
                          session.amount_pence, session_id=session.id):
            log_action(actor, AuditLogEntry.Action.PAYMENT_CONFIRMED,
                       reason, booking=booking)
    return True


def queue_refund(booking, payment_intent_id, amount_pence, reason,
                 membership_purchase=None, created_by=None, **line):
    """Record a pending refund, named to the staff member who made it or
    else the system user, and send it to the provider once the
    transaction has committed (4.13). It's for a booking or, with no
    booking, for a membership purchase. line names the seat_booking or
    order_item of a part refund (4.32)."""
    refund = Refund.objects.create(
        booking=booking, membership_purchase=membership_purchase, **line,
        stripe_payment_intent_id=payment_intent_id,
        amount_pence=amount_pence, reason=reason,
        created_by=created_by or get_system_user(),
    )
    transaction.on_commit(lambda: send_refund(refund.pk))
    return refund


def send_refund(refund_pk):
    """Ask the provider for a pending refund and record the answer. The
    idempotency key comes from the refund's row, so sending it again,
    as a retry does, can never pay out twice (4.13, 4.32)."""
    refund = Refund.objects.get(pk=refund_pk)
    try:
        refund.stripe_refund_id = get_provider().refund(
            payment_intent_id=refund.stripe_payment_intent_id,
            amount_pence=refund.amount_pence,
            idempotency_key=f'refund-{refund.pk}',
        )
        refund.status = Refund.Status.SUCCEEDED
    except RefundFailed as error:
        refund.status = Refund.Status.FAILED
        refund.error = str(error)
    refund.save(update_fields=['stripe_refund_id', 'status', 'error'])


def retry_refund(refund, staff):
    """A member of staff sends a refund Stripe refused again, with the
    same idempotency key, so it can't pay out twice (4.13). Money goes
    out on their say-so, so it's logged under them with how it went.
    Returns the refund as it ends up."""
    send_refund(refund.pk)
    refund.refresh_from_db()
    if refund.status == Refund.Status.SUCCEEDED:
        outcome = 'it went through'
    else:
        outcome = f'Stripe refused it again: {refund.error}'
    log_action(staff, AuditLogEntry.Action.REFUND,
               f'Sent a failed refund of {pounds(refund.amount_pence)} '
               f'again, and {outcome}', booking=refund.booking,
               user=refund.customer)
    return refund


class CancellationNotAllowed(Exception):
    """The booking can't be cancelled online now: it isn't paid, it has
    already been asked about, it's past, or it's inside the cutoff."""


def cancellation_state(booking, venue=None):
    """What a customer can do about cancelling a booking (4.22).

    'open' when it's paid and more than the venue's cutoff away, so the
    request form is offered; 'phone' when it's paid but inside the
    cutoff and still to come, so the page gives the box office; None
    for a booking that's past, not paid or already being dealt with.
    A page listing many bookings passes the venue settings in, so they
    are read once.
    """
    if booking.status != Booking.Status.PAID:
        return None
    starts = booking.screening.date_time
    now = timezone.now()
    if starts <= now:
        return None
    venue = venue or get_settings()
    cutoff = timedelta(hours=venue.cancellation_cutoff_hours)
    return 'open' if now < starts - cutoff else 'phone'


def request_cancellation(booking, reason=''):
    """A customer asks to cancel a booking (4.22). A Cancellation is
    recorded with their reason and the booking moves to
    cancellation_requested, for staff to approve or decline. Raises
    CancellationNotAllowed if it can't be asked for online."""
    with transaction.atomic():
        booking = Booking.objects.select_for_update().select_related(
            'screening'
        ).get(pk=booking.pk)
        if cancellation_state(booking) != 'open':
            raise CancellationNotAllowed()
        cancellation = Cancellation.objects.create(
            booking=booking, kind=Cancellation.Kind.CUSTOMER_REQUEST,
            reason=reason,
        )
        booking.status = Booking.Status.CANCELLATION_REQUESTED
        booking.save(update_fields=['status'])
    return cancellation


def decide(cancellation, staff, note, status):
    """Lock a waiting request and its booking, and record the decision
    on the request. Shared by approving and declining, which each need
    a note (4.22). Raises ValueError without a note, and
    CancellationNotAllowed if the request isn't waiting."""
    if not note or not note.strip():
        raise ValueError('A decision needs a note to the customer.')
    cancellation = Cancellation.objects.select_for_update().get(
        pk=cancellation.pk
    )
    if cancellation.status != Cancellation.Status.REQUESTED:
        raise CancellationNotAllowed()
    # Lock the booking alone: its customer is an optional join.
    cancellation.booking = (
        Booking.objects.select_for_update(of=('self',))
        .select_related('screening__film', 'user')
        .get(pk=cancellation.booking_id)
    )
    cancellation.status = status
    cancellation.decided_by = staff
    cancellation.decided_at = timezone.now()
    cancellation.decision_note = note.strip()
    return cancellation


def decline_cancellation(cancellation, staff, note):
    """Staff turn a customer's request down (4.22). The note goes to the
    customer. The booking returns to paid, the decision is logged with
    the staff member's name, and the customer can ask again later."""
    with transaction.atomic():
        cancellation = decide(cancellation, staff, note,
                              Cancellation.Status.DECLINED)
        cancellation.save()
        booking = cancellation.booking
        booking.status = Booking.Status.PAID
        booking.save(update_fields=['status'])
        log_action(staff, AuditLogEntry.Action.CANCELLATION_DECLINED,
                   note, booking=booking)
        queue_cancellation_declined(booking, cancellation.decision_note)
    return cancellation


def booking_value(booking):
    """What a booking was worth to the customer: what was paid by card
    and by voucher together, or, for one marked paid by hand, its seats'
    stored prices. Never worked out again from today's prices (4.2)."""
    if booking.amount_charged_pence is not None:
        return booking.total_paid_pence
    return sum(booking.seats.values_list('price_pence', flat=True))


def approve_cancellation(cancellation, staff, note, food_note=''):
    """Staff agree to a customer's request (4.22). The customer gets a
    voucher for what is left of the booking's value after any part
    refund (4.32), less the venue's cancellation fee,
    the seats go back on sale at once, the booking is cancelled, and the
    decision is logged with the voucher. The customer is emailed the
    code. Its food goes too, and food already started needs a
    Manager's note (4.3), or nothing changes."""
    with transaction.atomic():
        cancellation = decide(cancellation, staff, note,
                              Cancellation.Status.APPROVED)
        booking = cancellation.booking
        cancel_started_food(booking, staff, food_note)
        fee = get_settings().cancellation_fee_pence
        value = max(refund_balance(booking).left - fee, 0)
        voucher = Voucher.objects.create(
            initial_value_pence=value, remaining_value_pence=value,
            source=Voucher.Source.BOOKING_CANCELLED, source_booking=booking,
        )
        cancellation.outcome = Cancellation.Outcome.VOUCHER
        cancellation.fee_pence = fee
        cancellation.save()
        release_seats(booking)
        booking.status = Booking.Status.CANCELLED
        booking.save(update_fields=['status'])
        log_action(staff, AuditLogEntry.Action.BOOKING_CANCELLED, note,
                   booking=booking, voucher=voucher)
        queue_cancellation_approved(cancellation, voucher)
    return cancellation


class CardRefundNotPossible(Exception):
    """The site can't refund this booking's card payment: it was paid
    at the venue's own terminal, or marked paid with no Stripe payment
    behind it."""


def card_refund_possible(booking):
    """Whether a refund can go back through Stripe. A booking the
    voucher paid in full has nothing to send, so it can."""
    if booking.amount_charged_pence == 0:
        return True
    return (booking.amount_charged_pence is not None
            and booking.payment_method == Booking.PaymentMethod.CARD_ONLINE
            and bool(booking.stripe_payment_intent_id))


def refund_cancellation(cancellation, staff, note, food_note=''):
    """A Manager refunds a customer's request to the card instead of
    giving a voucher, the exception in 4.22. What is left of the card
    payment goes back, with no cancellation fee, and what is left of
    the voucher's share goes back on the voucher (refund_whats_left).
    The seats go back on sale, the booking is refunded, and the refund
    is logged with the reason. The view checks refund_booking. Raises
    CardRefundNotPossible, changing nothing, if the payment can't be
    refunded here."""
    with transaction.atomic():
        cancellation = decide(cancellation, staff, note,
                              Cancellation.Status.APPROVED)
        booking = cancellation.booking
        if not card_refund_possible(booking):
            raise CardRefundNotPossible()
        cancel_started_food(booking, staff, food_note)
        # Before the booking is settled, while the balance is still open.
        paid_from, voucher = refund_whats_left(
            booking, 'Cancelled at the customer\'s request', staff)
        cancellation.outcome = Cancellation.Outcome.REFUND
        cancellation.save()
        release_seats(booking)
        booking.status = Booking.Status.REFUNDED
        booking.save(update_fields=['status'])
        log_action(staff, AuditLogEntry.Action.REFUND, note,
                   booking=booking, voucher=voucher)
        queue_cancellation_refunded(cancellation, voucher, paid_from)
    return cancellation


def refund_whats_left(booking, reason, created_by=None):
    """Refund all that is left of a booking, as refund_balance works it
    out, so a part refund is never paid twice (4.13, 4.32): the card's
    share to the card and the voucher's share back on the voucher.
    Returns the balance it paid from and the voucher, or None, so the
    customer can be told what went where."""
    balance = refund_balance(booking)
    if balance.card_left:
        queue_refund(booking, booking.stripe_payment_intent_id,
                     balance.card_left, reason, created_by=created_by)
    return balance, give_voucher_share_back(booking, balance.voucher_left)


def give_voucher_share_back(booking, amount=None):
    """Put what a voucher paid for a refunded booking back on it, or on
    a new voucher if it has expired (4.13), and return that voucher, or
    None if no voucher paid. amount is part of it, for a part refund
    (4.32); by default it's all the voucher paid."""
    if amount is None:
        amount = booking.voucher_applied_pence
    if not amount:
        return None
    voucher = Voucher.objects.select_for_update().get(
        pk=booking.voucher_used_id)
    if voucher.expires_at <= timezone.now():
        return Voucher.objects.create(
            initial_value_pence=amount, remaining_value_pence=amount,
            source=Voucher.Source.BOOKING_CANCELLED, source_booking=booking,
        )
    voucher.remaining_value_pence += amount
    voucher.save(update_fields=['remaining_value_pence'])
    return voucher


def reference_code(query):
    """What staff typed, as the five characters after RGL-: any case,
    with spaces or a hyphen, with or without the RGL."""
    code = query.strip().upper().replace(' ', '').replace('-', '')
    return code[3:] if code.startswith('RGL') else code


def impossible_reference(query):
    """Whether what was typed is shaped like a reference but holds a
    character references never have (0, O, 1, I or L, see 4.2), so the
    page can say why nothing was found. An email address is left
    alone, since it often has an l in it."""
    code = reference_code(query)
    return ('@' not in query and len(code) == 5 and code.isalnum()
            and any(c not in REFERENCE_CHARACTERS for c in code))


def find_bookings(query, on_date=None):
    """The staff search box (4.32): a booking reference however it was
    typed, in any case, with spaces, without its hyphen or its RGL, or
    part of the customer's email address. A date narrows it to that
    day's screenings. Bookings still at checkout aren't found."""
    query = query.strip()
    if not query:
        return Booking.objects.none()
    code = reference_code(query)
    matches = Q(user__email__icontains=query)
    if len(code) == 5:
        matches |= Q(reference=f'RGL-{code}')
    bookings = Booking.objects.filter(matches).exclude(
        status=Booking.Status.PENDING
    )
    if on_date is not None:
        bookings = bookings.filter(screening__date_time__date=on_date)
    return (bookings.select_related('screening__film', 'screening__screen',
                                    'user', 'checked_in_by')
            .order_by('screening__date_time'))


class CheckInRefused(Exception):
    """The booking isn't paid, or the party is already in."""


def check_in(booking, staff):
    """Let a party in at the door (4.2). The booking records who and
    when, and the audit entry's reason is the status reached, so staff
    type nothing at the door (4.9). A booking can only be checked in
    once, and only when it's paid."""
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        if (booking.status != Booking.Status.PAID
                or booking.checked_in_at is not None):
            raise CheckInRefused()
        booking.checked_in_at = timezone.now()
        booking.checked_in_by = staff
        booking.save(update_fields=['checked_in_at', 'checked_in_by'])
        log_action(staff, AuditLogEntry.Action.CHECKED_IN, 'Checked in',
                   booking=booking)
    return booking


def release_seats(booking):
    """Put a booking's sold seats back on sale at once. The rows are
    kept with released_at set, never deleted, so the sale stays on
    record (4.2, 4.8). Seats already released keep their first time."""
    booking.seats.live().update(released_at=timezone.now())


def free_tickets_left(user, now=None, booking=None):
    """How many of their tier's free tickets a member has left this
    membership year (4.4). It's worked out from their paid bookings,
    never stored: one that's cancelled or refunded stops counting, so
    its ticket comes back. A pending booking that has reached Pay with
    a free ticket holds it while its seats are held, so two checkouts
    can't both have the last one. The booking being priced is left
    out."""
    now = now or timezone.now()
    tier = user.profile.current_tier(now)
    if tier is None or not tier.free_tickets_per_year:
        return 0
    ends = (MembershipPurchase.objects
            .filter(user=user, status=MembershipPurchase.Status.PAID,
                    expires_at__gt=now,
                    expires_at__lte=now + MEMBERSHIP_LENGTH)
            .order_by('expires_at')
            .values_list('expires_at', flat=True).first()
            or user.profile.membership_expires_at)
    used = user.bookings.filter(
        free_ticket_used=True,
        status__in=[Booking.Status.PAID,
                    Booking.Status.CANCELLATION_REQUESTED],
        paid_at__gte=ends - MEMBERSHIP_LENGTH, paid_at__lt=ends,
    ).count()
    # Its holds were priced at Pay and haven't run out.
    at_pay = SeatHold.objects.live().filter(
        price_pence__isnull=False).values('booking')
    reserved = user.bookings.filter(
        free_ticket_used=True, status=Booking.Status.PENDING,
        pk__in=at_pay,
    )
    if booking is not None:
        reserved = reserved.exclude(pk=booking.pk)
    return max(tier.free_tickets_per_year - used - reserved.count(), 0)


def apply_membership(booking):
    """Give a pending booking its customer's current tier, discount
    rates and, with one left, a free ticket, or none of them (4.2,
    4.4). Run when the order is shown and again when Pay is chosen, so
    the price charged is the price seen."""
    tier = booking.user.profile.current_tier() if booking.user else None
    snapshot = {
        'membership_tier_at_booking': tier,
        'ticket_discount_percent': tier.ticket_discount_percent if tier else 0,
        'food_drink_discount_percent':
            (tier.food_drink_discount_percent or 0) if tier else 0,
        'free_ticket_used': bool(tier) and free_tickets_left(
            booking.user, booking=booking) > 0,
    }
    if any(getattr(booking, field) != value
           for field, value in snapshot.items()):
        for field, value in snapshot.items():
            setattr(booking, field, value)
        booking.save(update_fields=list(snapshot))
    return booking


def find_till_customer(email):
    """The customer account using exactly this address, in any case, so
    staff can attach it to a till sale, or None. As on the customer
    page, one account or none, never a list of near matches. Staff,
    the system user and deactivated accounts never match (4.14, 4.32).
    """
    if not email.strip():
        return None
    account = User.objects.filter(email__iexact=email.strip(),
                                  is_active=True).first()
    return account if account and is_customer_account(account) else None


def attach_customer(booking, account):
    """Attach a customer's account to a pending till sale, or take it
    off with None, and price it for their membership as online (4.14).
    """
    booking.user = account
    booking.save(update_fields=['user'])
    return apply_membership(booking)


def ticket_prices(booking):
    """Each ticket type's price at this screening after the booking's
    ticket discount, taken off each ticket on its own (4.10)."""
    return {price.ticket_type_id: apply_discount(
                price.price_pence, booking.ticket_discount_percent)
            for price in booking.screening.prices.all()}


def seat_pricing(booking, holds):
    """What each held seat costs, in the holds' order, and what the
    promo code took off it. A ticket starts at its price after the
    booking's ticket discount, except that a free ticket from the
    allowance goes on the cheapest one that isn't a companion's (4.4),
    since a companion ticket is free already. Then it takes its promo
    price instead if that's lower, so a code and membership never stack
    (4.10 step 2)."""
    prices = ticket_prices(booking)
    charged = [prices[hold.ticket_type_id] for hold in holds]
    if booking.free_ticket_used:
        eligible = [n for n, hold in enumerate(holds)
                    if not hold.ticket_type.is_companion and charged[n]]
        if eligible:
            charged[min(eligible, key=lambda n: charged[n])] = 0
    taken = [0] * len(holds)
    if booking.promo_code_id:
        listed = {price.ticket_type_id: price.price_pence
                  for price in booking.screening.prices.all()}
        promo = promo_prices(booking.promo_code, listed)
        for n, hold in enumerate(holds):
            price = promo.get(hold.ticket_type_id)
            if price is not None and price < charged[n]:
                charged[n] = price
                taken[n] = listed[hold.ticket_type_id] - price
    return list(zip(charged, taken))


def seat_prices(booking, holds):
    """What each held seat costs, in the holds' order."""
    return [charged for charged, _ in seat_pricing(booking, holds)]


def promo_discount(booking, holds):
    """What the promo code takes off the held seats, in pence: on each
    ticket where it beat the member price, its list price less its
    promo price (4.2)."""
    return sum(taken for _, taken in seat_pricing(booking, holds))


def basket_lines(booking, holds):
    """Each held seat with its price in pence at this screening, after
    any membership discount or free ticket."""
    holds = list(holds)
    return list(zip(holds, seat_prices(booking, holds)))


def basket_total(booking, holds):
    """What the customer pays for their held seats and any food, in
    pence, the food at the price it was ordered at, each after the
    booking's membership discount, before any voucher (4.10)."""
    seats = sum(price for _, price in basket_lines(booking, holds))
    food = sum(item.charged_pence for item in booking.order_items.all())
    return seats + food


# Stripe won't take a card payment smaller than this in pounds.
MINIMUM_CARD_PENCE = 30


def voucher_reserved_elsewhere(voucher, booking):
    """What other pending bookings reserved of this voucher at Pay and
    still hold seats for (4.13). A reservation lapses with its holds,
    so nothing has to clear it."""
    holding = SeatHold.objects.live().values('booking')
    return (Booking.objects
            .filter(voucher_used=voucher, status=Booking.Status.PENDING,
                    pk__in=holding)
            .exclude(pk=booking.pk)
            .aggregate(reserved=Sum('voucher_applied_pence'))['reserved']
            or 0)


def voucher_takes(booking, total):
    """How much of the booking's voucher comes off this total (4.10
    step 3): its balance less what other checkouts have reserved, up to
    the total. It never leaves less than Stripe's minimum to pay by
    card, so in that case the voucher takes a little less and keeps the
    difference."""
    voucher = booking.voucher_used
    if voucher is None or not voucher.is_usable:
        return 0
    available = (voucher.remaining_value_pence
                 - voucher_reserved_elsewhere(voucher, booking))
    takes = max(min(available, total), 0)
    if 0 < total - takes < MINIMUM_CARD_PENCE:
        takes = max(total - MINIMUM_CARD_PENCE, 0)
    return takes


def drop_unusable_voucher(booking):
    """Take the booking's voucher off if it has expired or been used up
    since it was entered, and return why. Returns None when there's no
    voucher or it can still be spent."""
    if booking.voucher_used_id is None:
        return None
    try:
        booking.voucher_used = find_voucher(booking.voucher_used.code)
    except VoucherRefused as refused:
        booking.voucher_used = None
        booking.voucher_applied_pence = 0
        booking.save(update_fields=['voucher_used',
                                    'voucher_applied_pence'])
        return str(refused)
    return None


def drop_unusable_promo(booking):
    """Take the booking's promo code off if it no longer applies, such
    as when it has expired or the tickets have changed, and return the
    refusal, which reads as the reason why and carries its code.
    Returns None when there's no code or it still applies."""
    if booking.promo_code_id is None:
        return None
    try:
        find_promo(booking.promo_code.code, booking)
    except PromoRefused as refused:
        booking.promo_code = None
        booking.promo_discount_pence = 0
        booking.save(update_fields=['promo_code', 'promo_discount_pence'])
        return refused
    return None


class HoldsExpired(Exception):
    """Some of the booking's seats are no longer held, so the customer
    has to choose them again before paying."""


class VoucherChanged(Exception):
    """The booking's voucher can't be spent any more, so it was taken
    off when Pay was pressed. Its message says why."""


class PromoChanged(Exception):
    """The booking's promo code no longer applies, so it was taken off
    when Pay was pressed. Its message says why, and its reason is the
    refusal's code."""

    def __init__(self, refusal):
        super().__init__(str(refusal))
        self.reason = refusal.reason


class FoodChanged(Exception):
    """Food was taken off the booking when Pay was pressed, so the
    customer sees the new total before paying it. Holds the reasons."""

    def __init__(self, reasons):
        super().__init__(' '.join(str(reason) for reason in reasons))
        self.reasons = reasons


# Stripe refuses a session that expires less than 30 minutes after it
# receives the request, so the session asks for a minute more (4.13).
CHECKOUT_SESSION_MINUTES = 31


def price_for_payment(booking):
    """Fix what a pending booking will be charged, the same way for
    Stripe and for the till: the holds must still be live, food that
    has sold out and a voucher or promo code that stopped applying are
    refused, each seat's price is fixed on its hold and the voucher's
    share reserved (4.10, 4.13 step 3, 4.14). Returns the live holds
    and what's left to charge in pence. Raises HoldsExpired,
    FoodChanged, VoucherChanged or PromoChanged."""
    holds = list(booking.holds.live().select_related('ticket_type'))
    if len(holds) != booking.seat_count:
        raise HoldsExpired()
    dropped = drop_unavailable_food(booking)
    if dropped:
        raise FoodChanged(dropped)
    reason = drop_unusable_voucher(booking)
    if reason:
        raise VoucherChanged(reason)
    # The member and the promo code are locked while the free ticket and
    # the code's use are decided and the seats priced, so two checkouts
    # can't both take the last of either (4.4, 4.13).
    with transaction.atomic():
        if booking.user_id:
            Profile.objects.select_for_update().get(user=booking.user_id)
        if booking.promo_code_id:
            PromoCode.objects.select_for_update().get(
                pk=booking.promo_code_id)
        reason = drop_unusable_promo(booking)
        if not reason:
            apply_membership(booking)
            for hold, price in basket_lines(booking, holds):
                hold.price_pence = price
            SeatHold.objects.bulk_update(holds, ['price_pence'])
            booking.promo_discount_pence = promo_discount(booking, holds)
            booking.save(update_fields=['promo_discount_pence'])
    if reason:
        raise PromoChanged(reason)
    total = basket_total(booking, holds)
    # The voucher is locked while its share is reserved, so two
    # checkouts can't both count the same balance (4.13).
    with transaction.atomic():
        if booking.voucher_used_id:
            booking.voucher_used = Voucher.objects.select_for_update().get(
                pk=booking.voucher_used_id)
        booking.voucher_applied_pence = voucher_takes(booking, total)
        booking.save(update_fields=['voucher_applied_pence'])
    total -= booking.voucher_applied_pence
    return holds, total


def take_payment_in_person(booking):
    """Staff have taken the card on the venue's terminal: the booking
    is priced as online and confirmed by the same confirm_booking, with
    no Stripe call (4.14). Raises HoldsExpired if any seat has gone, or
    whatever price_for_payment raises, and then nothing is sold."""
    _, total = price_for_payment(booking)
    try:
        with transaction.atomic():
            booking.payment_method = Booking.PaymentMethod.CARD_IN_PERSON
            booking.amount_charged_pence = total
            booking.save(update_fields=['payment_method',
                                        'amount_charged_pence'])
            return confirm_booking(booking)
    except SeatsLost:
        raise HoldsExpired() from None


def start_payment(booking, success_url, cancel_url):
    """The customer chose Pay (4.13 step 3). Ask the payment provider
    for a Checkout Session for the total, store its id on the booking,
    and extend the holds once to the session's expiry, so the seats
    can't go to anyone else while the customer pays (4.8 step 5). The
    idempotency key comes from the booking and its basket, so pressing
    Pay twice gets the same session. Raises HoldsExpired, or
    FoodChanged when food has sold out or orders have closed since it
    was added, or VoucherChanged when the voucher has expired or been
    used up since it was entered, or PromoChanged when the promo code
    no longer applies. Only what the voucher doesn't cover
    is charged (4.10 step 4). When it covers everything, the booking is
    confirmed straight away without Stripe and None is returned (4.13
    step 2)."""
    holds, total = price_for_payment(booking)
    fingerprint = basket_fingerprint(booking, holds)
    provider = get_provider()
    previous = booking.stripe_checkout_session_id
    current = provider.get_checkout_session(previous) if previous else None
    if current is not None and current.is_open:
        # Back while the session is still open: return to it (4.13 step
        # 7), unless what it would charge for has changed. Then it's
        # closed, so only one session can ever take payment (4.32).
        if (total and current.amount_pence == total
                and fingerprint == booking.checkout_fingerprint):
            return current
        provider.expire_checkout_session(previous)
    if total == 0:
        try:
            with transaction.atomic():
                booking.amount_charged_pence = 0
                booking.checkout_amount_pence = 0
                booking.save(update_fields=['amount_charged_pence',
                                            'checkout_amount_pence'])
                confirm_booking(booking)
        except SeatsLost:
            raise HoldsExpired() from None
        return None
    # The previous session is part of the key, so a session that expired
    # or closed is followed by a new one, not handed back by Stripe.
    key = hashlib.sha256(
        f'{booking.pk}:{fingerprint}:{total}:{previous}'.encode()
    ).hexdigest()
    tickets = 'ticket' if len(holds) == 1 else 'tickets'
    food = ' with food and drink' if booking.order_items.exists() else ''
    session = provider.create_checkout_session(
        reference=booking.reference, amount_pence=total,
        description=f'{booking.screening.film.title}, '
                    f'{len(holds)} {tickets}{food}',
        success_url=success_url, cancel_url=cancel_url,
        expires_at=timezone.now() + timedelta(
            minutes=CHECKOUT_SESSION_MINUTES
        ),
        idempotency_key=f'checkout-{key}',
    )
    with transaction.atomic():
        if session.id != booking.stripe_checkout_session_id:
            booking.stripe_checkout_session_id = session.id
            booking.checkout_started_at = timezone.now()
            booking.save(update_fields=['stripe_checkout_session_id',
                                        'checkout_started_at'])
        booking.checkout_amount_pence = session.amount_pence
        booking.checkout_fingerprint = fingerprint
        booking.save(update_fields=['checkout_amount_pence',
                                    'checkout_fingerprint'])
        booking.holds.update(expires_at=session.expires_at)
    return session


def seat_plan(screening, own_booking=None):
    """The seats a customer can see for a screening, area by area (the
    stalls, then the circle), each with how many grid columns it spans.
    Each seat has a status: available, sold (held by anyone else or
    sold) or outside section (an area closed for this screening, 4.1,
    4.17). The customer's own held seats count as available to them.
    Seats out of use and other layouts' seats aren't shown, so they
    leave a gap in the grid."""
    seats = layout_seats(screening.screen_id, screening.layout_id)
    closed = set(screening.closed_areas.values_list('area', flat=True))
    held = screening.holds.live()
    if own_booking is not None:
        held = held.exclude(booking=own_booking)
    held = set(held.values_list('seat', flat=True))
    held |= set(
        screening.seat_bookings.live().values_list('seat', flat=True)
    )
    areas = []
    for area, name in ((Seat.Area.STALLS, 'Stalls'),
                       (Seat.Area.CIRCLE, 'Circle')):
        in_area = [seat for seat in seats if seat.area == area]
        if not in_area:
            continue
        # Lettered rows (the circle) get their letter in the first grid
        # column, so their seats move over by one.
        rows = sorted({(seat.row_index + 1, seat.row_label)
                       for seat in in_area
                       if seat.row_label and not seat.label_override})
        first_col = 2 if rows else 1
        areas.append({
            'name': name,
            'columns': max(seat.column_index for seat in in_area) + first_col,
            'first_col': first_col,
            'rows': rows,
            'seats': [(seat, seat_status(seat, closed, held))
                      for seat in in_area],
        })
    return areas


def seats_left(screening):
    """How many seats nobody holds or has bought: one query, for a
    list of screenings at the till (4.14)."""
    return (
        screening.seats()
        .exclude(pk__in=screening.holds.live().values('seat'))
        .exclude(pk__in=screening.seat_bookings.live().values('seat'))
        .count()
    )


def seat_status(seat, closed_areas, held_seats):
    if seat.area in closed_areas:
        return 'outside section'
    if seat.pk in held_seats:
        return 'sold'
    return 'available'


def amend_booking(booking, choices, infants, session_key, user=None):
    """Change a pending booking's seats, ticket types or infants without
    starting again (4.8 step 11). In one transaction, seats no longer
    wanted are released, new ones held and kept ones given their new
    ticket type, so the customer never holds nothing or both. Each
    change restarts the timer, but never past 30 minutes from when the
    booking started. Raises BasketError, SeatsUnavailable or
    HoldTimeUsedUp, and leaves the booking as it was if it does."""
    check_basket(
        booking.screening.film,
        [ticket_type for _, ticket_type in choices], infants,
        max_tickets=get_settings().max_tickets_per_booking,
    )
    check_ticket_types(booking.screening, choices)
    now = timezone.now()
    cap = booking.created_at + timedelta(minutes=HOLD_CAP_MINUTES)
    if now >= cap:
        raise HoldTimeUsedUp()
    expires_at = min(
        now + timedelta(minutes=get_settings().seat_hold_minutes), cap
    )
    wanted = {seat.pk: ticket_type for seat, ticket_type in choices}

    with transaction.atomic():
        Booking.objects.select_for_update().get(pk=booking.pk)
        booking.holds.exclude(seat__in=list(wanted)).delete()
        # A hold of theirs that ran out is held again like a new seat,
        # in case someone else has it now.
        booking.holds.filter(expires_at__lte=now).delete()
        kept = list(booking.holds.all())
        for hold in kept:
            hold.ticket_type = wanted[hold.seat_id]
            hold.expires_at = expires_at
            hold.save(update_fields=['ticket_type', 'expires_at'])
        kept_seats = {hold.seat_id for hold in kept}
        added = [(seat, ticket_type) for seat, ticket_type in choices
                 if seat.pk not in kept_seats]
        if added:
            holds = hold_seats(booking.screening, added, session_key,
                               user=user, expires_at=expires_at)
            SeatHold.objects.filter(
                pk__in=[hold.pk for hold in holds]
            ).update(booking=booking)
        booking.infant_count = infants
        booking.seat_count = len(choices)
        booking.save(update_fields=['infant_count', 'seat_count'])
    return booking


def cancel_pending_booking(booking):
    """Let a pending booking's seats go at once rather than waiting for
    the holds to run out. Nothing was charged, so the booking is deleted
    and its holds and food with it. The food protects its booking, so
    it goes first (4.2, 4.8 step 6, 4.21)."""
    if booking.status != booking.Status.PENDING:
        raise ValueError('Only a pending booking can be let go like this.')
    with transaction.atomic():
        booking.order_items.all().delete()
        booking.delete()
