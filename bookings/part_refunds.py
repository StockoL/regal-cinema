from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from screenings.templatetags.screenings_extras import pounds
from staff.audit import log_action
from staff.models import AuditLogEntry

from .models import Booking, Refund
from .services import card_refund_possible, queue_refund


class PartRefundNotAllowed(Exception):
    """The lines chosen can't be refunded: nothing was chosen, a line
    isn't on the booking or was refunded already, or the booking isn't
    one the site can refund."""


def card_left(booking):
    """What the card paid for a booking less what has gone back to it
    already. A failed refund still counts, since it's retried, not
    dropped (4.32)."""
    refunded = (booking.refunds
                .filter(stripe_payment_intent_id=booking
                        .stripe_payment_intent_id)
                .aggregate(total=Sum('amount_pence'))['total'] or 0)
    return (booking.amount_charged_pence or 0) - refunded


def refund_line(booking, staff, amount, reason, **line):
    """One line's Refund row. What the card doesn't cover still gets a
    row, of nothing, so the line is marked refunded either way."""
    if amount:
        return queue_refund(booking, booking.stripe_payment_intent_id,
                            amount, reason[:200], created_by=staff, **line)
    return Refund.objects.create(
        booking=booking, amount_pence=0, reason=reason[:200],
        stripe_payment_intent_id=booking.stripe_payment_intent_id,
        status=Refund.Status.SUCCEEDED, created_by=staff, **line,
    )


def refund_part(booking, staff, reason, tickets=(), food=()):
    """A Manager refunds single tickets or food lines of a paid booking,
    each at the price it sold for, back to the card (4.32). Before the
    screening a refunded ticket's seat goes back on sale; after it, the
    refund is goodwill and the seat stays sold. A food line goes whole,
    and its refund takes it off the service list. The view checks
    refund_booking."""
    reason = reason.strip()
    if not reason:
        raise ValueError('A part refund needs a reason.')
    if not tickets and not food:
        raise PartRefundNotAllowed('Choose something to refund.')
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        if (booking.status != Booking.Status.PAID
                or not card_refund_possible(booking)):
            raise PartRefundNotAllowed('This booking can’t be refunded '
                                       'here.')
        chosen = list(
            booking.seats.select_for_update(of=('self',))
            .filter(pk__in=[t.pk for t in tickets],
                    released_at__isnull=True, refunds__isnull=True)
            .select_related('seat')
        )
        items = list(
            booking.order_items.select_for_update(of=('self',))
            .filter(pk__in=[i.pk for i in food], refunds__isnull=True)
            .select_related('product')
        )
        if len(chosen) != len(tickets) or len(items) != len(food):
            raise PartRefundNotAllowed('Something chosen has been '
                                       'refunded already.')
        now = timezone.now()
        left = card_left(booking)
        for ticket in chosen:
            card = min(ticket.price_pence, left)
            left -= card
            refund_line(booking, staff, card, reason, seat_booking=ticket)
            if booking.screening.date_time > now:
                ticket.released_at = now
                ticket.save(update_fields=['released_at'])
        for item in items:
            card = min(item.charged_pence, left)
            left -= card
            refund_line(booking, staff, card, reason, order_item=item)
        lines = ', '.join([ticket.seat.label for ticket in chosen]
                          + [str(item) for item in items])
        total = (sum(ticket.price_pence for ticket in chosen)
                 + sum(item.charged_pence for item in items))
        log_action(staff, AuditLogEntry.Action.REFUND,
                   f'Refunded {lines} ({pounds(total)}): {reason}',
                   booking=booking, user=booking.user)
