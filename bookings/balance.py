from dataclasses import dataclass

from django.db.models import Q

from .models import Booking, Cancellation


@dataclass(frozen=True)
class RefundBalance:
    """What a booking was paid with and what has gone back, card and
    voucher apart, so no refund can ever return more than either paid
    (4.13, 4.32). The paid figures are the originals, never changed. A
    settled booking, refunded whole or given a voucher for what it was
    worth, has nothing left."""

    card_paid: int
    voucher_paid: int
    card_refunded: int
    voucher_refunded: int
    settled: bool = False

    @property
    def card_left(self):
        return 0 if self.settled else self.card_paid - self.card_refunded

    @property
    def voucher_left(self):
        if self.settled:
            return 0
        return self.voucher_paid - self.voucher_refunded

    @property
    def left(self):
        return self.card_left + self.voucher_left

    def split(self, amount):
        """How much of a refund goes to the card and how much back on
        the voucher: the card first, up to what it has left."""
        card = min(amount, self.card_left)
        return card, min(amount - card, self.voucher_left)


def line_value(refund, booking):
    """What the ticket or food line a part refund is for sold at."""
    if refund.seat_booking_id:
        return refund.seat_booking.price_pence
    refund.order_item.booking = booking
    return refund.order_item.charged_pence


def refund_balance(booking):
    """The one place that works out what is left to refund on a
    booking, from what was paid and its Refund rows, never a stored
    figure. Refunds of a second payment are that payment's, not the
    booking's. A failed refund still counts, since it's retried with the
    same key. A part refund names its line, and whatever of the line the
    card didn't cover went back on the voucher. A booking marked paid by
    hand is worth what its seats sold for.

    A whole-booking refund or voucher settles the booking: it's
    refunded, or a cancellation of it reached an outcome. Those read
    this before they pay, and afterwards nothing is left."""
    if booking.amount_charged_pence is None:
        card_paid = sum(booking.seats.values_list('price_pence', flat=True))
    else:
        card_paid = booking.amount_charged_pence
    refunds = list(
        booking.refunds
        .filter(Q(stripe_payment_intent_id=booking.stripe_payment_intent_id)
                | Q(seat_booking__isnull=False)
                | Q(order_item__isnull=False))
        .select_related('seat_booking', 'order_item')
    )
    card_refunded = sum(r.amount_pence for r in refunds)
    voucher_refunded = sum(
        line_value(r, booking) - r.amount_pence for r in refunds
        if r.seat_booking_id or r.order_item_id
    )
    settled = (booking.status == Booking.Status.REFUNDED
               or booking.cancellations
               .filter(status=Cancellation.Status.APPROVED)
               .exclude(outcome='').exists())
    return RefundBalance(
        card_paid=card_paid,
        voucher_paid=booking.voucher_applied_pence,
        card_refunded=card_refunded,
        voucher_refunded=voucher_refunded,
        settled=settled,
    )
