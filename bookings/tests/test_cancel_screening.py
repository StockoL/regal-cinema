from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings import screening_cancellation
from bookings.models import (
    Booking,
    Cancellation,
    OutboundEmail,
    Refund,
    SeatBooking,
    SeatHold,
)
from bookings.screening_cancellation import (
    ChoiceMade,
    ScreeningAlreadyStarted,
    cancel_screening,
    choose_refund,
    choose_voucher,
    refund_unchosen,
)
from bookings.services import CardRefundNotPossible, request_cancellation
from bookings.tests.test_holds import make_screening
from bookings.tests.test_views import text_of
from membership.models import Voucher
from screenings.models import TicketType
from staff.models import AuditLogEntry


class ScreeningWithBookings(TestCase):
    """A screening three days away, a Manager to cancel it, and paid
    bookings made as each test needs them."""

    def setUp(self):
        self.screening, self.seats = make_screening()
        self.screening.date_time = timezone.now() + timedelta(days=3)
        self.screening.save()
        self.staff = get_user_model().objects.create_user(
            'manager@example.com', 'a-long-pw-1', is_staff=True,
        )
        self.staff.groups.add(Group.objects.get(name='Manager'))
        self.adult = TicketType.objects.get(name='Adult')

    def paid(self, seat, email, **fields):
        customer = get_user_model().objects.create_user(email, 'a-long-pw-1')
        fields = {'status': Booking.Status.PAID,
                  'amount_charged_pence': 950,
                  'stripe_payment_intent_id': f'pi_{seat.pk}', **fields}
        booking = Booking.objects.create(
            screening=self.screening, user=customer, **fields,
        )
        SeatBooking.objects.create(
            booking=booking, screening=self.screening, seat=seat,
            ticket_type=self.adult, price_pence=950, vat_rate_percent=20,
        )
        return booking

    def cancel(self, reason='Projector fault'):
        return cancel_screening(self.screening, self.staff, reason)


class CancelScreeningTests(ScreeningWithBookings):
    """Cancelling a whole screening: every booking cancelled, its seats
    released and one log entry each (journey 16, "Batch" and "One log
    entry each"; architecture 4.11)."""

    def test_the_screening_is_marked_cancelled(self):
        self.cancel()
        self.screening.refresh_from_db()
        self.assertTrue(self.screening.is_cancelled)

    def test_every_booking_is_cancelled_with_its_seats_released(self):
        first = self.paid(self.seats[0], 'a@example.com')
        second = self.paid(self.seats[1], 'b@example.com')
        summary = self.cancel()
        self.assertEqual(sorted(b.pk for b in summary.cancelled),
                         sorted([first.pk, second.pk]))
        for booking in (first, second):
            booking.refresh_from_db()
            self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertFalse(SeatBooking.objects.live().exists())

    def test_each_booking_gets_a_cancellation_record(self):
        booking = self.paid(self.seats[0], 'a@example.com')
        self.cancel()
        cancellation = booking.cancellations.get()
        self.assertEqual(
            (cancellation.kind, cancellation.status, cancellation.outcome,
             cancellation.decided_by, cancellation.fee_pence,
             cancellation.reason),
            (Cancellation.Kind.SCREENING_CANCELLED,
             Cancellation.Status.APPROVED, '', self.staff, 0,
             'Projector fault'),
        )

    def test_one_log_entry_for_each_booking_and_one_for_the_screening(self):
        first = self.paid(self.seats[0], 'a@example.com')
        second = self.paid(self.seats[1], 'b@example.com')
        self.cancel()
        entries = AuditLogEntry.objects.filter(
            action_type=AuditLogEntry.Action.SCREENING_CANCELLED)
        self.assertEqual(
            sorted(e.related_booking_id for e in entries
                   if e.related_booking_id),
            sorted([first.pk, second.pk]),
        )
        self.assertEqual(entries.count(), 3)
        for entry in entries:
            self.assertEqual(entry.actor, self.staff)
            self.assertIn('Projector fault', entry.reason)

    def test_a_screening_with_no_bookings_simply_cancels(self):
        """Journey 16, "No bookings"."""
        summary = self.cancel()
        self.assertEqual(summary.cancelled, [])
        self.assertTrue(AuditLogEntry.objects.filter(
            action_type=AuditLogEntry.Action.SCREENING_CANCELLED,
            related_booking=None).exists())

    def test_seats_being_held_are_let_go(self):
        SeatHold.objects.create(
            screening=self.screening, seat=self.seats[0],
            ticket_type=self.adult, session_key='someone',
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        self.cancel()
        self.assertFalse(SeatHold.objects.exists())

    def test_a_waiting_request_is_closed_by_it(self):
        booking = self.paid(self.seats[0], 'a@example.com')
        request = request_cancellation(booking, 'Wrong night')
        self.cancel()
        request.refresh_from_db()
        self.assertEqual(
            (request.status, request.decided_by),
            (Cancellation.Status.APPROVED, self.staff),
        )
        self.assertIn('screening was cancelled', request.decision_note)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CANCELLED)

    def test_running_it_again_only_picks_up_what_is_left(self):
        first = self.paid(self.seats[0], 'a@example.com')
        self.cancel()
        second = self.paid(self.seats[1], 'b@example.com')
        summary = self.cancel()
        self.assertEqual([b.pk for b in summary.cancelled], [second.pk])
        self.assertEqual(first.cancellations.count(), 1)
        self.assertEqual(AuditLogEntry.objects.filter(
            related_booking=None).count(), 1)

    def test_bookings_already_cancelled_or_refunded_are_left_alone(self):
        self.paid(self.seats[0], 'a@example.com',
                  status=Booking.Status.REFUNDED)
        summary = self.cancel()
        self.assertEqual(summary.cancelled, [])
        self.assertFalse(Cancellation.objects.exists())

    def test_one_booking_failing_doesnt_stop_the_rest(self):
        """Each booking is its own transaction (4.11)."""
        first = self.paid(self.seats[0], 'a@example.com')
        second = self.paid(self.seats[1], 'b@example.com')
        original = screening_cancellation.cancel_one_booking

        def fails_for_the_first(booking, *args):
            if booking.pk == first.pk:
                raise RuntimeError('Database hiccup')
            return original(booking, *args)

        with mock.patch.object(screening_cancellation, 'cancel_one_booking',
                               fails_for_the_first):
            summary = self.cancel()
        self.assertEqual([b.pk for b in summary.cancelled], [second.pk])
        self.assertEqual([b.pk for b in summary.failed], [first.pk])
        first.refresh_from_db()
        self.assertEqual(first.status, Booking.Status.PAID)

    def test_a_reason_is_needed(self):
        with self.assertRaises(ValueError):
            self.cancel(reason='  ')
        self.screening.refresh_from_db()
        self.assertFalse(self.screening.is_cancelled)

    def test_a_screening_that_has_started_cant_be_cancelled(self):
        self.screening.date_time = timezone.now() - timedelta(minutes=5)
        self.screening.save()
        with self.assertRaises(ScreeningAlreadyStarted):
            self.cancel()


class CancellationEmailTests(ScreeningWithBookings):
    """Everyone with a booking is told the screening is cancelled, with
    a link to choose (architecture 4.11)."""

    def cancel(self, reason='Projector fault'):
        with self.captureOnCommitCallbacks(execute=True):
            return cancel_screening(self.screening, self.staff, reason,
                                    site='https://regal.example.com/')

    def test_the_customer_is_emailed_a_link_to_choose(self):
        booking = self.paid(self.seats[0], 'a@example.com')
        self.cancel()
        email = OutboundEmail.objects.get()
        self.assertEqual(
            (email.kind, email.recipient, email.booking),
            (OutboundEmail.Kind.SCREENING_CANCELLED, 'a@example.com',
             booking),
        )
        link = ('https://regal.example.com' + reverse(
            'bookings:screening_cancelled_choice', args=[booking.reference]))
        self.assertIn(link, email.text_body)
        self.assertIn(f'href="{link}"', email.html_body)
        self.assertIn('£9.50', email.text_body)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('cancelled', mail.outbox[0].subject)

    def test_a_card_paid_at_the_venue_is_pointed_to_the_box_office(self):
        self.paid(self.seats[0], 'a@example.com',
                  payment_method=Booking.PaymentMethod.CARD_IN_PERSON,
                  stripe_payment_intent_id='')
        self.cancel()
        self.assertIn('box office', OutboundEmail.objects.get().text_body)

    def test_a_booking_with_nothing_paid_has_nothing_to_choose(self):
        booking = self.paid(self.seats[0], 'a@example.com',
                            amount_charged_pence=0)
        self.cancel()
        body = OutboundEmail.objects.get().text_body
        self.assertNotIn(reverse('bookings:screening_cancelled_choice',
                                 args=[booking.reference]), body)
        self.assertIn('nothing to refund', body)

    def test_a_walk_up_sale_has_nobody_to_email(self):
        booking = self.paid(self.seats[0], 'a@example.com')
        Booking.objects.filter(pk=booking.pk).update(user=None)
        self.cancel()
        self.assertFalse(OutboundEmail.objects.exists())


class CustomerChoiceTests(ScreeningWithBookings):
    """After the batch, each customer takes a refund to the card they
    paid with or a voucher for the same amount, recorded on the
    Cancellation (journey 16, "Customer's choice"; architecture 4.11,
    4.13)."""

    def setUp(self):
        super().setUp()
        self.booking = self.paid(self.seats[0], 'a@example.com')
        self.cancel()
        self.cancellation = self.booking.cancellations.get()

    def refund(self):
        with self.captureOnCommitCallbacks(execute=True):
            return choose_refund(self.cancellation)

    def test_a_refund_goes_back_to_the_card(self):
        self.refund()
        refund = Refund.objects.get()
        self.assertEqual(
            (refund.booking, refund.amount_pence,
             refund.stripe_payment_intent_id, refund.status),
            (self.booking, 950, f'pi_{self.seats[0].pk}',
             Refund.Status.SUCCEEDED),
        )
        self.cancellation.refresh_from_db()
        self.assertEqual(self.cancellation.outcome,
                         Cancellation.Outcome.REFUND)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.REFUNDED)

    def test_a_voucher_is_for_everything_paid(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            voucher_applied_pence=300)
        choose_voucher(self.cancellation)
        voucher = Voucher.objects.get()
        self.assertEqual(
            (voucher.initial_value_pence, voucher.remaining_value_pence,
             voucher.source, voucher.source_booking, voucher.is_active),
            (1250, 1250, Voucher.Source.SCREENING_CANCELLED, self.booking,
             True),
        )
        self.cancellation.refresh_from_db()
        self.assertEqual(self.cancellation.outcome,
                         Cancellation.Outcome.VOUCHER)
        self.assertFalse(Refund.objects.exists())

    def test_a_part_voucher_payment_goes_back_to_card_and_voucher(self):
        """The split in 4.13."""
        spent = Voucher.objects.create(
            initial_value_pence=300, remaining_value_pence=0,
            source=Voucher.Source.BOOKING_CANCELLED,
        )
        Booking.objects.filter(pk=self.booking.pk).update(
            amount_charged_pence=650, voucher_used=spent,
            voucher_applied_pence=300,
        )
        self.refund()
        self.assertEqual(Refund.objects.get().amount_pence, 650)
        spent.refresh_from_db()
        self.assertEqual(spent.remaining_value_pence, 300)

    def test_the_choice_is_made_once(self):
        self.refund()
        for choose in (choose_refund, choose_voucher):
            with self.subTest(choose=choose.__name__), \
                    self.assertRaises(ChoiceMade):
                choose(self.cancellation)
        self.assertEqual(Refund.objects.count(), 1)
        self.assertFalse(Voucher.objects.exists())

    def test_a_card_paid_at_the_venue_cant_be_refunded_here(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            payment_method=Booking.PaymentMethod.CARD_IN_PERSON,
            stripe_payment_intent_id='',
        )
        with self.assertRaises(CardRefundNotPossible):
            self.refund()
        self.cancellation.refresh_from_db()
        self.assertEqual(self.cancellation.outcome, '')

    def test_a_refund_is_confirmed_by_email(self):
        self.refund()
        email = OutboundEmail.objects.get(
            kind=OutboundEmail.Kind.REFUND_ISSUED)
        self.assertIn("We've cancelled this screening", email.text_body)
        self.assertIn('£9.50 to the card you paid with', email.text_body)
        self.assertNotIn('Staff note', email.text_body)
        self.assertNotIn('Staff note', email.html_body)

    def test_a_voucher_is_sent_by_email(self):
        with self.captureOnCommitCallbacks(execute=True):
            choose_voucher(self.cancellation)
        email = OutboundEmail.objects.get(
            kind=OutboundEmail.Kind.CANCELLATION)
        voucher = Voucher.objects.get()
        self.assertIn(voucher.code, email.text_body)
        self.assertIn("We've cancelled this screening", email.html_body)
        self.assertNotIn('Staff note', email.text_body)

    def test_a_customers_own_request_cant_be_chosen_this_way(self):
        other = Cancellation.objects.create(
            booking=self.booking, kind=Cancellation.Kind.CUSTOMER_REQUEST,
        )
        with self.assertRaises(ChoiceMade):
            choose_voucher(other)


class RefundUnchosenTests(ScreeningWithBookings):
    """A customer who hasn't chosen within seven days is refunded, which
    is what makes the refund the default (architecture 4.11). The
    scheduled job runs it, and running it twice changes nothing."""

    def setUp(self):
        super().setUp()
        self.booking = self.paid(self.seats[0], 'a@example.com')
        self.cancel()
        self.cancellation = self.booking.cancellations.get()

    def days_ago(self, days):
        Cancellation.objects.filter(pk=self.cancellation.pk).update(
            decided_at=timezone.now() - timedelta(days=days))

    def run_job(self):
        with self.captureOnCommitCallbacks(execute=True):
            return refund_unchosen()

    def test_after_seven_days_the_refund_is_made(self):
        self.days_ago(7)
        self.assertEqual(self.run_job(), 1)
        self.assertEqual(Refund.objects.get().amount_pence, 950)
        self.cancellation.refresh_from_db()
        self.assertEqual(self.cancellation.outcome,
                         Cancellation.Outcome.REFUND)

    def test_before_then_the_customer_can_still_choose(self):
        self.days_ago(6)
        self.assertEqual(self.run_job(), 0)
        self.assertFalse(Refund.objects.exists())

    def test_running_it_twice_refunds_once(self):
        self.days_ago(8)
        self.run_job()
        self.assertEqual(self.run_job(), 0)
        self.assertEqual(Refund.objects.count(), 1)

    def test_a_card_paid_at_the_venue_is_left_for_staff(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            payment_method=Booking.PaymentMethod.CARD_IN_PERSON,
            stripe_payment_intent_id='')
        self.days_ago(8)
        self.assertEqual(self.run_job(), 0)
        self.cancellation.refresh_from_db()
        self.assertEqual(self.cancellation.outcome, '')

    def test_the_scheduled_command_runs_it(self):
        self.days_ago(8)
        out = StringIO()
        with self.captureOnCommitCallbacks(execute=True):
            call_command('reconcile_pending', stdout=out)
        self.assertIn('Refunded 1 cancelled screening booking', out.getvalue())
        self.assertEqual(Refund.objects.count(), 1)


class CustomerChoicePageTests(ScreeningWithBookings):
    """Where the customer of a cancelled screening chooses, from My
    bookings (journey 16, "Customer's choice"; architecture 4.11)."""

    def setUp(self):
        super().setUp()
        self.booking = self.paid(self.seats[0], 'a@example.com')
        self.cancel()
        self.client.force_login(self.booking.user)
        self.url = reverse('bookings:screening_cancelled_choice',
                           args=[self.booking.reference])

    def test_my_bookings_links_to_it(self):
        response = self.client.get(reverse('bookings:booking_list'))
        self.assertContains(response, f'href="{self.url}"')
        self.assertContains(response, 'Choose a refund or a voucher')

    def test_it_offers_a_refund_first_and_a_voucher_instead(self):
        text = text_of(self.client.get(self.url).content.decode())
        self.assertIn('This screening has been cancelled', text)
        refund = text.index('Refund £9.50 to my card')
        voucher = text.index('A voucher for £9.50 instead')
        self.assertLess(refund, voucher)
        deadline = timezone.localtime(
            self.booking.cancellations.get().decided_at
            + timedelta(days=7))
        self.assertIn(f'refund you automatically on '
                      f'{deadline:%A} {deadline.day} {deadline:%B}', text)

    def test_choosing_a_refund_refunds_it(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url, {'choice': 'refund'},
                                        follow=True)
        self.assertRedirects(response, reverse('bookings:booking_list'))
        self.assertContains(response, 'Your refund of £9.50 is on its way')
        self.assertEqual(Refund.objects.get().amount_pence, 950)

    def test_choosing_a_voucher_gives_one(self):
        response = self.client.post(self.url, {'choice': 'voucher'},
                                    follow=True)
        voucher = Voucher.objects.get()
        self.assertContains(response, voucher.code)

    def test_once_chosen_the_page_has_gone(self):
        self.client.post(self.url, {'choice': 'voucher'})
        self.assertEqual(self.client.get(self.url).status_code, 404)
        response = self.client.post(self.url, {'choice': 'refund'},
                                    follow=True)
        self.assertContains(response, 'already chosen')
        self.assertFalse(Refund.objects.exists())

    def test_a_card_paid_at_the_venue_is_refunded_there(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            payment_method=Booking.PaymentMethod.CARD_IN_PERSON,
            stripe_payment_intent_id='',
        )
        response = self.client.get(self.url)
        self.assertNotContains(response, 'value="refund"')
        self.assertContains(response, 'box office')
        self.assertContains(response, 'value="voucher"')

    def test_nobody_else_can_see_it(self):
        self.client.force_login(get_user_model().objects.create_user(
            'b@example.com', 'a-long-pw-1'))
        self.assertEqual(self.client.get(self.url).status_code, 404)
