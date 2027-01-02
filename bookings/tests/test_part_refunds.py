from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.balance import refund_balance
from bookings.models import (
    Booking,
    Cancellation,
    OutboundEmail,
    Refund,
    SeatBooking,
)
from bookings.part_refunds import PartRefundNotAllowed, refund_part
from bookings.reconcile import retry_refunds
from bookings.screening_cancellation import (
    cancel_screening,
    choose_refund,
    choose_voucher,
    refund_unchosen,
    waiting_choice,
)
from bookings.services import (
    approve_cancellation,
    refund_cancellation,
    request_cancellation,
    retry_refund,
)
from bookings.tests.test_holds import make_screening
from bookings.tests.test_views import text_of
from concessions.models import OrderItem, Product, StockMovement
from concessions.services import (
    OrderStatusRefused,
    expected_on_shelf,
    service_list,
    service_list_version,
    set_order_item_status,
    with_stock,
)
from membership.models import Voucher
from payments.fake import FakeProvider
from screenings.models import Screening, TicketType
from staff.models import AuditLogEntry
from venue.models import VenueSettings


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


class RefundedWhenNothingIsLeftTests(PartRefundCase):
    """A booking counts as refunded once every ticket and food line has
    been, not when the money runs out: a free ticket still stands
    (4.32)."""

    def status(self):
        self.booking.refresh_from_db()
        return self.booking.status

    def test_one_ticket_of_two_leaves_the_booking_paid(self):
        self.refund([self.tickets[0]])
        self.assertEqual(self.status(), Booking.Status.PAID)

    def test_the_last_ticket_refunds_the_booking(self):
        self.refund([self.tickets[0]])
        self.refund([self.tickets[1]])
        self.assertEqual(self.status(), Booking.Status.REFUNDED)

    def test_food_still_on_it_keeps_the_booking_paid(self):
        cola = self.add_food()
        self.refund(self.tickets)
        self.assertEqual(self.status(), Booking.Status.PAID)
        self.refund(food=[cola])
        self.assertEqual(self.status(), Booking.Status.REFUNDED)

    def test_after_the_screening_it_counts_too(self):
        self.screening.date_time = timezone.now() - timedelta(hours=3)
        self.screening.save()
        self.refund(self.tickets)
        self.assertEqual(self.status(), Booking.Status.REFUNDED)
        self.assertFalse(SeatBooking.objects.filter(
            released_at__isnull=False).exists())

    def test_the_log_says_the_booking_is_refunded(self):
        self.refund(self.tickets)
        entry = AuditLogEntry.objects.get(
            action_type=AuditLogEntry.Action.REFUND)
        self.assertIn('Nothing is left on the booking', entry.reason)

    def test_its_food_leaves_the_service_list(self):
        self.booking.food_fulfilment = Booking.FoodFulfilment.SEAT
        self.booking.save()
        cola = self.add_food()
        self.assertEqual(len(service_list(self.screening)[0]), 1)
        self.refund(self.tickets, food=[cola])
        self.assertEqual(service_list(self.screening), ([], []))

    def test_a_refunded_booking_cant_be_refunded_again(self):
        self.refund(self.tickets)
        with self.assertRaises(PartRefundNotAllowed):
            self.refund([self.tickets[0]])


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


class WholeRefundAfterPartTests(PartRefundCase):
    """Whatever ends a booking later, a customer's cancellation or a
    cancelled screening, pays back only what the part refund left, card
    and voucher apart (4.11, 4.13, 4.22, 4.32). The booking was £9.50
    by card and £9.50 by voucher, and the first ticket's refund took
    all the card."""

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
        self.refund([self.tickets[0]])

    def card_refunds(self):
        return list(Refund.objects.filter(seat_booking__isnull=True)
                    .values_list('amount_pence', flat=True))

    def voucher_left(self):
        self.voucher.refresh_from_db()
        return self.voucher.remaining_value_pence

    def screening_cancelled(self):
        cancel_screening(self.screening, self.staff, 'Projector fault')
        return Cancellation.objects.get(
            kind=Cancellation.Kind.SCREENING_CANCELLED)

    def test_a_customer_cancellation_gives_a_voucher_for_what_is_left(self):
        approve_cancellation(request_cancellation(self.booking),
                             self.staff, 'Agreed')
        issued = Voucher.objects.get(source_booking=self.booking)
        self.assertEqual(issued.initial_value_pence, 950)

    def test_the_cancellation_fee_comes_off_what_is_left(self):
        VenueSettings.objects.update(cancellation_fee_pence=150)
        approve_cancellation(request_cancellation(self.booking),
                             self.staff, 'Agreed')
        issued = Voucher.objects.get(source_booking=self.booking)
        self.assertEqual(issued.initial_value_pence, 800)

    def test_a_manager_refund_sends_nothing_more_to_the_card(self):
        refund_cancellation(request_cancellation(self.booking),
                            self.staff, 'Agreed')
        self.assertEqual(self.card_refunds(), [])
        self.assertEqual(self.voucher_left(), 950)

    def test_a_cancelled_screening_refund_pays_only_what_is_left(self):
        choose_refund(self.screening_cancelled())
        self.assertEqual(self.card_refunds(), [])
        self.assertEqual(self.voucher_left(), 950)
        self.assertEqual(refund_balance(self.booking).left, 0)

    def test_a_cancelled_screening_voucher_is_for_what_is_left(self):
        choose_voucher(self.screening_cancelled())
        issued = Voucher.objects.get(
            source=Voucher.Source.SCREENING_CANCELLED)
        self.assertEqual(issued.initial_value_pence, 950)

    def test_the_automatic_refund_pays_only_what_is_left(self):
        cancellation = self.screening_cancelled()
        Cancellation.objects.filter(pk=cancellation.pk).update(
            decided_at=timezone.now() - timedelta(days=8))
        self.assertEqual(refund_unchosen(), 1)
        self.assertEqual(self.card_refunds(), [])
        self.assertEqual(self.voucher_left(), 950)

    def test_nothing_left_means_nothing_to_choose(self):
        self.refund([self.tickets[1]])
        self.booking.refresh_from_db()
        cancel_screening(self.screening, self.staff, 'Projector fault')
        self.assertIsNone(waiting_choice(self.booking))
        self.assertEqual(refund_unchosen(), 0)

    def test_the_refund_email_says_only_the_voucher_gets_money(self):
        choose_refund(self.screening_cancelled())
        email = OutboundEmail.objects.filter(
            kind=OutboundEmail.Kind.REFUND_ISSUED).latest('pk')
        for body in (email.text_body, email.html_body):
            self.assertNotIn('to the card you paid with', body)
            self.assertIn('£9.50 you paid by voucher has gone back', body)
            self.assertIn('Part of this booking was refunded earlier',
                          body)


class WholeCardRefundAfterPartTests(PartRefundCase):
    """Paid £19 by card, £9.50 of it refunded already: a whole refund
    later sends the other £9.50, not £19."""

    def setUp(self):
        super().setUp()
        self.refund([self.tickets[0]])

    def test_a_manager_refund_sends_the_rest(self):
        refund_cancellation(request_cancellation(self.booking),
                            self.staff, 'Agreed')
        whole = Refund.objects.get(seat_booking__isnull=True)
        self.assertEqual(whole.amount_pence, 950)

    def test_a_cancelled_screening_refund_sends_the_rest(self):
        cancel_screening(self.screening, self.staff, 'Projector fault')
        choose_refund(Cancellation.objects.get())
        whole = Refund.objects.get(seat_booking__isnull=True)
        self.assertEqual(whole.amount_pence, 950)

    def test_the_refund_email_says_what_goes_to_the_card(self):
        refund_cancellation(request_cancellation(self.booking),
                            self.staff, 'Agreed')
        email = OutboundEmail.objects.filter(
            kind=OutboundEmail.Kind.REFUND_ISSUED).latest('pk')
        for body in (email.text_body, email.html_body):
            self.assertIn('refunding £9.50 to the card', body)
            self.assertNotIn('£19.00', body)
            self.assertIn('Part of this booking was refunded earlier',
                          body)


class CancellationPreviewAfterPartTests(PartRefundCase):
    """What a customer's cancellation would pay back, as the customer
    and staff see it before it's decided, is what the part refund left
    (4.22, 4.32). £9.50 by card and £9.50 by voucher, and the first
    ticket's refund took all the card."""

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
        self.refund([self.tickets[0]])

    def test_the_customer_is_offered_a_voucher_for_what_is_left(self):
        self.client.force_login(self.customer)
        text = text_of(self.client.get(reverse(
            'bookings:cancellation_request', args=[self.booking.reference],
        )).content.decode())
        self.assertIn('a voucher for £9.50', text)
        # The receipt above it keeps what was first paid.
        self.assertIn('Total paid £19.00', text)

    def test_staff_see_what_approving_or_refunding_would_pay(self):
        request_cancellation(self.booking)
        self.client.force_login(self.staff)
        text = text_of(self.client.get(reverse(
            'bookings_staff:cancellation_list')).content.decode())
        self.assertIn('If approved: voucher for £9.50', text)
        self.assertIn('If refunded: £9.50 back on their voucher', text)
        self.assertNotIn('back to the card', text)


class ScreeningCancelledAmountsAfterPartTests(PartRefundCase):
    """A cancelled screening's email, choice page and messages offer
    what the part refund left (4.11, 4.32). £9.50 by card and £9.50 by
    voucher, and the first ticket's refund took all the card."""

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
        self.refund([self.tickets[0]])
        cancel_screening(self.screening, self.staff, 'Projector fault',
                         site='https://regal.example.com/')
        self.url = reverse('bookings:screening_cancelled_choice',
                           args=[self.booking.reference])
        self.client.force_login(self.customer)

    def test_the_email_offers_the_rest(self):
        email = OutboundEmail.objects.get(
            kind=OutboundEmail.Kind.SCREENING_CANCELLED)
        self.assertIn('the rest of what you paid back, £9.50',
                      email.text_body)
        self.assertIn('the rest of what you paid back, £9.50',
                      email.html_body)

    def test_the_choice_page_offers_the_rest(self):
        text = text_of(self.client.get(self.url).content.decode())
        self.assertIn('the rest of what you paid back, £9.50', text)
        self.assertIn('£9.50 goes back on your voucher', text)
        self.assertNotIn('to the card you paid with and', text)
        self.assertIn('Refund £9.50', text)

    def test_the_refund_message_says_what_went_back(self):
        response = self.client.post(self.url, {'choice': 'refund'},
                                    follow=True)
        self.assertIn('Your refund of £9.50',
                      text_of(response.content.decode()))

    def test_the_staff_summary_shows_the_rest_went_on_the_voucher(self):
        """The part refund's card row isn't the cancellation's refund."""
        self.client.post(self.url, {'choice': 'refund'})
        self.client.force_login(self.staff)
        text = text_of(self.client.get(reverse(
            'bookings_staff:screening_cancelled', args=[self.screening.pk],
        )).content.decode())
        self.assertIn('Put back on their voucher.', text)
        self.assertNotIn('back to the card', text)


class FreeTicketFoodRefundedTests(PartRefundCase):
    """A member's free ticket and £6 of food, the food refunded: nothing
    is left to pay back, but the seat is still theirs, so the booking
    stands (4.32)."""

    def setUp(self):
        super().setUp()
        self.tickets[1].delete()
        self.ticket = self.tickets[0]
        self.ticket.price_pence = 0
        self.ticket.save()
        self.booking.amount_charged_pence = 0
        self.booking.save()
        self.cola = self.add_food(quantity=2, unit_price=300)
        self.refund(food=[self.cola])

    def test_the_booking_and_its_seat_stand(self):
        self.booking.refresh_from_db()
        self.ticket.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PAID)
        self.assertIsNone(self.ticket.released_at)
        self.assertEqual(refund_balance(self.booking).left, 0)

    def test_a_cancelled_screening_has_nothing_more_to_pay(self):
        cancel_screening(self.screening, self.staff, 'Projector fault',
                         site='https://regal.example.com/')
        self.booking.refresh_from_db()
        self.assertIsNone(waiting_choice(self.booking))
        email = OutboundEmail.objects.get(
            kind=OutboundEmail.Kind.SCREENING_CANCELLED)
        self.assertIn('nothing more to refund', email.text_body)
        self.client.force_login(self.staff)
        text = text_of(self.client.get(reverse(
            'bookings_staff:screening_cancelled', args=[self.screening.pk],
        )).content.decode())
        self.assertIn('Already refunded in full', text)


class RefundedFoodLineTests(PartRefundCase):
    """A food line refunded on its own, while the booking stands: it
    leaves the service list, and if it was never delivered, its stock
    goes back on the shelf. A delivered one was eaten, so it still
    counts as gone (4.3, 4.32)."""

    def setUp(self):
        super().setUp()
        self.booking.food_fulfilment = Booking.FoodFulfilment.SEAT
        self.booking.save()
        self.cola = self.add_food(quantity=2, unit_price=300)
        self.crisps = self.add_food(quantity=1, unit_price=200)
        for item in (self.cola, self.crisps):
            StockMovement.objects.create(
                product=item.product, quantity=10,
                reason=StockMovement.Reason.RESTOCK, created_by=self.staff)

    def available(self, item):
        return with_stock(Product.objects.filter(
            pk=item.product_id)).get().available

    def test_the_line_leaves_the_service_list(self):
        self.refund(food=[self.cola])
        seats, _ = service_list(self.screening)
        self.assertEqual([i.pk for i in seats[0].order_items.all()],
                         [self.crisps.pk])

    def test_with_all_its_food_refunded_the_booking_leaves_the_list(self):
        self.refund(food=[self.cola, self.crisps])
        self.assertEqual(service_list(self.screening), ([], []))
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PAID)

    def test_the_list_notices_the_change(self):
        before = service_list_version(self.screening.pk)
        self.refund(food=[self.cola])
        self.assertNotEqual(service_list_version(self.screening.pk), before)

    def test_a_refunded_line_cant_be_moved_on(self):
        self.refund(food=[self.cola])
        with self.assertRaises(OrderStatusRefused):
            set_order_item_status(self.cola, OrderItem.Status.DELIVERED,
                                  self.staff)

    def test_undelivered_food_goes_back_on_sale(self):
        self.assertEqual(self.available(self.cola), 8)
        self.refund(food=[self.cola])
        self.assertEqual(self.available(self.cola), 10)

    def test_delivered_food_stays_gone(self):
        OrderItem.objects.filter(pk=self.cola.pk).update(
            status=OrderItem.Status.DELIVERED)
        self.refund(food=[self.cola])
        self.assertEqual(self.available(self.cola), 8)
        self.assertEqual(expected_on_shelf(self.cola.product), 8)

    def test_after_the_screening_undelivered_refunded_food_is_on_the_shelf(
            self):
        self.refund(food=[self.cola])
        Screening.objects.filter(pk=self.screening.pk).update(
            date_time=timezone.now() - timedelta(hours=4),
            ends_at=timezone.now() - timedelta(hours=2))
        self.assertEqual(expected_on_shelf(self.cola.product), 10)
        self.assertEqual(expected_on_shelf(self.crisps.product), 9)

    def test_staff_are_told_why_a_refunded_line_wont_move(self):
        self.refund(food=[self.cola])
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse('concessions_staff:set_item_status',
                    args=[self.screening.pk, self.cola.pk]),
            {'status': OrderItem.Status.DELIVERED}, follow=True)
        self.assertIn(f'2 × Cola 2 on {self.booking.reference} has been '
                      'refunded, so it is off the list.',
                      text_of(response.content.decode()))


class HalfByVoucherCase(PartRefundCase):
    """As VoucherRemainderTests: £9.50 by card and £9.50 by voucher."""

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


class RepeatedPartRefundTests(HalfByVoucherCase):
    """The same form sent twice, by a double click or the back button,
    pays out once (4.32)."""

    def test_sending_the_same_refund_again_pays_nothing_more(self):
        self.refund(self.tickets)
        with self.assertRaises(PartRefundNotAllowed):
            self.refund(self.tickets)
        self.assertEqual(Refund.objects.count(), 2)
        self.voucher.refresh_from_db()
        self.assertEqual(self.voucher.remaining_value_pence, 950)
        self.assertEqual(AuditLogEntry.objects.filter(
            action_type=AuditLogEntry.Action.REFUND).count(), 1)

    def test_after_the_screening_a_repeat_pays_nothing_more(self):
        """The seat stays sold after the showing, so only the refund
        itself marks the ticket as done."""
        self.screening.date_time = timezone.now() - timedelta(hours=3)
        self.screening.save()
        self.refund([self.tickets[0]])
        with self.assertRaises(PartRefundNotAllowed):
            self.refund([self.tickets[0]])
        self.assertEqual(Refund.objects.count(), 1)
        self.assertEqual(refund_balance(self.booking).left, 950)

    def test_a_repeat_with_a_new_line_refunds_neither(self):
        """One refunded line in the choice refuses the whole choice, so
        the new line isn't refunded on its own without staff seeing."""
        self.refund([self.tickets[1]])
        with self.assertRaises(PartRefundNotAllowed):
            self.refund(self.tickets)
        self.assertFalse(self.tickets[0].refunds.exists())
        self.assertEqual(refund_balance(self.booking).left, 950)


class FailedPartRefundTests(HalfByVoucherCase):
    """Stripe refuses a part refund. The line stays refunded and the
    refund is sent again with the same key, never as a second refund
    (4.13, 4.32)."""

    def setUp(self):
        super().setUp()
        FakeProvider.fail_refunds = True
        with self.captureOnCommitCallbacks(execute=True):
            self.refund([self.tickets[0]])
        self.failed = Refund.objects.get()

    def test_the_refund_is_marked_failed(self):
        self.assertEqual(self.failed.status, Refund.Status.FAILED)
        self.assertEqual(FakeProvider.refunds, {})

    def test_the_line_still_counts_as_refunded(self):
        self.tickets[0].refresh_from_db()
        self.assertIsNotNone(self.tickets[0].released_at)
        self.assertEqual(refund_balance(self.booking).card_left, 0)

    def test_the_line_cant_be_refunded_a_second_way(self):
        with self.assertRaises(PartRefundNotAllowed):
            self.refund([self.tickets[0]])
        self.assertEqual(Refund.objects.count(), 1)

    def test_the_next_ticket_goes_on_the_voucher_not_the_card(self):
        """The failed refund is still owed to the card, so the card has
        nothing more to give."""
        self.refund([self.tickets[1]])
        self.assertEqual(
            Refund.objects.get(seat_booking=self.tickets[1]).amount_pence, 0)
        self.voucher.refresh_from_db()
        self.assertEqual(self.voucher.remaining_value_pence, 950)

    def test_a_retry_pays_once_under_the_same_key(self):
        FakeProvider.fail_refunds = False
        retry_refund(self.failed, self.staff)
        retry_refund(self.failed, self.staff)
        self.failed.refresh_from_db()
        self.assertEqual(self.failed.status, Refund.Status.SUCCEEDED)
        self.assertEqual(list(FakeProvider.refunds.values()), [
            {'payment_intent_id': 'pi_paid', 'amount_pence': 950}])
        self.assertEqual(FakeProvider.by_key[f'refund-{self.failed.pk}'],
                         self.failed.stripe_refund_id)

    def test_the_scheduled_retry_sends_it(self):
        FakeProvider.fail_refunds = False
        self.assertEqual(retry_refunds(), {'retried': 1, 'succeeded': 1})
        self.assertEqual(retry_refunds(), {'retried': 0, 'succeeded': 0})
        self.assertEqual(len(FakeProvider.refunds), 1)


class PartRefundEmailTests(HalfByVoucherCase):
    """The customer is told what was refunded and where the money went,
    through the outbox like every booking email (4.2, 4.32)."""

    def email(self):
        return OutboundEmail.objects.get(
            kind=OutboundEmail.Kind.REFUND_ISSUED)

    def test_the_customer_is_emailed(self):
        self.refund([self.tickets[0]])
        email = self.email()
        self.assertEqual(email.recipient, 'a@example.com')
        self.assertEqual(email.booking, self.booking)
        self.assertIn(self.booking.reference, email.subject)

    def test_it_names_what_was_refunded_at_its_price(self):
        self.refund([self.tickets[0]])
        self.assertIn(f'{self.tickets[0].seat.label}, Adult: £9.50',
                      self.email().text_body)

    def test_it_says_what_goes_to_the_card(self):
        self.refund([self.tickets[0]])
        body = self.email().text_body
        self.assertIn("We're refunding £9.50 to the card you paid with.",
                      body)
        self.assertNotIn(self.voucher.code, body)

    def test_it_gives_the_voucher_a_remainder_went_back_on(self):
        self.refund([self.tickets[0]])
        self.refund([self.tickets[1]])
        body = OutboundEmail.objects.latest('pk').text_body
        self.assertIn('£9.50 has gone back on your voucher', body)
        self.assertIn(self.voucher.code, body)
        self.assertNotIn('to the card', body)

    def test_the_html_part_says_the_same(self):
        self.refund(self.tickets)
        html = self.email().html_body
        self.assertIn('£9.50 to the card', html)
        self.assertIn(self.voucher.code, html)

    def test_a_free_line_has_nothing_to_pay_back(self):
        food = self.add_food(1, 0)
        self.refund(food=[food])
        self.assertIn('There was nothing to pay for these, so nothing '
                      'goes back.', self.email().text_body)

    def test_the_rest_of_the_booking_stands(self):
        self.refund([self.tickets[0]])
        body = self.email().text_body
        self.assertIn('The rest of your booking stands.', body)

    def test_the_last_line_says_the_booking_is_refunded(self):
        self.refund(self.tickets)
        body = self.email().text_body
        self.assertIn('That was everything on the booking, so it is now '
                      'refunded.', body)
        self.assertNotIn('The rest of your booking stands.', body)

    def test_the_staff_reason_stays_in_the_log(self):
        self.refund([self.tickets[0]], reason='Regular complainer')
        self.assertNotIn('Regular complainer', self.email().text_body)
        self.assertNotIn('Regular complainer', self.email().html_body)

    def test_a_booking_without_an_account_gets_no_email(self):
        self.booking.user = None
        self.booking.save()
        self.refund([self.tickets[0]])
        self.assertFalse(OutboundEmail.objects.exists())


class RefundedLinesOnMyBookingsTests(PartRefundCase):
    """My bookings marks each ticket or food line refunded on its own, in
    words, and keeps the total first paid, as the receipt does (4.32)."""

    url = reverse('bookings:booking_list')

    def setUp(self):
        super().setUp()
        self.cola = self.add_food()
        self.client.force_login(self.customer)

    def page(self):
        return text_of(self.client.get(self.url).content.decode())

    def test_a_refunded_ticket_is_marked(self):
        self.refund([self.tickets[0]])
        text = self.page()
        self.assertIn(f'{self.tickets[0].seat.label}, Adult. Refunded',
                      text)
        self.assertNotIn(f'{self.tickets[1].seat.label}, Adult. Refunded',
                         text)

    def test_a_refunded_food_line_is_marked(self):
        self.refund(food=[self.cola])
        self.assertIn('Cola 2. Refunded', self.page())

    def test_nothing_is_marked_before_a_refund(self):
        self.assertNotIn('Refunded', self.page())

    def test_the_total_first_paid_stays(self):
        self.refund([self.tickets[0]])
        self.assertIn('Total paid £25.00', self.page())

    def test_refunds_make_no_more_queries(self):
        self.client.get(self.url)
        with self.assertNumQueries(12):
            self.client.get(self.url)
        self.refund([self.tickets[0]], food=[self.cola])
        with self.assertNumQueries(12):
            self.client.get(self.url)


class TotalRefundedTests(HalfByVoucherCase):
    """A refunded booking on My bookings gives everything that went back,
    the card's share and the voucher's, as refund_balance has it
    (4.13, 4.32)."""

    url = reverse('bookings:booking_list')

    def setUp(self):
        super().setUp()
        self.client.force_login(self.customer)
        self.booking.paid_at = timezone.now()
        self.booking.save()

    def page(self):
        return text_of(self.client.get(self.url).content.decode())

    def test_a_whole_refund_counts_the_voucher_too(self):
        refund_cancellation(request_cancellation(self.booking),
                            self.staff, 'Agreed')
        self.assertIn('Total refunded £19.00', self.page())

    def test_refunding_every_line_counts_the_voucher_too(self):
        self.refund([self.tickets[0]])
        self.refund([self.tickets[1]])
        self.assertIn('Total refunded £19.00', self.page())

    def test_a_late_payment_never_took_the_voucher(self):
        """The seats went before the payment arrived, so the voucher
        reserved at Pay was never taken and only the card goes back."""
        self.booking.status = Booking.Status.REFUNDED
        self.booking.paid_at = None
        self.booking.save()
        Refund.objects.create(
            booking=self.booking, amount_pence=950, reason='Late',
            stripe_payment_intent_id='pi_paid', created_by=self.staff)
        self.assertIn('Total refunded £9.50', self.page())


class GuestListRefundedFoodTests(PartRefundCase):
    """The guest list, on screen and as a file, marks a food line
    refunded on its own, so the door doesn't hand it over (4.32)."""

    def setUp(self):
        super().setUp()
        self.cola = self.add_food()
        self.booking.food_fulfilment = Booking.FoodFulfilment.BAR
        self.booking.save()
        self.client.force_login(self.staff)

    def test_the_list_marks_it(self):
        url = reverse('bookings_staff:guest_list', args=[self.screening.pk])
        self.assertNotIn('Refunded', text_of(
            self.client.get(url).content.decode()))
        self.refund(food=[self.cola])
        self.assertIn('Cola 2. Refunded',
                      text_of(self.client.get(url).content.decode()))

    def test_the_file_marks_it(self):
        url = reverse('bookings_staff:guest_list_download',
                      args=[self.screening.pk])
        self.refund(food=[self.cola])
        self.assertIn('2 × Cola 2. Refunded',
                      self.client.get(url).content.decode())

    def test_more_food_makes_no_more_queries(self):
        """The food's refunds take one query, however many lines."""
        url = reverse('bookings_staff:guest_list', args=[self.screening.pk])
        self.refund(food=[self.cola])
        self.client.get(url)
        with self.assertNumQueries(11):
            self.client.get(url)
        self.add_food(3)
        with self.assertNumQueries(11):
            self.client.get(url)
