import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.models import (
    Booking,
    Cancellation,
    OutboundEmail,
    Refund,
    SeatBooking,
)
from bookings.services import (
    CancellationNotAllowed,
    CardRefundNotPossible,
    approve_cancellation,
    cancellation_state,
    decline_cancellation,
    refund_cancellation,
    request_cancellation,
)
from bookings.tests.test_holds import make_screening
from concessions.models import OrderItem, Product
from concessions.services import StartedFoodNeedsNote
from membership.models import Voucher
from screenings.models import TicketType
from staff.models import AuditLogEntry
from venue.models import VenueSettings


class CancellationModelTests(TestCase):
    """One row for each cancellation, whoever started it (architecture
    4.2)."""

    def setUp(self):
        screening, _ = make_screening()
        self.booking = Booking.objects.create(screening=screening)

    def cancellation(self, **fields):
        return Cancellation.objects.create(
            booking=self.booking, kind=Cancellation.Kind.CUSTOMER_REQUEST,
            **fields,
        )

    def test_a_new_request_waits_for_a_decision(self):
        cancellation = self.cancellation(reason='Wrong night')
        self.assertEqual(cancellation.status, Cancellation.Status.REQUESTED)
        self.assertEqual((cancellation.outcome, cancellation.fee_pence,
                          cancellation.decision_note), ('', 0, ''))
        self.assertIsNone(cancellation.decided_by)
        self.assertIsNone(cancellation.decided_at)
        self.assertIsNotNone(cancellation.requested_at)

    def test_a_booking_with_a_cancellation_cant_be_deleted(self):
        """4.21: it's part of the booking's record."""
        self.cancellation()
        with self.assertRaises(ProtectedError):
            self.booking.delete()

    def test_the_record_stays_if_the_staff_account_goes(self):
        staff = get_user_model().objects.create_user(
            'staff@example.com', 'a-long-pw-1'
        )
        cancellation = self.cancellation(decided_by=staff)
        staff.delete()
        cancellation.refresh_from_db()
        self.assertIsNone(cancellation.decided_by)


class RequestCancellationTests(TestCase):
    """A customer asking to cancel from My bookings (journey 7;
    architecture 4.22)."""

    def setUp(self):
        self.screening, _ = make_screening()
        self.booking = Booking.objects.create(
            screening=self.screening, status=Booking.Status.PAID,
        )

    def starts_in(self, hours):
        self.screening.date_time = timezone.now() + timedelta(hours=hours)
        self.screening.save()

    def test_outside_the_cutoff_the_request_is_recorded(self):
        """Journey 7, "Request outside cutoff"."""
        self.starts_in(48)
        self.assertEqual(cancellation_state(self.booking), 'open')
        request_cancellation(self.booking, reason='Wrong night')
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status,
                         Booking.Status.CANCELLATION_REQUESTED)
        cancellation = self.booking.cancellations.get()
        self.assertEqual(
            (cancellation.kind, cancellation.status, cancellation.reason),
            (Cancellation.Kind.CUSTOMER_REQUEST,
             Cancellation.Status.REQUESTED, 'Wrong night'),
        )

    def test_inside_the_cutoff_its_a_phone_call(self):
        """Journey 7, "Inside cutoff": the venue's default is 24 hours."""
        self.starts_in(23)
        self.assertEqual(cancellation_state(self.booking), 'phone')
        with self.assertRaises(CancellationNotAllowed):
            request_cancellation(self.booking)
        self.assertFalse(self.booking.cancellations.exists())

    def test_the_cutoff_is_the_venues_to_set(self):
        VenueSettings.objects.update(cancellation_cutoff_hours=48)
        self.starts_in(30)
        self.assertEqual(cancellation_state(self.booking), 'phone')

    def test_a_past_booking_offers_nothing(self):
        """Journey 7, "Past or cancelled"."""
        self.starts_in(-2)
        self.assertIsNone(cancellation_state(self.booking))
        with self.assertRaises(CancellationNotAllowed):
            request_cancellation(self.booking)

    def test_a_booking_not_paid_for_offers_nothing(self):
        self.starts_in(48)
        for status in (Booking.Status.PENDING, Booking.Status.CANCELLED,
                       Booking.Status.REFUNDED,
                       Booking.Status.CANCELLATION_REQUESTED):
            with self.subTest(status=status):
                self.booking.status = status
                self.assertIsNone(cancellation_state(self.booking))

    def test_asking_twice_records_one_request(self):
        self.starts_in(48)
        request_cancellation(self.booking)
        with self.assertRaises(CancellationNotAllowed):
            request_cancellation(self.booking)
        self.assertEqual(self.booking.cancellations.count(), 1)


class CancellationPageTests(TestCase):
    """The page a customer reaches from My bookings (journey 7;
    wireframe 18)."""

    def setUp(self):
        self.screening, _ = make_screening()
        self.starts_in(48)
        self.user = get_user_model().objects.create_user(
            'customer@example.com', 'a-long-pw-1'
        )
        self.booking = Booking.objects.create(
            screening=self.screening, user=self.user,
            status=Booking.Status.PAID, amount_charged_pence=1850,
        )
        self.client.force_login(self.user)
        self.url = reverse('bookings:cancellation_request',
                           args=[self.booking.reference])

    def starts_in(self, hours):
        self.screening.date_time = timezone.now() + timedelta(hours=hours)
        self.screening.save()

    def test_the_address_is_under_my_bookings(self):
        self.assertEqual(
            self.url, f'/account/bookings/{self.booking.reference}/cancel/'
        )

    def test_it_says_what_happens_next(self):
        VenueSettings.objects.update(cancellation_fee_pence=300)
        response = self.client.get(self.url)
        for words in ('What happens next', 'a voucher for £15.50',
                      'Cancellation fee: £3.00', 'Send request',
                      'Keep my booking', self.booking.reference):
            with self.subTest(words=words):
                self.assertContains(response, words)

    def test_sending_it_records_the_request(self):
        response = self.client.post(self.url, {'reason': 'Wrong night'},
                                    follow=True)
        self.assertRedirects(response, reverse('bookings:booking_list'))
        self.assertContains(response, 'Staff will confirm')
        cancellation = self.booking.cancellations.get()
        self.assertEqual(cancellation.reason, 'Wrong night')

    def test_inside_the_cutoff_it_gives_the_box_office(self):
        """Journey 7, "Inside cutoff"."""
        VenueSettings.objects.update(opening_hours='Daily from 11am')
        self.starts_in(5)
        response = self.client.get(self.url)
        self.assertContains(response, '01632 960 123')
        self.assertContains(response, 'Daily from 11am')
        self.assertNotContains(response, 'Send request')
        self.client.post(self.url)
        self.assertFalse(self.booking.cancellations.exists())

    def test_the_headings_go_down_a_level_at_a_time(self):
        """Screen readers move by heading, and a skipped level reads as a
        missing part (4.17)."""
        page = self.client.get(self.url).content.decode()
        self.assertEqual(re.findall(r'<h(\d)', page)[:3], ['1', '2', '3'])

    def test_a_past_booking_has_no_cancellation_page(self):
        """Journey 7, "Past or cancelled"."""
        self.starts_in(-2)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_someone_elses_booking_is_not_found(self):
        self.client.force_login(get_user_model().objects.create_user(
            'other@example.com', 'a-long-pw-1'
        ))
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_a_visitor_is_asked_to_log_in(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)


class DeclineCancellationTests(TestCase):
    """Staff turning a request down (journey 7, "Request declined";
    architecture 4.22)."""

    def setUp(self):
        self.screening, _ = make_screening()
        self.screening.date_time = timezone.now() + timedelta(days=3)
        self.screening.save()
        self.customer = get_user_model().objects.create_user(
            'customer@example.com', 'a-long-pw-1'
        )
        self.staff = get_user_model().objects.create_user(
            'staff@example.com', 'a-long-pw-1', is_staff=True,
        )
        self.booking = Booking.objects.create(
            screening=self.screening, user=self.customer,
            status=Booking.Status.PAID,
        )
        self.request = request_cancellation(self.booking, 'Wrong night')

    def decline(self, note='Nearly sold out, so the seats would go empty'):
        with self.captureOnCommitCallbacks(execute=True):
            return decline_cancellation(self.request, self.staff, note)

    def test_the_booking_goes_back_to_paid(self):
        self.decline()
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PAID)
        self.request.refresh_from_db()
        self.assertEqual(
            (self.request.status, self.request.decided_by,
             self.request.decision_note),
            (Cancellation.Status.DECLINED, self.staff,
             'Nearly sold out, so the seats would go empty'),
        )
        self.assertIsNotNone(self.request.decided_at)

    def test_the_decision_is_logged_with_the_staff_member(self):
        self.decline()
        entry = AuditLogEntry.objects.get()
        self.assertEqual(
            (entry.actor, entry.action_type, entry.related_booking,
             entry.reason),
            (self.staff, AuditLogEntry.Action.CANCELLATION_DECLINED,
             self.booking, 'Nearly sold out, so the seats would go empty'),
        )

    def test_the_customer_is_told_with_the_note(self):
        self.decline()
        sent, = mail.outbox
        self.assertEqual(sent.to, ['customer@example.com'])
        self.assertIn('Nearly sold out', sent.body)
        self.assertIn(self.booking.reference, sent.body)
        self.assertEqual(self.booking.emails.get().kind,
                         OutboundEmail.Kind.CANCELLATION_DECLINED)

    def test_a_note_is_needed_to_decline(self):
        with self.assertRaises(ValueError):
            self.decline(note='  ')
        self.request.refresh_from_db()
        self.assertEqual(self.request.status, Cancellation.Status.REQUESTED)
        self.assertFalse(AuditLogEntry.objects.exists())

    def test_a_decided_request_cant_be_declined_again(self):
        self.decline()
        with self.assertRaises(CancellationNotAllowed):
            self.decline()
        self.assertEqual(AuditLogEntry.objects.count(), 1)

    def test_the_customer_can_ask_again_afterwards(self):
        self.decline()
        self.booking.refresh_from_db()
        self.assertEqual(cancellation_state(self.booking), 'open')


class ApproveCancellationTests(TestCase):
    """Staff agreeing to a request: a voucher for the booking's value
    less the venue's fee, and the seats back on sale (journey 7, "Staff
    decision"; architecture 4.22)."""

    def setUp(self):
        self.screening, (self.seat, _) = make_screening()
        self.screening.date_time = timezone.now() + timedelta(days=3)
        self.screening.save()
        self.customer = get_user_model().objects.create_user(
            'customer@example.com', 'a-long-pw-1'
        )
        self.staff = get_user_model().objects.create_user(
            'staff@example.com', 'a-long-pw-1', is_staff=True,
        )
        self.booking = Booking.objects.create(
            screening=self.screening, user=self.customer,
            status=Booking.Status.PAID, amount_charged_pence=1850,
        )
        self.sold = SeatBooking.objects.create(
            booking=self.booking, screening=self.screening, seat=self.seat,
            ticket_type=TicketType.objects.get(name='Adult'),
            price_pence=1850, vat_rate_percent=20,
        )
        self.request = request_cancellation(self.booking, 'Wrong night')

    def approve(self, note='Plenty of time to resell'):
        with self.captureOnCommitCallbacks(execute=True):
            return approve_cancellation(self.request, self.staff, note)

    def test_a_voucher_is_issued_for_the_value_less_the_fee(self):
        VenueSettings.objects.update(cancellation_fee_pence=300)
        self.approve()
        voucher = Voucher.objects.get()
        self.assertEqual(
            (voucher.initial_value_pence, voucher.remaining_value_pence,
             voucher.source, voucher.source_booking, voucher.is_active),
            (1550, 1550, Voucher.Source.BOOKING_CANCELLED, self.booking,
             True),
        )
        self.request.refresh_from_db()
        self.assertEqual(
            (self.request.status, self.request.outcome,
             self.request.fee_pence, self.request.decided_by),
            (Cancellation.Status.APPROVED, Cancellation.Outcome.VOUCHER,
             300, self.staff),
        )

    def test_the_seats_go_back_on_sale_at_once(self):
        self.approve()
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)
        self.sold.refresh_from_db()
        self.assertIsNotNone(self.sold.released_at)

    def test_it_is_logged_with_the_voucher(self):
        self.approve()
        entry = AuditLogEntry.objects.get()
        self.assertEqual(
            (entry.actor, entry.action_type, entry.related_booking,
             entry.related_voucher, entry.reason),
            (self.staff, AuditLogEntry.Action.BOOKING_CANCELLED,
             self.booking, Voucher.objects.get(),
             'Plenty of time to resell'),
        )

    def test_the_customer_is_emailed_the_voucher_code(self):
        self.approve()
        sent, = mail.outbox
        self.assertEqual(sent.to, ['customer@example.com'])
        self.assertIn(Voucher.objects.get().code, sent.body)
        self.assertIn('£18.50', sent.body)
        self.assertEqual(self.booking.emails.get().kind,
                         OutboundEmail.Kind.CANCELLATION)

    def test_without_an_amount_charged_the_seat_prices_are_its_value(self):
        """A booking marked paid by hand in the admin."""
        Booking.objects.filter(pk=self.booking.pk).update(
            amount_charged_pence=None
        )
        self.approve()
        self.assertEqual(Voucher.objects.get().initial_value_pence, 1850)

    def test_a_note_is_needed_to_approve(self):
        with self.assertRaises(ValueError):
            self.approve(note='')
        self.assertFalse(Voucher.objects.exists())

    def test_a_decided_request_cant_be_approved(self):
        self.approve()
        with self.assertRaises(CancellationNotAllowed):
            self.approve()
        self.assertEqual(Voucher.objects.count(), 1)


class ApproveWithFoodTests(ApproveCancellationTests):
    """Food goes with the seats, but food the venue has started on,
    preparing or delivered, needs a Manager's note (4.3, 4.22)."""

    def setUp(self):
        super().setUp()
        cola = Product.objects.create(name='Cola', price_pence=300,
                                      category='drink')
        self.item = OrderItem.objects.create(
            booking=self.booking, product=cola, quantity=2,
            unit_price_pence=300, vat_rate_percent=20,
        )

    def start(self, status=OrderItem.Status.PREPARING):
        OrderItem.objects.filter(pk=self.item.pk).update(status=status)

    def make_manager(self):
        self.staff.groups.add(Group.objects.get(name='Manager'))
        self.staff = get_user_model().objects.get(pk=self.staff.pk)

    def approve_with_food(self, food_note):
        with self.captureOnCommitCallbacks(execute=True):
            return approve_cancellation(self.request, self.staff,
                                        'Plenty of time to resell',
                                        food_note=food_note)

    def assert_nothing_changed(self):
        self.assertFalse(Voucher.objects.exists())
        self.request.refresh_from_db()
        self.assertEqual(self.request.status, Cancellation.Status.REQUESTED)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status,
                         Booking.Status.CANCELLATION_REQUESTED)

    def test_food_not_yet_started_goes_with_the_seats(self):
        self.approve()
        self.assertTrue(Voucher.objects.exists())

    def test_started_food_is_refused_without_the_permission(self):
        for status in (OrderItem.Status.PREPARING,
                       OrderItem.Status.DELIVERED):
            with self.subTest(status=status):
                self.start(status)
                with self.assertRaises(StartedFoodNeedsNote):
                    self.approve_with_food('Made already, written off')
                self.assert_nothing_changed()

    def test_started_food_needs_the_note_as_well(self):
        self.make_manager()
        self.start()
        with self.assertRaises(StartedFoodNeedsNote):
            self.approve_with_food('  ')
        self.assert_nothing_changed()

    def test_a_manager_with_a_note_approves_and_the_note_is_logged(self):
        """Kept apart from the note to the customer, which is emailed."""
        self.make_manager()
        self.start()
        self.approve_with_food('Made already, written off')
        self.assertTrue(Voucher.objects.exists())
        entry = AuditLogEntry.objects.get(
            action_type=AuditLogEntry.Action.ORDER_STATUS_CHANGED
        )
        self.assertEqual(
            (entry.actor, entry.related_booking, entry.reason),
            (self.staff, self.booking,
             'Cancelled after it was started: 2 × Cola: Preparing. '
             'Made already, written off'),
        )
        self.assertNotIn('written off', mail.outbox[0].body)


class RefundCancellationTests(TestCase):
    """A Manager refunding a request to the card instead of giving a
    voucher, the exception in 4.22 (journey 15, "Card refund")."""

    setUp = ApproveCancellationTests.setUp

    def refund(self, note='Moving away, so a voucher is no use'):
        Booking.objects.filter(pk=self.booking.pk).update(
            stripe_payment_intent_id='pi_card',
        )
        with self.captureOnCommitCallbacks(execute=True):
            return refund_cancellation(self.request, self.staff, note)

    def test_what_the_card_paid_goes_back_to_it(self):
        VenueSettings.objects.update(cancellation_fee_pence=300)
        self.refund()
        refund = Refund.objects.get()
        self.assertEqual(
            (refund.booking, refund.stripe_payment_intent_id,
             refund.amount_pence, refund.status, refund.created_by),
            (self.booking, 'pi_card', 1850, Refund.Status.SUCCEEDED,
             self.staff),
        )
        self.request.refresh_from_db()
        self.assertEqual(
            (self.request.status, self.request.outcome,
             self.request.fee_pence),
            (Cancellation.Status.APPROVED, Cancellation.Outcome.REFUND, 0),
        )
        self.assertFalse(Voucher.objects.exists())

    def test_the_booking_is_refunded_and_its_seats_go_back_on_sale(self):
        self.refund()
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.REFUNDED)
        self.sold.refresh_from_db()
        self.assertIsNotNone(self.sold.released_at)

    def test_it_is_logged_as_a_refund_with_the_reason(self):
        self.refund()
        entry = AuditLogEntry.objects.get()
        self.assertEqual(
            (entry.actor, entry.action_type, entry.related_booking,
             entry.reason),
            (self.staff, AuditLogEntry.Action.REFUND, self.booking,
             'Moving away, so a voucher is no use'),
        )

    def test_a_reason_is_needed_to_refund(self):
        with self.assertRaises(ValueError):
            self.refund(note=' ')
        self.assertFalse(Refund.objects.exists())

    def paid_by_voucher(self, card_pence, voucher_pence, **voucher):
        """The booking's £18.50 paid partly or wholly with a voucher
        that had nothing left after it."""
        voucher = Voucher.objects.create(
            initial_value_pence=voucher_pence, remaining_value_pence=0,
            source=Voucher.Source.BOOKING_CANCELLED, **voucher,
        )
        Booking.objects.filter(pk=self.booking.pk).update(
            amount_charged_pence=card_pence, voucher_used=voucher,
            voucher_applied_pence=voucher_pence,
        )
        return voucher

    def test_a_part_voucher_payment_goes_back_to_card_and_voucher(self):
        """Journey 15, "Part-paid by voucher"."""
        voucher = self.paid_by_voucher(1000, 850)
        self.refund()
        self.assertEqual(Refund.objects.get().amount_pence, 1000)
        voucher.refresh_from_db()
        self.assertEqual(voucher.remaining_value_pence, 850)
        self.assertEqual(AuditLogEntry.objects.get().related_voucher,
                         voucher)

    def test_an_expired_vouchers_share_goes_on_a_new_voucher(self):
        old = self.paid_by_voucher(
            1000, 850, expires_at=timezone.now() - timedelta(days=1),
        )
        self.refund()
        new = Voucher.objects.exclude(pk=old.pk).get()
        self.assertEqual(
            (new.initial_value_pence, new.remaining_value_pence,
             new.source, new.source_booking, new.is_usable),
            (850, 850, Voucher.Source.BOOKING_CANCELLED, self.booking,
             True),
        )
        old.refresh_from_db()
        self.assertEqual(old.remaining_value_pence, 0)

    def test_the_customer_is_told_what_goes_back_to_the_card(self):
        self.refund()
        sent, = mail.outbox
        self.assertEqual(sent.to, ['customer@example.com'])
        self.assertIn('£18.50', sent.body)
        self.assertIn('Moving away, so a voucher is no use', sent.body)
        self.assertNotIn('voucher for', sent.body)
        self.assertEqual(self.booking.emails.get().kind,
                         OutboundEmail.Kind.REFUND_ISSUED)

    def test_the_email_gives_the_voucher_share_and_its_code(self):
        voucher = self.paid_by_voucher(1000, 850)
        self.refund()
        sent, = mail.outbox
        self.assertIn('£10.00', sent.body)
        self.assertIn('£8.50', sent.body)
        self.assertIn(voucher.code, sent.body)

    def assert_refused(self):
        with self.assertRaises(CardRefundNotPossible):
            with self.captureOnCommitCallbacks(execute=True):
                refund_cancellation(self.request, self.staff, 'Moving away')
        self.request.refresh_from_db()
        self.assertEqual(self.request.status, Cancellation.Status.REQUESTED)
        self.assertFalse(Refund.objects.exists())
        self.assertFalse(AuditLogEntry.objects.exists())
        self.assertEqual(mail.outbox, [])

    def test_a_card_payment_at_the_venue_cant_be_refunded_here(self):
        """It went through the venue's own terminal, which the site
        can't refund (4.11)."""
        Booking.objects.filter(pk=self.booking.pk).update(
            payment_method=Booking.PaymentMethod.CARD_IN_PERSON,
            stripe_payment_intent_id='pi_card',
        )
        self.assert_refused()

    def test_a_booking_with_no_stripe_payment_cant_be_refunded(self):
        """Marked paid by hand, so there's no payment to refund."""
        Booking.objects.filter(pk=self.booking.pk).update(
            amount_charged_pence=None,
        )
        self.assert_refused()

    def test_a_booking_paid_wholly_by_voucher_sends_nothing_to_stripe(self):
        voucher = self.paid_by_voucher(0, 1850)
        self.refund()
        self.assertFalse(Refund.objects.exists())
        voucher.refresh_from_db()
        self.assertEqual(voucher.remaining_value_pence, 1850)
