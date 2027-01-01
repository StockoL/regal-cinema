"""Cancelling a whole screening: every booking against it cancelled,
its seats released, and the customer's money owed back (architecture
4.11; journey 16)."""

import logging
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone

from concessions.services import cancel_started_food
from screenings.models import Screening
from staff.audit import log_action
from staff.models import AuditLogEntry

from .models import Booking, Cancellation, SeatHold
from .services import release_seats

logger = logging.getLogger(__name__)

# The bookings a cancelled screening owes something to.
STILL_SOLD = [Booking.Status.PAID, Booking.Status.CANCELLATION_REQUESTED]


class ScreeningAlreadyStarted(Exception):
    """A screening that has started can't be cancelled: its customers
    are in the room, and anything owed is a goodwill refund."""


@dataclass
class CancelSummary:
    """What a run did: the bookings it cancelled, and those it couldn't,
    which running it again will pick up."""

    cancelled: list = field(default_factory=list)
    failed: list = field(default_factory=list)


def cancel_screening(screening, staff, reason):
    """Cancel a screening and every booking still sold for it. The
    screening is hidden and stops holding its screen, held seats are let
    go, and each booking is cancelled in its own transaction, so one
    failure doesn't stop the rest. Running it again only picks up what's
    left. The view checks cancel_screening (4.11)."""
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
            if cancel_one_booking(booking, staff, reason):
                summary.cancelled.append(booking)
        except Exception:
            logger.exception('Cancelling booking %s failed', booking.pk)
            summary.failed.append(booking)
    return summary


def cancel_one_booking(booking, staff, reason):
    """Cancel one booking of a cancelled screening: seats released, a
    Cancellation waiting for the customer's choice of refund or voucher,
    and a log entry. A request the customer was waiting on is closed.
    Returns False if another run got there first."""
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
        Cancellation.objects.create(
            booking=booking, kind=Cancellation.Kind.SCREENING_CANCELLED,
            reason=reason, status=Cancellation.Status.APPROVED,
            decided_by=staff, decided_at=timezone.now(),
        )
        log_action(staff, AuditLogEntry.Action.SCREENING_CANCELLED,
                   f'Screening cancelled: {reason}', booking=booking)
    return True
