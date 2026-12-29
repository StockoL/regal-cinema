from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from bookings.models import Booking
from bookings.tests.test_holds import make_screening
from membership.models import Voucher
from membership.vouchers import VoucherRefused, find_voucher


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
