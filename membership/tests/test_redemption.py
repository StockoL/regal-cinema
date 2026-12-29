from django.test import TestCase

from bookings.models import Booking
from bookings.tests.test_holds import make_screening
from membership.models import Voucher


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
