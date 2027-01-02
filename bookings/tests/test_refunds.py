from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from accounts.models import get_system_user
from bookings.models import Booking, Refund, SeatBooking
from bookings.services import send_refund
from bookings.tests.test_holds import make_screening
from concessions.models import OrderItem, Product
from payments.fake import FakeProvider
from screenings.models import TicketType


class RefundModelTests(TestCase):
    """One row per refund, kept even when it fails (architecture 4.2)."""

    def setUp(self):
        screening, seats = make_screening()
        self.booking = Booking.objects.create(
            screening=screening, stripe_payment_intent_id='pi_first',
        )
        self.ticket = SeatBooking.objects.create(
            booking=self.booking, screening=screening, seat=seats[0],
            ticket_type=TicketType.objects.get(name='Adult'),
            price_pence=950, vat_rate_percent=20,
        )
        self.food = OrderItem.objects.create(
            booking=self.booking, quantity=1, unit_price_pence=300,
            vat_rate_percent=20, product=Product.objects.create(
                name='Cola', price_pence=300,
                category=Product.Category.DRINK),
        )

    def refund(self, **fields):
        return Refund.objects.create(
            booking=self.booking, amount_pence=950,
            reason='Paid after the seats were sold',
            stripe_payment_intent_id='pi_second',
            created_by=get_system_user(), **fields,
        )

    def test_a_new_refund_is_pending_until_the_provider_answers(self):
        refund = self.refund()
        self.assertEqual(refund.status, Refund.Status.PENDING)
        self.assertIsNone(refund.stripe_refund_id)
        self.assertEqual(refund.error, '')
        self.assertIsNotNone(refund.created_at)

    def test_a_booking_with_a_refund_cant_be_deleted(self):
        """4.21: financial records are protected."""
        self.refund()
        with self.assertRaises(ProtectedError):
            self.booking.delete()

    def test_a_refund_goes_back_to_its_own_payment(self):
        """A duplicate payment is refunded against itself, not the
        payment that paid for the booking (4.32)."""
        FakeProvider.reset()
        refund = self.refund()
        send_refund(refund.pk)
        refund.refresh_from_db()
        self.assertEqual(
            FakeProvider.refunds[refund.stripe_refund_id]['payment_intent_id'],
            'pi_second',
        )

    def test_a_ticket_can_only_be_refunded_once(self):
        """4.2: a part refund names its line, and the database refuses
        a second refund of it."""
        self.refund(seat_booking=self.ticket)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.refund(seat_booking=self.ticket)

    def test_a_food_line_can_only_be_refunded_once(self):
        self.refund(order_item=self.food)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.refund(order_item=self.food)

    def test_a_failed_refund_of_a_line_can_be_made_again(self):
        self.refund(seat_booking=self.ticket, status=Refund.Status.FAILED)
        self.refund(order_item=self.food, status=Refund.Status.FAILED)
        self.refund(seat_booking=self.ticket)
        self.refund(order_item=self.food)
        self.assertEqual(self.booking.refunds.count(), 4)

    def test_a_refunded_line_cant_be_deleted(self):
        """4.21: the refund keeps its ticket and food line."""
        self.refund(seat_booking=self.ticket)
        self.refund(order_item=self.food)
        with self.assertRaises(ProtectedError):
            self.ticket.delete()
        with self.assertRaises(ProtectedError):
            self.food.delete()
