from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from io import StringIO
from smtplib import SMTPException
from unittest import mock

from django.core import mail
from django.core.mail import EmailMultiAlternatives
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from accounts.models import get_system_user
from bookings.models import Booking, OutboundEmail, Refund, SeatHold
from bookings.reconcile import (
    clear_expired_sessions,
    delete_old_emails,
    forget_old_customers,
    recheck_stuck_payments,
    retry_emails,
    years_before,
    retry_fees,
    retry_refunds,
    tidy_up,
)
from bookings.services import start_booking, start_payment
from bookings.tests.test_holds import make_screening
from concessions.models import OrderItem, Product
from payments.base import PaymentFee
from payments.fake import FakeProvider
from screenings.models import Screening, ScreeningPrice, TicketType
from staff.models import AuditLogEntry


class StuckPaymentTests(TestCase):
    """The scheduled check asks Stripe about sessions between 10 minutes
    and 24 hours old whose webhook never came (journey 6, "Lost
    webhook"; architecture 4.32)."""

    def setUp(self):
        FakeProvider.reset()
        screening, (seat, _) = make_screening()
        adult = TicketType.objects.get(name='Adult')
        ScreeningPrice.objects.create(screening=screening, ticket_type=adult,
                                      price_pence=950)
        self.booking = start_booking(screening, [(seat, adult)], 0, 'a')
        self.session = start_payment(self.booking, 'https://site/ok',
                                     'https://site/back')
        self.started(minutes=15)

    def started(self, minutes):
        Booking.objects.filter(pk=self.booking.pk).update(
            checkout_started_at=timezone.now() - timedelta(minutes=minutes),
        )

    def status(self):
        self.booking.refresh_from_db()
        return self.booking.status

    def logged(self):
        return AuditLogEntry.objects.filter(
            action_type=AuditLogEntry.Action.PAYMENT_CONFIRMED,
        )

    def test_a_missing_webhook_is_recovered(self):
        """Named in the testing doc's failure modes (4.32)."""
        FakeProvider.pay(self.session.id, 'pi_1')
        recheck_stuck_payments()
        self.assertEqual(self.status(), Booking.Status.PAID)
        self.assertEqual(self.logged().get().actor, get_system_user())

    def test_running_twice_confirms_once(self):
        FakeProvider.pay(self.session.id, 'pi_1')
        recheck_stuck_payments()
        recheck_stuck_payments()
        self.assertEqual(self.booking.seats.count(), 1)
        self.assertEqual(self.logged().count(), 1)

    def test_an_unpaid_session_stays_pending(self):
        self.assertEqual(recheck_stuck_payments(),
                         {'checked': 1, 'paid': 0, 'unreachable': 0})
        self.assertEqual(self.status(), Booking.Status.PENDING)

    def test_only_sessions_10_minutes_to_24_hours_old_are_checked(self):
        FakeProvider.pay(self.session.id, 'pi_1')
        for minutes in (9, 24 * 60 + 1):
            with self.subTest(minutes=minutes):
                self.started(minutes)
                self.assertEqual(recheck_stuck_payments()['checked'], 0)
                self.assertEqual(self.status(), Booking.Status.PENDING)

    def test_stripe_out_of_reach_is_counted_and_nothing_changes(self):
        FakeProvider.pay(self.session.id, 'pi_1')
        FakeProvider.fail_checkout = True
        self.assertEqual(recheck_stuck_payments(),
                         {'checked': 1, 'paid': 0, 'unreachable': 1})
        self.assertEqual(self.status(), Booking.Status.PENDING)

    def test_the_command_reports_what_it_found(self):
        FakeProvider.pay(self.session.id, 'pi_1')
        out = StringIO()
        call_command('reconcile_pending', stdout=out)
        self.assertIn('Checked 1 stuck payment: 1 paid, 0 unreachable.',
                      out.getvalue())


class TidyUpTests(TestCase):
    """The scheduled check clears away holds and pending bookings left
    behind, and never a paid booking (architecture 4.32)."""

    def setUp(self):
        self.screening, (self.seat_1, self.seat_2) = make_screening()
        self.adult = TicketType.objects.get(name='Adult')
        self.booking = start_booking(self.screening,
                                     [(self.seat_1, self.adult)], 0, 'a')

    def expired(self, hours):
        self.booking.holds.update(
            expires_at=timezone.now() - timedelta(hours=hours),
        )

    def created(self, booking, days):
        Booking.objects.filter(pk=booking.pk).update(
            created_at=timezone.now() - timedelta(days=days),
        )

    def test_a_hold_expired_over_a_day_ago_is_deleted(self):
        self.expired(hours=25)
        self.assertEqual(
            tidy_up(), {'holds': 1, 'bookings': 0, 'memberships': 0})
        self.assertFalse(SeatHold.objects.exists())

    def test_a_hold_expired_under_a_day_ago_is_kept(self):
        """Lazy expiry already frees the seat (4.8), so there's no hurry."""
        self.expired(hours=23)
        self.assertEqual(
            tidy_up(), {'holds': 0, 'bookings': 0, 'memberships': 0})
        self.assertTrue(SeatHold.objects.exists())

    def test_a_pending_booking_over_a_week_old_goes_with_its_holds(self):
        self.created(self.booking, days=8)
        self.assertEqual(
            tidy_up(), {'holds': 0, 'bookings': 1, 'memberships': 0})
        self.assertFalse(Booking.objects.exists())
        self.assertFalse(SeatHold.objects.exists())

    def test_an_abandoned_booking_goes_with_its_food(self):
        cola = Product.objects.create(name='Cola', price_pence=300,
                                      category='drink')
        OrderItem.objects.create(booking=self.booking, product=cola,
                                 quantity=1, unit_price_pence=300,
                                 vat_rate_percent=20)
        self.created(self.booking, days=8)
        self.assertEqual(
            tidy_up(), {'holds': 0, 'bookings': 1, 'memberships': 0})
        self.assertFalse(OrderItem.objects.exists())

    def test_a_pending_booking_under_a_week_old_is_kept(self):
        self.created(self.booking, days=6)
        tidy_up()
        self.assertTrue(Booking.objects.filter(pk=self.booking.pk).exists())

    def test_a_paid_booking_is_never_deleted(self):
        paid = Booking.objects.create(screening=self.screening,
                                      status=Booking.Status.PAID)
        self.created(paid, days=30)
        tidy_up()
        self.assertTrue(Booking.objects.filter(pk=paid.pk).exists())

    def test_a_pending_booking_with_money_on_record_is_kept(self):
        """A refund row means a payment was taken, so it stays for the
        accounts and the needs-attention page."""
        Refund.objects.create(booking=self.booking, amount_pence=950,
                              stripe_payment_intent_id='pi_1',
                              created_by=get_system_user(),
                              reason='duplicate_payment')
        self.created(self.booking, days=8)
        tidy_up()
        self.assertTrue(Booking.objects.filter(pk=self.booking.pk).exists())

    def test_running_twice_is_harmless(self):
        self.created(self.booking, days=8)
        tidy_up()
        self.assertEqual(
            tidy_up(), {'holds': 0, 'bookings': 0, 'memberships': 0})

    def test_the_command_reports_what_it_removed(self):
        self.created(self.booking, days=8)
        out = StringIO()
        call_command('reconcile_pending', stdout=out)
        self.assertIn('Removed 0 expired holds and 1 abandoned booking.',
                      out.getvalue())


class RefundRetryTests(TestCase):
    """A refund that failed, or never got sent, is sent again with the
    same idempotency key, so it can't pay out twice (architecture 4.13,
    4.32)."""

    def setUp(self):
        FakeProvider.reset()
        screening, _ = make_screening()
        self.booking = Booking.objects.create(
            screening=screening, status=Booking.Status.REFUNDED,
        )

    def refund(self, status, minutes_ago=10):
        refund = Refund.objects.create(
            booking=self.booking, amount_pence=950, reason='duplicate',
            stripe_payment_intent_id='pi_1', status=status,
            created_by=get_system_user(),
        )
        Refund.objects.filter(pk=refund.pk).update(
            created_at=timezone.now() - timedelta(minutes=minutes_ago),
        )
        return refund

    def test_a_failed_refund_is_sent_again(self):
        refund = self.refund(Refund.Status.FAILED)
        self.assertEqual(retry_refunds(), {'retried': 1, 'succeeded': 1})
        refund.refresh_from_db()
        self.assertEqual(refund.status, Refund.Status.SUCCEEDED)
        self.assertEqual(len(FakeProvider.refunds), 1)

    def test_one_that_fails_again_stays_failed(self):
        refund = self.refund(Refund.Status.FAILED)
        FakeProvider.fail_refunds = True
        self.assertEqual(retry_refunds(), {'retried': 1, 'succeeded': 0})
        refund.refresh_from_db()
        self.assertEqual(refund.status, Refund.Status.FAILED)

    def test_a_pending_refund_left_unsent_is_sent(self):
        self.refund(Refund.Status.PENDING)
        self.assertEqual(retry_refunds()['succeeded'], 1)

    def test_a_pending_refund_just_made_is_left_to_its_own_send(self):
        self.refund(Refund.Status.PENDING, minutes_ago=1)
        self.assertEqual(retry_refunds()['retried'], 0)

    def test_a_refund_that_went_through_is_left_alone(self):
        self.refund(Refund.Status.SUCCEEDED)
        self.assertEqual(retry_refunds()['retried'], 0)
        self.assertEqual(FakeProvider.refunds, {})

    def test_sending_again_never_pays_out_twice(self):
        """Stripe saw the first try, but the answer was lost."""
        refund = self.refund(Refund.Status.PENDING)
        FakeProvider().refund(payment_intent_id='pi_1', amount_pence=950,
                              idempotency_key=f'refund-{refund.pk}')
        retry_refunds()
        self.assertEqual(len(FakeProvider.refunds), 1)

    def test_the_command_reports_the_refunds(self):
        self.refund(Refund.Status.FAILED)
        out = StringIO()
        call_command('reconcile_pending', stdout=out)
        self.assertIn('Retried 1 refund: 1 succeeded.', out.getvalue())


class EmailRetryTests(TestCase):
    """An email the outbox couldn't send is tried again, up to five
    times in all, then left failed for staff (architecture 4.20,
    4.32)."""

    def email(self, minutes_ago=10, **fields):
        email = OutboundEmail.objects.create(
            kind=OutboundEmail.Kind.CONFIRMATION,
            recipient='customer@example.com', subject='Your booking',
            text_body='Your seats', **fields,
        )
        OutboundEmail.objects.filter(pk=email.pk).update(
            created_at=timezone.now() - timedelta(minutes=minutes_ago),
        )
        return email

    def test_an_email_not_yet_sent_is_sent(self):
        email = self.email(attempts=2, last_error='Mail is down')
        self.assertEqual(retry_emails(), {'retried': 1, 'sent': 1})
        email.refresh_from_db()
        self.assertEqual(email.status, OutboundEmail.Status.SENT)
        self.assertEqual(len(mail.outbox), 1)

    def test_the_fifth_failure_gives_up(self):
        email = self.email(attempts=4)
        with mock.patch.object(EmailMultiAlternatives, 'send',
                               side_effect=SMTPException('Mail is down')):
            self.assertEqual(retry_emails(), {'retried': 1, 'sent': 0})
        email.refresh_from_db()
        self.assertEqual(email.status, OutboundEmail.Status.FAILED)

    def test_an_email_just_queued_is_left_to_its_own_send(self):
        self.email(minutes_ago=1)
        self.assertEqual(retry_emails()['retried'], 0)
        self.assertEqual(mail.outbox, [])

    def test_sent_and_failed_emails_are_left_alone(self):
        self.email(status=OutboundEmail.Status.SENT)
        self.email(status=OutboundEmail.Status.FAILED, attempts=5)
        self.assertEqual(retry_emails()['retried'], 0)
        self.assertEqual(mail.outbox, [])

    def test_the_command_reports_the_emails(self):
        self.email()
        out = StringIO()
        call_command('reconcile_pending', stdout=out)
        self.assertIn('Retried 1 email: 1 sent.', out.getvalue())


class FeeRetryTests(TestCase):
    """A fee Stripe couldn't report yet is asked for again, so every
    paid booking ends up with its fee and net (architecture 4.13)."""

    def setUp(self):
        FakeProvider.reset()
        screening, _ = make_screening()
        self.booking = Booking.objects.create(
            screening=screening, status=Booking.Status.PAID,
            stripe_payment_intent_id='pi_1',
            paid_at=timezone.now() - timedelta(minutes=10),
        )
        FakeProvider.fees['pi_1'] = PaymentFee(fee_pence=34, net_pence=916)

    def test_a_missing_fee_is_filled_in(self):
        self.assertEqual(retry_fees(), {'retried': 1, 'filled': 1})
        self.booking.refresh_from_db()
        self.assertEqual((self.booking.stripe_fee_pence,
                          self.booking.stripe_net_pence), (34, 916))

    def test_a_fee_still_not_ready_waits_for_the_next_run(self):
        FakeProvider.fees.clear()
        self.assertEqual(retry_fees(), {'retried': 1, 'filled': 0})

    def test_a_booking_with_its_fee_is_left_alone(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            stripe_fee_pence=34, stripe_net_pence=916,
        )
        self.assertEqual(retry_fees()['retried'], 0)

    def test_a_booking_just_paid_is_left_to_its_own_lookup(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            paid_at=timezone.now(),
        )
        self.assertEqual(retry_fees()['retried'], 0)

    def test_a_booking_paid_without_stripe_is_left_alone(self):
        """A booking taken at the venue has no Stripe payment."""
        Booking.objects.filter(pk=self.booking.pk).update(
            stripe_payment_intent_id=None,
        )
        self.assertEqual(retry_fees()['retried'], 0)

    def test_the_command_reports_the_fees(self):
        out = StringIO()
        call_command('reconcile_pending', stdout=out)
        self.assertIn('Looked up 1 missing fee: 1 filled in.',
                      out.getvalue())


class OldCustomerTests(TestCase):
    """Bookings stay linked to the customer for six years after the
    screening, then are kept only as sales figures (architecture 4.30,
    4.32)."""

    def setUp(self):
        self.screening, _ = make_screening()
        self.customer = get_user_model().objects.create_user(
            'jo@example.com', 'a-long-pw-1',
        )
        self.booking = Booking.objects.create(
            screening=self.screening, user=self.customer,
            status=Booking.Status.PAID, amount_charged_pence=950,
        )

    def screened(self, **ago):
        Screening.objects.filter(pk=self.screening.pk).update(
            date_time=years_before(timezone.now(), 6) - timedelta(**ago),
        )

    def customer_of(self):
        self.booking.refresh_from_db()
        return self.booking.user

    def test_a_booking_over_six_years_old_loses_its_customer(self):
        self.screened(days=1)
        self.assertEqual(forget_old_customers(), 1)
        self.assertIsNone(self.customer_of())
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.amount_charged_pence, 950)

    def test_a_booking_under_six_years_old_keeps_it(self):
        self.screened(days=-1)
        self.assertEqual(forget_old_customers(), 0)
        self.assertEqual(self.customer_of(), self.customer)

    def test_six_years_is_counted_in_years_not_days(self):
        moment = datetime(2028, 2, 29, 19, tzinfo=dt_timezone.utc)
        self.assertEqual(years_before(moment, 6),
                         datetime(2022, 2, 28, 19, tzinfo=dt_timezone.utc))
        self.assertEqual(years_before(moment, 4),
                         datetime(2024, 2, 29, 19, tzinfo=dt_timezone.utc))

    def test_running_twice_is_harmless(self):
        self.screened(days=1)
        forget_old_customers()
        self.assertEqual(forget_old_customers(), 0)

    def test_the_command_reports_it(self):
        self.screened(days=1)
        out = StringIO()
        call_command('reconcile_pending', stdout=out)
        self.assertIn('Removed the customer from 1 booking over six years '
                      'old.', out.getvalue())


class OldEmailTests(TestCase):
    """The site keeps an email for 90 days after it was written, as the
    privacy page says (architecture 4.30, 4.32)."""

    def email(self, days_ago, **fields):
        email = OutboundEmail.objects.create(
            kind=OutboundEmail.Kind.CONFIRMATION,
            recipient='jo@example.com', subject='Your booking',
            text_body='Your seats',
            **{'status': OutboundEmail.Status.SENT, **fields},
        )
        OutboundEmail.objects.filter(pk=email.pk).update(
            created_at=timezone.now() - timedelta(days=days_ago),
        )
        return email

    def test_an_email_over_90_days_old_is_deleted(self):
        self.email(days_ago=91)
        kept = self.email(days_ago=89)
        self.assertEqual(delete_old_emails(), 1)
        self.assertEqual(OutboundEmail.objects.get(), kept)

    def test_one_that_never_sent_goes_too(self):
        """It holds the same address and booking details."""
        self.email(days_ago=91, status=OutboundEmail.Status.FAILED)
        self.assertEqual(delete_old_emails(), 1)

    def test_running_twice_is_harmless(self):
        self.email(days_ago=91)
        delete_old_emails()
        self.assertEqual(delete_old_emails(), 0)

    def test_the_command_reports_it(self):
        self.email(days_ago=91)
        out = StringIO()
        call_command('reconcile_pending', stdout=out)
        self.assertIn('Deleted 1 email over 90 days old.', out.getvalue())


class ExpiredSessionTests(TestCase):
    """A login lasts two weeks, as the privacy page says, and an expired
    one is cleared from the database (architecture 4.30, 4.32)."""

    def session(self, key, days):
        return Session.objects.create(
            session_key=key, session_data='',
            expire_date=timezone.now() + timedelta(days=days),
        )

    def test_a_login_lasts_two_weeks(self):
        self.assertEqual(settings.SESSION_COOKIE_AGE,
                         timedelta(weeks=2).total_seconds())

    def test_only_expired_sessions_are_cleared(self):
        self.session('expired', days=-1)
        live = self.session('live', days=1)
        self.assertEqual(clear_expired_sessions(), 1)
        self.assertEqual(Session.objects.get(), live)

    def test_running_twice_is_harmless(self):
        self.session('expired', days=-1)
        clear_expired_sessions()
        self.assertEqual(clear_expired_sessions(), 0)

    def test_the_command_reports_it(self):
        self.session('expired', days=-1)
        out = StringIO()
        call_command('reconcile_pending', stdout=out)
        self.assertIn('Cleared 1 expired session.', out.getvalue())
