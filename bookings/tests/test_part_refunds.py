from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.utils import timezone

from bookings.balance import refund_balance
from bookings.models import Booking, Refund, SeatBooking
from bookings.part_refunds import PartRefundNotAllowed, refund_part
from bookings.tests.test_holds import make_screening
from concessions.models import OrderItem, Product
from membership.models import Voucher
from payments.fake import FakeProvider
from screenings.models import TicketType
from staff.models import AuditLogEntry


class PartRefundCase(TestCase):
    """A paid booking of two £9.50 tickets, three days away, and a
    Manager to refund part of it (architecture 4.32)."""

    def setUp(self):
        FakeProvider.reset()
        self.screening, seats = make_screening()
        self.screening.date_time = timezone.now() + timedelta(days=3)
        self.screening.save()
        self.staff = get_user_model().objects.create_user(
            'manager@example.com', 'a-long-pw-1', is_staff=True)
        self.staff.groups.add(Group.objects.get(name='Manager'))
        self.customer = get_user_model().objects.create_user(
            'a@example.com', 'a-long-pw-1')
        self.booking = Booking.objects.create(
            screening=self.screening, user=self.customer,
            status=Booking.Status.PAID, amount_charged_pence=1900,
            stripe_payment_intent_id='pi_paid',
        )
        adult = TicketType.objects.get(name='Adult')
        self.tickets = [
            SeatBooking.objects.create(
                booking=self.booking, screening=self.screening, seat=seat,
                ticket_type=adult, price_pence=950, vat_rate_percent=20)
            for seat in seats
        ]

    def add_food(self, quantity=2, unit_price=300):
        """A food line on the booking, with the card charge raised to
        cover it."""
        self.booking.amount_charged_pence += quantity * unit_price
        self.booking.save()
        return OrderItem.objects.create(
            booking=self.booking, quantity=quantity,
            unit_price_pence=unit_price, vat_rate_percent=20,
            product=Product.objects.create(
                name=f'Cola {quantity}', price_pence=unit_price,
                category=Product.Category.DRINK),
        )

    def refund(self, tickets=(), reason='Seat was broken', food=()):
        return refund_part(self.booking, self.staff, reason,
                           tickets=tickets, food=food)


class RefundTicketTests(PartRefundCase):

    def test_a_ticket_is_refunded_to_the_card(self):
        self.refund([self.tickets[0]])
        refund = Refund.objects.get()
        self.assertEqual(refund.seat_booking, self.tickets[0])
        self.assertEqual(refund.amount_pence, 950)
        self.assertEqual(refund.stripe_payment_intent_id, 'pi_paid')
        self.assertEqual(refund.created_by, self.staff)
        self.assertEqual(refund.status, Refund.Status.PENDING)

    def test_the_refund_is_sent_once_saved(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.refund([self.tickets[0]])
        self.assertEqual(Refund.objects.get().status,
                         Refund.Status.SUCCEEDED)

    def test_a_refunded_seat_goes_back_on_sale_before_the_screening(self):
        self.refund([self.tickets[0]])
        self.tickets[0].refresh_from_db()
        self.tickets[1].refresh_from_db()
        self.assertIsNotNone(self.tickets[0].released_at)
        self.assertIsNone(self.tickets[1].released_at)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PAID)

    def test_after_the_screening_the_seat_stays_sold(self):
        """A refund after the showing is goodwill: the seat was used."""
        self.screening.date_time = timezone.now() - timedelta(hours=3)
        self.screening.save()
        self.refund([self.tickets[0]])
        self.tickets[0].refresh_from_db()
        self.assertIsNone(self.tickets[0].released_at)
        self.assertEqual(Refund.objects.get().amount_pence, 950)

    def test_several_tickets_at_once(self):
        self.refund(self.tickets)
        self.assertEqual(
            sorted(Refund.objects.values_list('seat_booking', flat=True)),
            sorted(t.pk for t in self.tickets))

    def test_the_refund_is_logged_with_its_reason(self):
        self.refund([self.tickets[0]])
        entry = AuditLogEntry.objects.get(
            action_type=AuditLogEntry.Action.REFUND)
        self.assertEqual(entry.actor, self.staff)
        self.assertEqual(entry.related_booking, self.booking)
        self.assertIn(self.tickets[0].seat.label, entry.reason)
        self.assertIn('£9.50', entry.reason)
        self.assertIn('Seat was broken', entry.reason)

    def test_a_reason_is_needed(self):
        with self.assertRaises(ValueError):
            self.refund([self.tickets[0]], reason='  ')
        self.assertFalse(Refund.objects.exists())

    def test_something_must_be_chosen(self):
        with self.assertRaises(PartRefundNotAllowed):
            self.refund([])

    def test_a_ticket_cant_be_refunded_twice(self):
        self.refund([self.tickets[0]])
        with self.assertRaises(PartRefundNotAllowed):
            self.refund([self.tickets[0]])
        self.assertEqual(Refund.objects.count(), 1)

    def test_a_ticket_from_another_booking_is_refused(self):
        other = Booking.objects.create(
            screening=self.screening, status=Booking.Status.PAID,
            amount_charged_pence=950, stripe_payment_intent_id='pi_other')
        with self.assertRaises(PartRefundNotAllowed):
            refund_part(other, self.staff, 'Wrong', tickets=[self.tickets[0]])

    def test_a_box_office_booking_is_refunded_at_the_terminal(self):
        self.booking.payment_method = Booking.PaymentMethod.CARD_IN_PERSON
        self.booking.stripe_payment_intent_id = ''
        self.booking.save()
        with self.assertRaises(PartRefundNotAllowed):
            self.refund([self.tickets[0]])

    def test_only_a_paid_booking_can_be_refunded(self):
        self.booking.status = Booking.Status.CANCELLED
        self.booking.save()
        with self.assertRaises(PartRefundNotAllowed):
            self.refund([self.tickets[0]])
        self.assertFalse(Refund.objects.exists())


class RefundFoodTests(PartRefundCase):

    def test_a_food_line_is_refunded_whole(self):
        cola = self.add_food(quantity=2, unit_price=300)
        self.refund(food=[cola])
        refund = Refund.objects.get()
        self.assertEqual(refund.order_item, cola)
        self.assertIsNone(refund.seat_booking)
        self.assertEqual(refund.amount_pence, 600)

    def test_tickets_and_food_together(self):
        cola = self.add_food()
        self.refund([self.tickets[0]], food=[cola])
        self.assertEqual(Refund.objects.count(), 2)
        entry = AuditLogEntry.objects.get(
            action_type=AuditLogEntry.Action.REFUND)
        self.assertIn(self.tickets[0].seat.label, entry.reason)
        self.assertIn(str(cola), entry.reason)
        self.assertIn('£15.50', entry.reason)

    def test_the_seats_stay_sold_when_only_food_goes(self):
        cola = self.add_food()
        self.refund(food=[cola])
        self.assertFalse(SeatBooking.objects.filter(
            released_at__isnull=False).exists())

    def test_a_food_line_cant_be_refunded_twice(self):
        cola = self.add_food()
        self.refund(food=[cola])
        with self.assertRaises(PartRefundNotAllowed):
            self.refund(food=[cola])
        self.assertEqual(Refund.objects.count(), 1)

    def test_food_from_another_booking_is_refused(self):
        cola = self.add_food()
        other = Booking.objects.create(
            screening=self.screening, status=Booking.Status.PAID,
            amount_charged_pence=950, stripe_payment_intent_id='pi_other')
        with self.assertRaises(PartRefundNotAllowed):
            refund_part(other, self.staff, 'Wrong', food=[cola])


class VoucherRemainderTests(PartRefundCase):
    """The booking was paid £9.50 by card and £9.50 by voucher, so once
    the card has nothing left, the rest goes back on the voucher (4.13,
    4.32)."""

    def setUp(self):
        super().setUp()
        self.voucher = Voucher.objects.create(
            initial_value_pence=950, remaining_value_pence=0,
            source=Voucher.Source.BOOKING_CANCELLED,
        )
        self.booking.amount_charged_pence = 950
        self.booking.voucher_used = self.voucher
        self.booking.voucher_applied_pence = 950
        self.booking.save()

    def test_the_first_ticket_goes_to_the_card(self):
        self.refund([self.tickets[0]])
        self.assertEqual(Refund.objects.get().amount_pence, 950)
        self.voucher.refresh_from_db()
        self.assertEqual(self.voucher.remaining_value_pence, 0)

    def test_the_second_goes_back_on_the_voucher(self):
        self.refund([self.tickets[0]])
        self.refund([self.tickets[1]])
        second = Refund.objects.get(seat_booking=self.tickets[1])
        self.assertEqual(second.amount_pence, 0)
        self.assertEqual(second.status, Refund.Status.SUCCEEDED)
        self.voucher.refresh_from_db()
        self.assertEqual(self.voucher.remaining_value_pence, 950)

    def test_both_at_once_split_between_card_and_voucher(self):
        self.refund(self.tickets)
        self.assertEqual(
            sum(Refund.objects.values_list('amount_pence', flat=True)), 950)
        self.voucher.refresh_from_db()
        self.assertEqual(self.voucher.remaining_value_pence, 950)
        self.assertEqual(refund_balance(self.booking).left, 0)

    def test_an_expired_voucher_is_replaced(self):
        self.voucher.expires_at = timezone.now() - timedelta(days=1)
        self.voucher.save()
        self.refund(self.tickets)
        self.voucher.refresh_from_db()
        self.assertEqual(self.voucher.remaining_value_pence, 0)
        new = Voucher.objects.get(source_booking=self.booking)
        self.assertEqual(new.remaining_value_pence, 950)

    def test_the_log_says_where_the_money_went(self):
        self.refund(self.tickets)
        entry = AuditLogEntry.objects.get(
            action_type=AuditLogEntry.Action.REFUND)
        self.assertIn('£9.50 to the card', entry.reason)
        self.assertIn(f'£9.50 back on voucher {self.voucher.code}',
                      entry.reason)

    def test_nothing_goes_back_beyond_what_was_paid(self):
        """A line worth more than is left is refused, not rounded down,
        so the card and voucher can never be overpaid."""
        self.booking.voucher_applied_pence = 500
        self.booking.save()
        with self.assertRaises(PartRefundNotAllowed):
            self.refund(self.tickets)
        self.assertFalse(Refund.objects.exists())
        self.voucher.refresh_from_db()
        self.assertEqual(self.voucher.remaining_value_pence, 0)
