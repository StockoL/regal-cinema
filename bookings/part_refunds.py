from django.db import transaction
from django.utils import timezone

from screenings.templatetags.screenings_extras import pounds
from staff.audit import log_action
from staff.models import AuditLogEntry

from .balance import refund_balance
from .emails import queue_part_refunded
from .models import Booking, Refund
from .services import (
    card_refund_possible,
    give_voucher_share_back,
    queue_refund,
)


class PartRefundNotAllowed(Exception):
    """The lines chosen can't be refunded: nothing was chosen, a line
    isn't on the booking or was refunded already, or the booking isn't
    one the site can refund."""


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


def nothing_left(booking):
    """Whether every ticket and food line of a booking has been
    refunded, which is when the booking itself is (4.32)."""
    return not (booking.seats.filter(refunds__isnull=True).exists()
                or booking.order_items.filter(refunds__isnull=True).exists())


def refund_part(booking, staff, reason, tickets=(), food=()):
    """A Manager refunds single tickets or food lines of a paid booking,
    each at the price it sold for (4.32): back to the card while it has
    anything left, then back on the voucher, never more than either
    paid, as refund_balance works it out. Before the screening a
    refunded ticket's seat goes back on sale; after it, the refund is
    goodwill and the seat stays sold. A food line goes whole, and its
    refund takes it off the service list. Once every ticket and food
    line has been refunded the booking is refunded; a free ticket still
    on it keeps it standing, whatever the money. The view checks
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
            .select_related('seat', 'ticket_type')
        )
        items = list(
            booking.order_items.select_for_update(of=('self',))
            .filter(pk__in=[i.pk for i in food], refunds__isnull=True)
            .select_related('product')
        )
        if len(chosen) != len(tickets) or len(items) != len(food):
            raise PartRefundNotAllowed('Something chosen has been '
                                       'refunded already.')
        lines = ([(t.seat.label, t.price_pence, {'seat_booking': t})
                  for t in chosen]
                 + [(str(i), i.charged_pence, {'order_item': i})
                    for i in items])
        balance = refund_balance(booking)
        total = sum(value for _, value, _ in lines)
        if total > balance.left:
            raise PartRefundNotAllowed('That is more than is left to '
                                       'refund on this booking.')
        card_total, voucher_total = balance.split(total)
        card_left = card_total
        for _, value, line in lines:
            card = min(value, card_left)
            card_left -= card
            refund_line(booking, staff, card, reason, **line)
        now = timezone.now()
        if booking.screening.date_time > now:
            for ticket in chosen:
                ticket.released_at = now
                ticket.save(update_fields=['released_at'])
        voucher = give_voucher_share_back(booking, voucher_total)
        where = [f'{pounds(card_total)} to the card'] if card_total else []
        if voucher:
            where.append(f'{pounds(voucher_total)} back on voucher '
                         f'{voucher.code}')
        names = ', '.join(name for name, _, _ in lines)
        finished = nothing_left(booking)
        if finished:
            booking.status = Booking.Status.REFUNDED
            booking.save(update_fields=['status'])
        log_action(staff, AuditLogEntry.Action.REFUND,
                   f'Refunded {names} ({pounds(total)}, '
                   f'{" and ".join(where) or "nothing was paid"}): '
                   f'{reason}'
                   + ('. Nothing is left on the booking, so it is '
                      'refunded.' if finished else ''),
                   booking=booking, user=booking.user)
        queue_part_refunded(booking, chosen, items, card_total, voucher,
                            voucher_total if voucher else 0, finished)
