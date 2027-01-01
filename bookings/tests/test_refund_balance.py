from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from accounts.models import get_system_user
from bookings.balance import balance_prefetch, refund_balance
from bookings.models import Booking, Cancellation, Refund, SeatBooking
from bookings.tests.test_holds import make_screening
from concessions.models import OrderItem, Product
from membership.models import Voucher
from screenings.models import TicketType


class RefundBalanceTests(TestCase):
    """What is left to refund on a booking, worked out in one place from
    what was paid and the Refund rows, never stored (4.13, 4.32). The
    booking is £40: tickets of £10 and £20 and £10 of food, paid £25 by
    card and £15 by voucher."""

    def setUp(self):
        screening, seats = make_screening()
        screening.date_time = timezone.now() + timedelta(days=3)
        screening.save()
        voucher = Voucher.objects.create(
            initial_value_pence=1500, remaining_value_pence=0,
            source=Voucher.Source.BOOKING_CANCELLED,
        )
        self.booking = Booking.objects.create(
            screening=screening, status=Booking.Status.PAID,
            amount_charged_pence=2500, voucher_used=voucher,
            voucher_applied_pence=1500, stripe_payment_intent_id='pi_paid',
        )
        adult = TicketType.objects.get(name='Adult')
        self.ten, self.twenty = (
            SeatBooking.objects.create(
                booking=self.booking, screening=screening, seat=seat,
                ticket_type=adult, price_pence=price, vat_rate_percent=20)
            for seat, price in zip(seats, [1000, 2000])
        )
        self.food = OrderItem.objects.create(
            booking=self.booking, quantity=1, unit_price_pence=1000,
            vat_rate_percent=20, product=Product.objects.create(
                name='Platter', price_pence=1000,
                category=Product.Category.SNACK),
        )

    def refund(self, amount, pi='pi_paid', **fields):
        return Refund.objects.create(
            booking=self.booking, amount_pence=amount, reason='Test',
            stripe_payment_intent_id=pi, created_by=get_system_user(),
            **fields,
        )

    def test_nothing_refunded_leaves_everything(self):
        balance = refund_balance(self.booking)
        self.assertEqual((balance.card_paid, balance.voucher_paid),
                         (2500, 1500))
        self.assertEqual((balance.card_left, balance.voucher_left),
                         (2500, 1500))
        self.assertEqual(balance.left, 4000)

    def test_part_refunds_take_the_card_then_the_voucher(self):
        """£10 to the card, then £15 to the card and £5 to the voucher,
        leaves only £10 of the voucher."""
        self.refund(1000, seat_booking=self.ten)
        self.refund(1500, seat_booking=self.twenty)
        balance = refund_balance(self.booking)
        self.assertEqual(balance.card_refunded, 2500)
        self.assertEqual(balance.voucher_refunded, 500)
        self.assertEqual((balance.card_left, balance.voucher_left),
                         (0, 1000))
        self.assertEqual(balance.left, 1000)

    def test_a_line_the_voucher_covers_counts_against_the_voucher(self):
        """The platter was half on the card, the last ticket all on the
        voucher, and then nothing is left."""
        self.refund(2000, seat_booking=self.twenty)
        self.refund(500, order_item=self.food)
        self.refund(0, seat_booking=self.ten)
        balance = refund_balance(self.booking)
        self.assertEqual(balance.voucher_refunded, 500 + 1000)
        self.assertEqual(balance.left, 0)

    def test_a_failed_refund_still_counts(self):
        """It's retried with the same key, so the money is spoken for."""
        self.refund(1000, seat_booking=self.ten, status=Refund.Status.FAILED)
        self.assertEqual(refund_balance(self.booking).card_left, 1500)

    def test_a_refund_of_another_payment_doesnt_count(self):
        """A second payment is refunded against itself (4.32)."""
        self.refund(4000, pi='pi_second')
        self.assertEqual(refund_balance(self.booking).left, 4000)

    def test_the_split_takes_the_card_first(self):
        self.refund(1000, seat_booking=self.ten)
        balance = refund_balance(self.booking)
        self.assertEqual(balance.split(2000), (1500, 500))
        self.assertEqual(balance.split(500), (500, 0))

    def test_a_refunded_booking_has_nothing_left(self):
        """Its voucher share went back whole, which no Refund row
        records, so the status settles it."""
        self.booking.status = Booking.Status.REFUNDED
        self.booking.save()
        balance = refund_balance(self.booking)
        self.assertEqual((balance.card_left, balance.voucher_left), (0, 0))
        self.assertEqual(balance.card_paid, 2500)

    def test_a_cancellation_given_a_voucher_has_nothing_left(self):
        self.booking.status = Booking.Status.CANCELLED
        self.booking.save()
        Cancellation.objects.create(
            booking=self.booking, kind=Cancellation.Kind.CUSTOMER_REQUEST,
            status=Cancellation.Status.APPROVED,
            outcome=Cancellation.Outcome.VOUCHER)
        self.assertEqual(refund_balance(self.booking).left, 0)

    def test_a_cancelled_screening_waiting_for_a_choice_still_has_it(self):
        Cancellation.objects.create(
            booking=self.booking, kind=Cancellation.Kind.SCREENING_CANCELLED,
            status=Cancellation.Status.APPROVED)
        self.assertEqual(refund_balance(self.booking).left, 4000)

    def test_a_booking_marked_paid_by_hand_is_worth_its_seats(self):
        self.booking.amount_charged_pence = None
        self.booking.voucher_applied_pence = 0
        self.booking.save()
        balance = refund_balance(self.booking)
        self.assertEqual(balance.card_paid, 3000)
        self.assertEqual(balance.left, 3000)

    def test_prefetched_bookings_need_no_more_queries(self):
        """A page listing bookings prefetches once, not per booking."""
        self.refund(1000, seat_booking=self.ten)
        self.refund(500, order_item=self.food)
        booking = (Booking.objects.prefetch_related(*balance_prefetch())
                   .get(pk=self.booking.pk))
        with self.assertNumQueries(0):
            balance = refund_balance(booking)
        self.assertEqual(balance.left, 4000 - 1000 - 1000)
