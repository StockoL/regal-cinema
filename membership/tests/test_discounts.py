from django.db import IntegrityError, transaction
from django.test import TestCase

from bookings.models import Booking
from bookings.tests.test_holds import make_screening
from membership.models import MembershipTier


class BookingSnapshotTests(TestCase):
    """A booking keeps the tier and discount rates it was bought with,
    so changing a tier later never changes an old booking (4.2)."""

    def setUp(self):
        self.screening, _ = make_screening()
        self.tier = MembershipTier.objects.create(
            name='Premium Friend', annual_fee_pence=6000,
            ticket_discount_percent=10, food_drink_discount_percent=10)

    def test_a_booking_starts_with_no_tier_and_no_discount(self):
        booking = Booking.objects.create(screening=self.screening)
        self.assertIsNone(booking.membership_tier_at_booking)
        self.assertEqual(booking.ticket_discount_percent, 0)
        self.assertEqual(booking.food_drink_discount_percent, 0)

    def test_the_rates_stay_when_the_tier_changes(self):
        booking = Booking.objects.create(
            screening=self.screening, membership_tier_at_booking=self.tier,
            ticket_discount_percent=10, food_drink_discount_percent=10)
        self.tier.ticket_discount_percent = 20
        self.tier.save()
        booking.refresh_from_db()
        self.assertEqual(booking.ticket_discount_percent, 10)

    def test_a_tier_deleted_leaves_the_rates(self):
        """SET_NULL (4.21): the rates already say what mattered."""
        booking = Booking.objects.create(
            screening=self.screening, membership_tier_at_booking=self.tier,
            ticket_discount_percent=10)
        self.tier.delete()
        booking.refresh_from_db()
        self.assertIsNone(booking.membership_tier_at_booking)
        self.assertEqual(booking.ticket_discount_percent, 10)

    def test_a_discount_cant_be_over_100_percent(self):
        for field in ('ticket_discount_percent',
                      'food_drink_discount_percent'):
            with self.subTest(field=field), self.assertRaises(IntegrityError):
                with transaction.atomic():
                    Booking.objects.create(screening=self.screening,
                                           **{field: 101})
