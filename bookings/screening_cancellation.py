"""Cancelling a whole screening: every booking against it cancelled,
its seats released, and the customer's money owed back (architecture
4.11; journey 16)."""

import logging
from dataclasses import dataclass, field
from datetime import timedelta

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from concessions.services import cancel_started_food
from membership.models import Voucher
from screenings.models import Screening
from staff.audit import log_action
from staff.models import AuditLogEntry

from .balance import refund_balance
from .emails import (
    queue_cancellation_approved,
    queue_cancellation_refunded,
    queue_email,
)
from .models import Booking, Cancellation, OutboundEmail, SeatHold
from .services import (
    CardRefundNotPossible,
    card_refund_possible,
    refund_whats_left,
    release_seats,
)

logger = logging.getLogger(__name__)

# How long a customer has to choose before they're refunded (4.11).
CHOICE_DAYS = 7

# The bookings a cancelled screening owes something to.
STILL_SOLD = [Booking.Status.PAID, Booking.Status.CANCELLATION_REQUESTED]


class ChoiceMade(Exception):
    """The customer has already chosen, or this isn't a cancelled
    screening's record to choose on."""


class ScreeningAlreadyStarted(Exception):
    """A screening that has started can't be cancelled: its customers
    are in the room, and anything owed is a goodwill refund."""


@dataclass
class CancelSummary:
    """What a run did: the bookings it cancelled, and those it couldn't,
    which running it again will pick up."""

    cancelled: list = field(default_factory=list)
    failed: list = field(default_factory=list)


def cancel_screening(screening, staff, reason, site=''):
    """Cancel a screening and every booking still sold for it. The
    screening is hidden and stops holding its screen, held seats are let
    go, and each booking is cancelled in its own transaction, so one
    failure doesn't stop the rest. Running it again only picks up what's
    left. site is the address the emails' links start with. The view
    checks cancel_screening (4.11)."""
    reason = reason.strip()
    if not reason:
        raise ValueError('Cancelling a screening needs a reason.')
    with transaction.atomic():
        screening = Screening.objects.select_for_update().get(
            pk=screening.pk)
        if not screening.is_cancelled:
            if screening.date_time <= timezone.now():
                raise ScreeningAlreadyStarted()
            screening.cancelled_at = timezone.now()
            screening.save(update_fields=['cancelled_at'])
            when = timezone.localtime(screening.date_time)
            log_action(staff, AuditLogEntry.Action.SCREENING_CANCELLED,
                       f'Cancelled {screening.film} on '
                       f'{when:%d %b %Y at %H:%M}: {reason}')
        # A payment still on its way finds its holds gone, and the
        # automatic refund for lost seats takes over (4.13).
        SeatHold.objects.filter(screening=screening).delete()
    summary = CancelSummary()
    for booking in screening.bookings.filter(status__in=STILL_SOLD):
        try:
            if cancel_one_booking(booking, staff, reason, site):
                summary.cancelled.append(booking)
        except Exception:
            logger.exception('Cancelling booking %s failed', booking.pk)
            summary.failed.append(booking)
    return summary


def cancel_one_booking(booking, staff, reason, site=''):
    """Cancel one booking of a cancelled screening: seats released, a
    Cancellation waiting for the customer's choice of refund or voucher,
    a log entry and an email to the customer. A request the customer
    was waiting on is closed. Returns False if another run got there
    first."""
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        if booking.status not in STILL_SOLD:
            return False
        booking.cancellations.filter(
            status=Cancellation.Status.REQUESTED,
        ).update(status=Cancellation.Status.APPROVED, decided_by=staff,
                 decided_at=timezone.now(),
                 decision_note='The screening was cancelled.')
        cancel_started_food(booking, staff, reason)
        release_seats(booking)
        booking.status = Booking.Status.CANCELLED
        booking.save(update_fields=['status'])
        cancellation = Cancellation.objects.create(
            booking=booking, kind=Cancellation.Kind.SCREENING_CANCELLED,
            reason=reason, status=Cancellation.Status.APPROVED,
            decided_by=staff, decided_at=timezone.now(),
        )
        log_action(staff, AuditLogEntry.Action.SCREENING_CANCELLED,
                   f'Screening cancelled: {reason}', booking=booking)
        queue_screening_cancelled(cancellation, site)
    return True


def open_choice(cancellation):
    """Lock a cancelled screening's record and its booking while the
    customer's choice is made, so it's only ever made once. Raises
    ChoiceMade if it has been."""
    cancellation = Cancellation.objects.select_for_update().get(
        pk=cancellation.pk)
    if (cancellation.kind != Cancellation.Kind.SCREENING_CANCELLED
            or cancellation.outcome):
        raise ChoiceMade()
    cancellation.booking = Booking.objects.select_for_update().get(
        pk=cancellation.booking_id)
    return cancellation


def choose_refund(cancellation):
    """Refund everything left of a cancelled screening's booking after
    any part refund: the card's share to the card, and a voucher's share
    back on the voucher, or a new one if it has expired (4.11, 4.13,
    4.32). Raises CardRefundNotPossible, changing nothing, for a card
    paid at the venue, which staff refund at the terminal."""
    with transaction.atomic():
        cancellation = open_choice(cancellation)
        booking = cancellation.booking
        if not card_refund_possible(booking):
            raise CardRefundNotPossible()
        # Before the booking is settled, while the balance is still open.
        paid_from, voucher = refund_whats_left(booking,
                                               'Screening cancelled')
        cancellation.outcome = Cancellation.Outcome.REFUND
        cancellation.save(update_fields=['outcome'])
        booking.status = Booking.Status.REFUNDED
        booking.save(update_fields=['status'])
        queue_cancellation_refunded(cancellation, voucher, paid_from)
    return cancellation


def choose_voucher(cancellation):
    """Give a voucher for everything left of a cancelled screening's
    booking, card and voucher together, with no fee (4.11, 4.32)."""
    with transaction.atomic():
        cancellation = open_choice(cancellation)
        booking = cancellation.booking
        value = refund_balance(booking).left
        voucher = Voucher.objects.create(
            initial_value_pence=value, remaining_value_pence=value,
            source=Voucher.Source.SCREENING_CANCELLED, source_booking=booking,
        )
        cancellation.outcome = Cancellation.Outcome.VOUCHER
        cancellation.save(update_fields=['outcome'])
        queue_cancellation_approved(cancellation, voucher)
    return cancellation


def waiting_choice(booking):
    """A cancelled screening's record still waiting for this booking's
    customer to choose, or None. A booking with nothing paid, or nothing
    left after a part refund, has nothing to choose. Reads prefetched
    cancellations where there are some, and only works out the balance
    for a booking that has one waiting."""
    waiting = next((c for c in booking.cancellations.all()
                    if c.kind == Cancellation.Kind.SCREENING_CANCELLED
                    and not c.outcome), None)
    if waiting is None or not refund_balance(booking).left:
        return None
    return waiting


def choice_deadline(cancellation):
    """When the refund is made if the customer hasn't chosen."""
    return cancellation.decided_at + timedelta(days=CHOICE_DAYS)


def queue_screening_cancelled(cancellation, site):
    """Tell the customer their screening is cancelled, what is left of
    what they paid after any part refund (4.32), and how to choose a
    refund or a voucher (4.11). A walk-up sale has
    nobody to tell."""
    booking = cancellation.booking
    if booking.user is None:
        return None
    link = site.rstrip('/') + reverse('bookings:screening_cancelled_choice',
                                      args=[booking.reference])
    balance = refund_balance(booking)
    return queue_email(
        OutboundEmail.Kind.SCREENING_CANCELLED, booking.user.email,
        'screening_cancelled', {
            'booking': booking, 'value_pence': balance.left,
            'part_refunded': balance.any_refunded,
            'refund_here': card_refund_possible(booking), 'link': link,
            'deadline': choice_deadline(cancellation),
        },
        booking=booking,
    )


def refund_unchosen():
    """Refund every cancelled screening's booking whose customer hasn't
    chosen within CHOICE_DAYS, which makes the refund the default
    (4.11). A card paid at the venue is left for staff. Safe to run
    twice: a choice is only ever made once. Returns how many were
    refunded."""
    waiting = Cancellation.objects.filter(
        kind=Cancellation.Kind.SCREENING_CANCELLED, outcome='',
        decided_at__lte=timezone.now() - timedelta(days=CHOICE_DAYS),
    ).select_related('booking')
    refunded = 0
    for cancellation in waiting:
        if not refund_balance(cancellation.booking).left:
            continue
        try:
            choose_refund(cancellation)
        except (ChoiceMade, CardRefundNotPossible):
            continue
        refunded += 1
    return refunded
