from django.core.exceptions import ValidationError
from django.test import TestCase

from venue.models import VenueSettings, get_settings


class VenueSettingsTests(TestCase):
    """The venue's own choices, in one row, read through one accessor
    (architecture 4.23)."""

    def test_a_fresh_site_has_the_shipped_defaults(self):
        settings = get_settings()
        self.assertEqual(
            (settings.cancellation_cutoff_hours,
             settings.cancellation_fee_pence, settings.seat_hold_minutes,
             settings.online_sales_close_minutes, settings.trailer_minutes,
             settings.turnaround_minutes, settings.withdrawal_days,
             settings.max_tickets_per_booking),
            (24, 0, 10, 0, 20, 15, 14, 10),
        )
        self.assertEqual(
            (settings.gift_voucher_min_pounds,
             settings.gift_voucher_max_pounds,
             settings.food_order_cutoff_minutes,
             settings.bar_collection_minutes_before),
            (10, 100, 90, 30),
        )
        self.assertTrue(settings.table_service_default)
        self.assertFalse(settings.online_sales_paused)
        self.assertEqual(settings.phone, '01632 960 123')
        self.assertEqual((settings.address, settings.opening_hours), ('', ''))

    def test_there_is_only_ever_one_row(self):
        get_settings()
        VenueSettings(seat_hold_minutes=12).save()
        self.assertEqual(VenueSettings.objects.count(), 1)
        self.assertEqual(get_settings().seat_hold_minutes, 12)

    def test_a_change_is_used_straight_away(self):
        """4.23 and the edge cases: no restart needed."""
        VenueSettings.objects.update(cancellation_cutoff_hours=48)
        self.assertEqual(get_settings().cancellation_cutoff_hours, 48)

    def test_the_largest_voucher_cant_be_below_the_smallest(self):
        settings = get_settings()
        settings.gift_voucher_min_pounds = 50
        settings.gift_voucher_max_pounds = 20
        with self.assertRaises(ValidationError):
            settings.full_clean()

    def test_a_hold_lasts_from_1_to_30_minutes(self):
        """Never past the fixed 30-minute cap, which matches Stripe's
        shortest Checkout session (4.8, 4.23)."""
        settings = get_settings()
        for minutes in (0, 31):
            settings.seat_hold_minutes = minutes
            with self.subTest(minutes=minutes), \
                    self.assertRaises(ValidationError) as caught:
                settings.full_clean()
            self.assertIn('seat_hold_minutes', caught.exception.error_dict)
        settings.seat_hold_minutes = 30
        settings.full_clean()

    def test_a_booking_can_always_have_at_least_one_ticket(self):
        settings = get_settings()
        settings.max_tickets_per_booking = 0
        with self.assertRaises(ValidationError) as caught:
            settings.full_clean()
        self.assertIn('max_tickets_per_booking', caught.exception.error_dict)
