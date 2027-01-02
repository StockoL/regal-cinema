from dataclasses import dataclass

from django.db.models import Prefetch

from .models import Booking, Cancellation, Refund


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

    @property
    def any_refunded(self):
        """Whether part of the booking has gone back already."""
        return bool(self.card_refunded or self.voucher_refunded)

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


def balance_prefetch(path='', seats=True):
    """What a list of bookings prefetches so refund_balance makes no
    queries of its own for each one. path leads to the booking, such as
    'booking__' from a Cancellation. seats=False for a page that
    prefetches the seats its own way."""
    lookups = [
        Prefetch(f'{path}refunds', queryset=Refund.objects.select_related(
            'seat_booking', 'order_item')),
        f'{path}cancellations',
    ]
    return lookups + [f'{path}seats'] if seats else lookups


def prefetched(booking, name):
    """A booking's related rows, from a prefetch if there was one."""
    cache = getattr(booking, '_prefetched_objects_cache', {})
    if name in cache:
        return list(cache[name])
    related = getattr(booking, name).all()
    if name == 'refunds':
        related = related.select_related('seat_booking', 'order_item')
    return list(related)


def refunded_total(booking):
    """What went back on a refunded booking, card and voucher together,
    for the customer's booking card (4.13, 4.32). The card's share is
    its Refund rows. Every way a booking ends up refunded gives the
    voucher's share back whole, but only a confirmed booking took it:
    a late payment's voucher was reserved at Pay and never used."""
    voucher = booking.voucher_applied_pence if booking.paid_at else 0
    return refund_balance(booking).card_refunded + voucher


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
    this before they pay, and afterwards nothing is left.

    It reads rows prefetched with balance_prefetch where they are, so a
    page listing bookings doesn't query again for each."""
    if booking.amount_charged_pence is None:
        card_paid = sum(sold.price_pence
                        for sold in prefetched(booking, 'seats'))
    else:
        card_paid = booking.amount_charged_pence
    refunds = [
        r for r in prefetched(booking, 'refunds')
        if r.stripe_payment_intent_id == booking.stripe_payment_intent_id
        or r.seat_booking_id or r.order_item_id
    ]
    card_refunded = sum(r.amount_pence for r in refunds)
    voucher_refunded = sum(
        line_value(r, booking) - r.amount_pence for r in refunds
        if r.seat_booking_id or r.order_item_id
    )
    settled = (booking.status == Booking.Status.REFUNDED
               or any(c.status == Cancellation.Status.APPROVED and c.outcome
                      for c in prefetched(booking, 'cancellations')))
    return RefundBalance(
        card_paid=card_paid,
        voucher_paid=booking.voucher_applied_pence,
        card_refunded=card_refunded,
        voucher_refunded=voucher_refunded,
        settled=settled,
    )
