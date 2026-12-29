import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import get_system_user
from bookings.models import (
    Booking,
    Cancellation,
    OutboundEmail,
    Refund,
    SeatBooking,
)
from bookings.tests.test_holds import make_screening
from membership.models import (MEMBERSHIP_LENGTH, MembershipPurchase,
                               MembershipTier, Voucher)
from screenings.models import Seat, TicketType

User = get_user_model()


class MyDataTests(TestCase):
    """A customer downloads everything the site holds about them, and
    nothing about anyone else (journey 7, "Download my data";
    architecture 4.30)."""

    url = '/account/my-data/'

    def setUp(self):
        self.screening, (self.seat, self.other_seat) = make_screening()
        self.customer = User.objects.create_user('jo@example.com',
                                                 'a-long-pw-1')
        self.staff = User.objects.create_user('manager@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.booking = self.book(self.customer, self.seat)
        Cancellation.objects.create(
            booking=self.booking, kind=Cancellation.Kind.CUSTOMER_REQUEST,
            reason='My train was cancelled',
            status=Cancellation.Status.DECLINED, decided_by=self.staff,
            decided_at=timezone.now(), decision_note='Too close to the start',
        )
        Refund.objects.create(
            booking=self.booking, amount_pence=950, reason='Goodwill',
            stripe_payment_intent_id='pi_1', created_by=get_system_user(),
            status=Refund.Status.SUCCEEDED,
        )
        OutboundEmail.objects.create(
            kind=OutboundEmail.Kind.CONFIRMATION, booking=self.booking,
            recipient='jo@example.com', subject='Your booking RGL',
            text_body='Your seats', status=OutboundEmail.Status.SENT,
        )
        self.other = User.objects.create_user('sam@example.com',
                                              'a-long-pw-1')
        self.theirs = self.book(self.other, self.other_seat)
        self.client.force_login(self.customer)

    def book(self, user, seat):
        booking = Booking.objects.create(
            screening=self.screening, user=user, status=Booking.Status.PAID,
            amount_charged_pence=950, paid_at=timezone.now(),
        )
        SeatBooking.objects.create(
            booking=booking, screening=self.screening, seat=seat,
            ticket_type=TicketType.objects.get(name='Adult'),
            price_pence=950, vat_rate_percent=20,
        )
        return booking

    def download(self):
        return self.client.get(self.url)

    def data(self):
        return json.loads(self.download().content)

    def test_the_address(self):
        self.assertEqual(reverse('accounts:my_data'), self.url)

    def test_it_needs_a_login(self):
        self.client.logout()
        response = self.download()
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('accounts:login'), response['Location'])

    def test_it_is_a_json_file_to_save(self):
        response = self.download()
        self.assertEqual(response['Content-Type'], 'application/json')
        self.assertEqual(
            response['Content-Disposition'],
            'attachment; filename="regal-cinema-my-data.json"',
        )

    def test_it_holds_the_account_and_every_booking(self):
        data = self.data()
        self.assertEqual(data['account']['email'], 'jo@example.com')
        [booking] = data['bookings']
        self.assertEqual(booking['reference'], self.booking.reference)
        self.assertEqual(booking['film'], 'Nosferatu')
        self.assertEqual(booking['seats'][0]['seat'], self.seat.label)
        self.assertEqual(booking['seats'][0]['price_pence'], 950)
        self.assertEqual(booking['amount_charged_pence'], 950)

    def test_it_holds_cancellations_refunds_and_emails(self):
        data = self.data()
        [cancellation] = data['bookings'][0]['cancellation_requests']
        self.assertEqual(cancellation['reason'], 'My train was cancelled')
        self.assertEqual(cancellation['reply'], 'Too close to the start')
        self.assertEqual(data['bookings'][0]['refunds'][0]['amount_pence'],
                         950)
        self.assertEqual(data['emails'][0]['subject'], 'Your booking RGL')

    def test_it_holds_the_membership_and_its_purchases(self):
        tier = MembershipTier.objects.create(name='Friend',
                                             annual_fee_pence=3000)
        bought = timezone.now() - timedelta(days=2)
        purchase = MembershipPurchase.objects.create(
            user=self.customer, tier=tier, amount_paid_pence=3000,
            status=MembershipPurchase.Status.PAID, purchased_at=bought,
            expires_at=bought + MEMBERSHIP_LENGTH)
        Refund.objects.create(
            membership_purchase=purchase, amount_pence=3000,
            reason='Withdrawn', stripe_payment_intent_id='pi_2',
            created_by=self.staff, status=Refund.Status.SUCCEEDED)
        profile = self.customer.profile
        profile.membership_tier = tier
        profile.membership_expires_at = purchase.expires_at
        profile.save()
        self.booking.membership_tier_at_booking = tier
        self.booking.ticket_discount_percent = 10
        self.booking.free_ticket_used = True
        self.booking.save()
        data = self.data()
        self.assertEqual(data['membership'], {
            'tier': 'Friend', 'runs_until': purchase.expires_at.isoformat(),
        })
        [bought_one] = data['membership_purchases']
        self.assertEqual(bought_one['tier'], 'Friend')
        self.assertEqual(bought_one['amount_paid_pence'], 3000)
        self.assertEqual(bought_one['status'], 'paid')
        self.assertEqual(bought_one['refunds'][0]['amount_pence'], 3000)
        booking = data['bookings'][0]
        self.assertEqual(booking['membership_tier'], 'Friend')
        self.assertEqual(booking['ticket_discount_percent'], 10)
        self.assertTrue(booking['free_ticket_used'])

    def test_it_includes_the_voucher_a_booking_used(self):
        voucher = Voucher.objects.create(
            initial_value_pence=2000, remaining_value_pence=1500,
            source=Voucher.Source.BOOKING_CANCELLED)
        self.booking.voucher_used = voucher
        self.booking.voucher_applied_pence = 500
        self.booking.save()
        booking = self.data()['bookings'][0]
        self.assertEqual(booking['voucher_code'], voucher.code)
        self.assertEqual(booking['voucher_applied_pence'], 500)

    def test_a_booking_without_a_voucher_says_so(self):
        booking = self.data()['bookings'][0]
        self.assertIsNone(booking['voucher_code'])
        self.assertEqual(booking['voucher_applied_pence'], 0)

    def test_nothing_about_anyone_else_is_in_it(self):
        content = self.download().content.decode()
        for someone_else in ('sam@example.com', self.theirs.reference,
                             'manager@example.com',
                             get_system_user().email):
            with self.subTest(someone_else=someone_else):
                self.assertNotIn(someone_else, content)

    def test_more_bookings_make_no_more_queries(self):
        """The session, the customer, their bookings with each screening,
        then their seats, cancellation requests, refunds and emails, then
        their profile and membership purchases. Purchases' refunds would
        be one more, only when there are purchases."""
        self.download()
        with self.assertNumQueries(9):
            self.download()
        self.book(self.customer, Seat.objects.create(
            screen=self.screening.screen, layout=self.screening.layout,
            area=Seat.Area.STALLS, number=3, row_index=0, column_index=3,
        ))
        with self.assertNumQueries(9):
            self.download()
