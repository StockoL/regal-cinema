from datetime import timedelta
from html import unescape

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import caches
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking, OutboundEmail, SeatBooking
from bookings.services import (approve_cancellation, basket_fingerprint,
                               basket_total, request_cancellation,
                               settle_payment)
from bookings.tests import test_views
from bookings.tests.test_holds import make_screening
from bookings.tests.test_views import text_of
from membership.models import Voucher
from membership.vouchers import VoucherRefused, find_voucher
from payments.fake import FakeProvider


def settle(booking, intent, charged):
    """Report the booking's session paid for this amount, as Stripe
    would once the customer had chosen Pay, which reserved the rest on
    the voucher."""
    if booking.status == Booking.Status.PENDING and booking.voucher_used:
        holds = list(booking.holds.all())
        booking.voucher_applied_pence = basket_total(booking, holds) - charged
    booking.stripe_checkout_session_id = 'cs_paid'
    booking.checkout_amount_pence = charged
    booking.checkout_fingerprint = basket_fingerprint(booking,
                                                      booking.holds.all())
    booking.save(update_fields=['stripe_checkout_session_id',
                                'checkout_amount_pence',
                                'checkout_fingerprint',
                                'voucher_applied_pence'])
    settle_payment(booking, intent, charged, session_id='cs_paid')


def make_voucher(**fields):
    fields.setdefault('initial_value_pence', 2000)
    fields.setdefault('remaining_value_pence', 2000)
    fields.setdefault('source', Voucher.Source.BOOKING_CANCELLED)
    return Voucher.objects.create(**fields)


class BookingVoucherFieldTests(TestCase):
    """A booking records the voucher entered on it and how much of it
    the booking used (architecture 4.2, 4.10 step 3)."""

    def setUp(self):
        self.screening, _ = make_screening()
        self.voucher = make_voucher()

    def test_a_booking_starts_with_no_voucher(self):
        booking = Booking.objects.create(screening=self.screening)
        self.assertIsNone(booking.voucher_used)
        self.assertEqual(booking.voucher_applied_pence, 0)

    def test_a_voucher_deleted_leaves_the_amount_used(self):
        """SET_NULL (4.21): the amount already says what mattered."""
        booking = Booking.objects.create(
            screening=self.screening, voucher_used=self.voucher,
            voucher_applied_pence=1500)
        self.voucher.delete()
        booking.refresh_from_db()
        self.assertIsNone(booking.voucher_used)
        self.assertEqual(booking.voucher_applied_pence, 1500)


class FindVoucherTests(TestCase):
    """A code entered at checkout finds a voucher that can be spent, or
    is refused with the reason (journey 5, "Used-up code")."""

    def refusal(self, code):
        with self.assertRaises(VoucherRefused) as caught:
            find_voucher(code)
        return str(caught.exception)

    def test_a_voucher_in_credit_is_found(self):
        voucher = make_voucher()
        self.assertEqual(find_voucher(voucher.code), voucher)

    def test_the_code_can_be_typed_loosely(self):
        """Lower case, spaces and missing dashes are all forgiven, since
        the code is often read off an email or over the phone."""
        voucher = make_voucher()
        loose = f' {voucher.code.replace("-", " ").lower()} '
        self.assertEqual(find_voucher(loose), voucher)
        self.assertEqual(find_voucher(voucher.code.replace('-', '')),
                         voucher)

    def test_an_unknown_code_is_refused(self):
        self.assertEqual(
            self.refusal('ABCD-EFGH-JKMN'),
            "There's no voucher with that code. Check it and try again.")

    def test_a_blank_code_is_refused(self):
        self.assertEqual(self.refusal('  '), 'Enter a voucher code.')

    def test_a_used_up_voucher_is_refused(self):
        voucher = make_voucher(remaining_value_pence=0)
        self.assertEqual(self.refusal(voucher.code),
                         'That voucher has nothing left on it.')

    def test_an_expired_voucher_is_refused_with_its_date(self):
        voucher = make_voucher(
            expires_at=timezone.now() - timedelta(days=1))
        when = timezone.localtime(voucher.expires_at)
        self.assertEqual(
            self.refusal(voucher.code),
            f'That voucher expired on {when.day} {when:%B %Y}.')

    def test_a_bought_voucher_not_yet_paid_for_is_refused(self):
        voucher = make_voucher(source=Voucher.Source.PURCHASED,
                               is_active=False)
        self.assertEqual(self.refusal(voucher.code),
                         "That voucher can't be used yet.")


class VoucherEntryTests(TestCase):
    """A customer enters a voucher code on the order check, and it's
    kept on the pending booking (journey 5, "Valid code" and "Used-up
    code"; journey 6, "Basket kept")."""

    def setUp(self):
        caches['ratelimit'].clear()
        test = test_views.TicketTypesTests('setUp')
        test.client = self.client
        test.setUp()
        test.submit()
        self.booking = Booking.objects.get()
        self.checkout = reverse('bookings:booking_checkout',
                                args=[self.booking.reference])
        self.url = reverse('bookings:booking_voucher',
                           args=[self.booking.reference])
        self.voucher = make_voucher()

    def test_the_order_check_asks_for_a_code(self):
        response = self.client.get(self.checkout)
        self.assertContains(response, f'action="{self.url}"')
        self.assertContains(response, '<label class="label" for="voucher">'
                                      'Voucher code</label>', html=True)

    def test_a_good_code_is_kept_on_the_booking(self):
        response = self.client.post(self.url, {'code': self.voucher.code},
                                    follow=True)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.voucher_used, self.voucher)
        self.assertIn(f'Voucher {self.voucher.code}',
                      text_of(response.content.decode()))
        self.assertContains(response, 'Remove voucher')

    def test_a_refused_code_says_why_and_keeps_what_was_typed(self):
        response = self.client.post(self.url, {'code': 'abcd efgh jkmn'})
        self.assertEqual(response.status_code, 200)
        self.assertIn("There's no voucher with that code.",
                      unescape(text_of(response.content.decode())))
        self.assertContains(response, 'aria-invalid="true"')
        self.assertContains(response, 'value="abcd efgh jkmn"')
        # Logging in from here still comes back to the order check.
        self.assertContains(response, f'?next={self.checkout}"')
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.voucher_used)

    def test_a_used_up_voucher_is_refused(self):
        self.voucher.remaining_value_pence = 0
        self.voucher.save()
        response = self.client.post(self.url, {'code': self.voucher.code})
        self.assertIn('That voucher has nothing left on it.',
                      text_of(response.content.decode()))

    def test_a_voucher_can_be_taken_off(self):
        self.client.post(self.url, {'code': self.voucher.code})
        response = self.client.post(self.url, {'remove': 'yes'},
                                    follow=True)
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.voucher_used)
        self.assertNotContains(response, 'Remove voucher')

    def test_someone_elses_booking_is_not_found(self):
        self.client.logout()
        self.client.cookies.clear()
        response = self.client.post(self.url, {'code': self.voucher.code})
        self.assertEqual(response.status_code, 404)

    def test_entering_codes_allows_ten_tries_in_ten_minutes(self):
        """Architecture 4.29: a code can't be guessed by trying many."""
        codes = [self.client.post(self.url, {'code': 'ABCD'}).status_code
                 for _ in range(11)]
        self.assertNotIn(429, codes[:10])
        self.assertEqual(codes[10], 429)


class VoucherTotalTests(TestCase):
    """The voucher comes off what's left after any discounts, and only
    the rest is charged to the card (journey 5, "Partial cover";
    architecture 4.10 steps 3 and 4)."""

    def setUp(self):
        caches['ratelimit'].clear()
        FakeProvider.reset()
        test = test_views.TicketTypesTests('setUp')
        test.client = self.client
        test.setUp()
        test.submit()  # An Adult at £9.00 and a Child at £6.50.
        self.booking = Booking.objects.get()
        user = get_user_model().objects.create_user(
            'customer@example.com', 'a-long-pw-1')
        self.booking.user = user
        self.booking.save()
        self.client.force_login(user)
        self.checkout = reverse('bookings:booking_checkout',
                                args=[self.booking.reference])
        self.pay = reverse('bookings:booking_pay',
                           args=[self.booking.reference])

    def use(self, pence):
        voucher = make_voucher(initial_value_pence=max(pence, 1),
                               remaining_value_pence=pence)
        self.booking.voucher_used = voucher
        self.booking.save()
        return voucher

    def text(self):
        return text_of(self.client.get(self.checkout).content.decode())

    def charged(self):
        self.client.post(self.pay)
        (session,) = FakeProvider.sessions.values()
        return session['session'].amount_pence

    def test_the_order_check_shows_what_it_takes_and_leaves(self):
        voucher = self.use(500)
        page = self.text()
        self.assertIn(f'Voucher {voucher.code} £5.00 off', page)
        self.assertIn('Nothing left on it after this booking.', page)
        self.assertIn('Total £15.50', page)
        self.assertIn('To pay by card £10.50', page)
        self.assertIn('Pay £10.50', page)

    def test_a_voucher_worth_more_takes_only_the_total(self):
        self.use(2000)
        page = self.text()
        self.assertIn('£15.50 off', page)
        self.assertIn('£4.50 left on it after this booking.', page)

    def test_only_the_rest_is_charged_to_the_card(self):
        self.use(500)
        self.assertEqual(self.charged(), 1050)

    def test_the_balance_isnt_touched_by_paying(self):
        """4.13: it comes off only once payment is confirmed."""
        voucher = self.use(500)
        self.charged()
        voucher.refresh_from_db()
        self.assertEqual(voucher.remaining_value_pence, 500)

    def test_the_card_is_never_asked_for_less_than_30p(self):
        """Stripe won't take less, so the voucher takes a little less
        and keeps it."""
        self.use(1540)
        self.assertIn('£15.20 off', self.text())
        self.assertEqual(self.charged(), 30)

    def test_the_order_check_drops_a_voucher_used_up_meanwhile(self):
        voucher = self.use(500)
        voucher.remaining_value_pence = 0
        voucher.save()
        response = self.client.get(self.checkout)
        self.assertIn('That voucher has nothing left on it.',
                      text_of(response.content.decode()))
        self.assertContains(response, 'aria-invalid="true"')
        self.assertContains(response, 'Pay £15.50')
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.voucher_used)

    def test_the_order_check_drops_a_voucher_that_expired_meanwhile(self):
        voucher = self.use(500)
        voucher.expires_at = timezone.now() - timedelta(minutes=1)
        voucher.save()
        when = timezone.localtime(voucher.expires_at)
        self.assertIn(f'That voucher expired on {when.day} {when:%B %Y}.',
                      self.text())
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.voucher_used)

    def test_a_voucher_used_up_since_it_was_entered_comes_off(self):
        voucher = self.use(500)
        voucher.remaining_value_pence = 0
        voucher.save()
        response = self.client.post(self.pay, follow=True)
        self.assertRedirects(response, self.checkout)
        self.assertContains(response, 'That voucher has nothing left on it.')
        self.assertContains(response, 'Pay £15.50')
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.voucher_used)
        self.assertEqual(FakeProvider.sessions, {})


class VoucherConfirmTests(TestCase):
    """The balance comes down only once payment is confirmed, by what
    the card didn't pay, and only once (journey 5, "Partial cover";
    journey 6, "Payment succeeds"; architecture 4.13 step 5)."""

    def setUp(self):
        test = test_views.TicketTypesTests('setUp')
        test.client = self.client
        test.setUp()
        test.submit()  # An Adult at £9.00 and a Child at £6.50.
        self.booking = Booking.objects.get()
        self.voucher = make_voucher(initial_value_pence=500,
                                    remaining_value_pence=500)
        self.booking.voucher_used = self.voucher
        self.booking.save()

    def settle(self, charged=1050, intent='pi_1'):
        settle(self.booking, intent, charged)
        self.booking.refresh_from_db()
        self.voucher.refresh_from_db()

    def test_paying_takes_it_off_the_balance(self):
        self.settle()
        self.assertEqual(self.booking.status, Booking.Status.PAID)
        self.assertEqual(self.booking.voucher_applied_pence, 500)
        self.assertEqual(self.voucher.remaining_value_pence, 0)

    def test_part_of_a_bigger_voucher_stays_on_it(self):
        self.voucher.initial_value_pence = 2000
        self.voucher.remaining_value_pence = 2000
        self.voucher.save()
        self.settle(charged=30)
        self.assertEqual(self.booking.voucher_applied_pence, 1520)
        self.assertEqual(self.voucher.remaining_value_pence, 480)

    def test_the_same_payment_reported_twice_takes_it_once(self):
        self.voucher.initial_value_pence = 2000
        self.voucher.remaining_value_pence = 2000
        self.voucher.save()
        self.settle()
        self.settle()
        self.assertEqual(self.voucher.remaining_value_pence, 1500)

    def test_a_balance_spent_after_the_reservation_lapsed_stays_above_zero(
            self):
        """The payment came after the seats' hold, and so the voucher's
        reservation, had run out (4.13): it takes what's left, no more."""
        self.voucher.remaining_value_pence = 200
        self.voucher.save()
        self.settle()
        self.assertEqual(self.booking.voucher_applied_pence, 200)
        self.assertEqual(self.voucher.remaining_value_pence, 0)

    def test_a_voucher_that_expired_while_paying_is_still_taken(self):
        """It was good when Pay was pressed, and the card paid only the
        rest."""
        self.voucher.expires_at = timezone.now() - timedelta(minutes=1)
        self.voucher.save()
        self.settle()
        self.assertEqual(self.booking.voucher_applied_pence, 500)

    def test_a_booking_without_a_voucher_takes_nothing(self):
        self.booking.voucher_used = None
        self.booking.save()
        self.settle(charged=1550)
        self.assertEqual(self.booking.voucher_applied_pence, 0)
        self.assertEqual(self.voucher.remaining_value_pence, 500)


class ZeroTotalTests(TestCase):
    """A voucher that covers everything confirms the booking without
    Stripe (journey 6, "Zero total"; architecture 4.13 step 2)."""

    def setUp(self):
        FakeProvider.reset()
        test = test_views.TicketTypesTests('setUp')
        test.client = self.client
        test.setUp()
        test.submit()  # An Adult at £9.00 and a Child at £6.50.
        self.screening = test.screening
        self.booking = Booking.objects.get()
        user = get_user_model().objects.create_user(
            'customer@example.com', 'a-long-pw-1')
        self.voucher = make_voucher()  # £20.00
        self.booking.user = user
        self.booking.voucher_used = self.voucher
        self.booking.save()
        self.client.force_login(user)
        self.checkout = reverse('bookings:booking_checkout',
                                args=[self.booking.reference])
        self.pay = reverse('bookings:booking_pay',
                           args=[self.booking.reference])
        self.confirming = reverse('bookings:booking_confirming',
                                  args=[self.booking.reference])

    def test_the_button_confirms_rather_than_pays(self):
        response = self.client.get(self.checkout)
        self.assertContains(response, 'Confirm booking')
        self.assertNotContains(response, 'Pay £0.00')
        self.assertNotContains(response, 'test card')

    def test_confirming_books_it_without_stripe(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.pay)
        self.assertRedirects(response, self.confirming)
        self.assertEqual(FakeProvider.sessions, {})
        self.booking.refresh_from_db()
        self.voucher.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PAID)
        self.assertEqual(self.booking.amount_charged_pence, 0)
        self.assertEqual(self.booking.checkout_amount_pence, 0)
        self.assertIsNone(self.booking.stripe_checkout_session_id)
        self.assertEqual(self.booking.voucher_applied_pence, 1550)
        self.assertEqual(self.voucher.remaining_value_pence, 450)
        self.assertTrue(OutboundEmail.objects.filter(
            kind=OutboundEmail.Kind.CONFIRMATION).exists())

    def test_a_seat_sold_meanwhile_spends_nothing(self):
        seat = self.booking.holds.first().seat
        SeatBooking.objects.create(
            booking=Booking.objects.create(screening=self.screening),
            screening=self.screening, seat=seat,
            ticket_type=self.booking.holds.first().ticket_type,
            price_pence=900, vat_rate_percent=20)
        response = self.client.post(self.pay)
        self.assertRedirects(
            response, reverse('bookings:screening_seats',
                              args=[self.screening.pk]),
            fetch_redirect_response=False)
        self.booking.refresh_from_db()
        self.voucher.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PENDING)
        self.assertIsNone(self.booking.amount_charged_pence)
        self.assertEqual(self.voucher.remaining_value_pence, 2000)


class VoucherShownAfterTests(TestCase):
    """A paid booking shows what came off a voucher and what the card
    paid, from what was stored, never worked out again (architecture
    4.2, "Snapshots")."""

    def setUp(self):
        test = test_views.TicketTypesTests('setUp')
        test.client = self.client
        test.setUp()
        test.submit()  # An Adult at £9.00 and a Child at £6.50.
        self.booking = Booking.objects.get()
        user = get_user_model().objects.create_user(
            'customer@example.com', 'a-long-pw-1')
        self.booking.user = user
        self.booking.voucher_used = make_voucher(
            initial_value_pence=500, remaining_value_pence=500)
        self.booking.save()
        self.client.force_login(user)
        settle(self.booking, 'pi_1', 1050)
        self.pages = [
            reverse('bookings:booking_confirming',
                    args=[self.booking.reference]),
            reverse('bookings:booking_list'),
        ]

    def text(self, url):
        return text_of(self.client.get(url).content.decode())

    def test_both_pages_show_the_voucher_and_the_card(self):
        for url in self.pages:
            with self.subTest(url):
                page = self.text(url)
                self.assertIn('Paid by voucher £5.00', page)
                self.assertIn('Paid by card £10.50', page)
                self.assertIn('Total paid £15.50', page)

    def test_a_voucher_that_paid_it_all_has_no_card_line(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            voucher_applied_pence=1550, amount_charged_pence=0)
        for url in self.pages:
            with self.subTest(url):
                page = self.text(url)
                self.assertIn('Paid by voucher £15.50', page)
                self.assertNotIn('Paid by card', page)
                self.assertIn('Total paid £15.50', page)

    def test_a_booking_without_a_voucher_is_as_before(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            voucher_applied_pence=0, amount_charged_pence=1550)
        for url in self.pages:
            with self.subTest(url):
                page = self.text(url)
                self.assertNotIn('voucher', page.lower().replace(
                    'vouchers', ''))
                self.assertIn('Total paid £15.50', page)


class VoucherEmailTests(TestCase):
    """The confirmation email says how the booking was paid, the same
    as the confirmation page (journey 6, "Payment succeeds")."""

    def setUp(self):
        test = test_views.TicketTypesTests('setUp')
        test.client = self.client
        test.setUp()
        test.submit()  # An Adult at £9.00 and a Child at £6.50.
        self.booking = Booking.objects.get()
        self.booking.user = get_user_model().objects.create_user(
            'customer@example.com', 'a-long-pw-1')
        self.booking.save()

    def email(self, voucher_pence, charged):
        if voucher_pence:
            self.booking.voucher_used = make_voucher(
                initial_value_pence=voucher_pence,
                remaining_value_pence=voucher_pence)
            self.booking.save()
        settle(self.booking, 'pi_1', charged)
        return OutboundEmail.objects.get(
            kind=OutboundEmail.Kind.CONFIRMATION)

    def test_it_shows_the_voucher_and_the_card(self):
        email = self.email(500, 1050)
        for body in (email.text_body, text_of(email.html_body)):
            with self.subTest(body=body[:20]):
                self.assertIn('Paid by voucher: £5.00', body)
                self.assertIn('Paid by card: £10.50', body)
                self.assertIn('Total paid: £15.50', body)

    def test_a_voucher_that_paid_it_all_has_no_card_line(self):
        email = self.email(2000, 0)
        self.assertIn('Paid by voucher: £15.50', email.text_body)
        self.assertNotIn('Paid by card', email.text_body)

    def test_without_a_voucher_it_reads_as_before(self):
        email = self.email(0, 1550)
        self.assertIn('Paid: £15.50', email.text_body)
        self.assertNotIn('voucher', email.text_body)


class CancelledVoucherValueTests(TestCase):
    """A booking paid partly by voucher is worth what was paid with both,
    so cancelling it gives a voucher for the lot, less any fee
    (architecture 4.22; journey 15, "Staff decision")."""

    def setUp(self):
        screening, _ = make_screening()
        screening.date_time = timezone.now() + timedelta(days=3)
        screening.save()
        self.customer = get_user_model().objects.create_user(
            'customer@example.com', 'a-long-pw-1')
        self.booking = Booking.objects.create(
            screening=screening, user=self.customer,
            status=Booking.Status.PAID, amount_charged_pence=1050,
            voucher_used=make_voucher(), voucher_applied_pence=500)
        self.staff = get_user_model().objects.create_user(
            'staff@example.com', 'a-long-pw-1', is_staff=True)
        self.staff.groups.add(Group.objects.get(name='FrontOfHouse'))

    def test_the_customer_is_promised_both_parts(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse(
            'bookings:cancellation_request', args=[self.booking.reference]))
        self.assertContains(response, 'a voucher for £15.50')

    def test_staff_see_both_parts_in_the_queue(self):
        request_cancellation(self.booking)
        self.client.force_login(self.staff)
        response = self.client.get(
            reverse('bookings_staff:cancellation_list'))
        self.assertContains(response, 'voucher for £15.50')

    def test_the_queue_says_what_was_paid_by_voucher(self):
        request_cancellation(self.booking)
        self.client.force_login(self.staff)
        response = self.client.get(
            reverse('bookings_staff:cancellation_list'))
        self.assertContains(response, '£15.50 paid, £5.00 of it by voucher')

    def test_the_customer_page_says_what_was_paid_by_voucher(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse('accounts_staff:customer'),
                                   {'email': 'customer@example.com'})
        self.assertContains(response, '£15.50, £5.00 of it by voucher')

    def test_approving_issues_a_voucher_for_both_parts(self):
        cancellation = request_cancellation(self.booking)
        approve_cancellation(cancellation, self.staff, 'Get well soon')
        issued = self.booking.vouchers_issued.get()
        self.assertEqual(issued.initial_value_pence, 1550)
