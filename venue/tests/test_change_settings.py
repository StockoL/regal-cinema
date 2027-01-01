from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from staff.models import AuditLogEntry
from venue.models import get_settings
from venue.services import change_venue_settings


class ChangeVenueSettingsTests(TestCase):
    """Every change to the venue settings is saved with a reason and
    logged with each old and new value (architecture 4.9, 4.23)."""

    def setUp(self):
        self.manager = get_user_model().objects.create_user(
            'manager@example.com', 'a-long-pw-1', is_staff=True,
        )

    def test_a_change_is_saved_and_logged_with_old_and_new_values(self):
        changed = change_venue_settings(
            {'seat_hold_minutes': 12, 'cancellation_fee_pence': 150,
             'table_service_default': False, 'phone': '01632 960 456'},
            self.manager, ' Busy weekend ',
        )
        self.assertEqual(changed, ['seat_hold_minutes',
                                   'cancellation_fee_pence',
                                   'table_service_default', 'phone'])
        venue = get_settings()
        self.assertEqual((venue.seat_hold_minutes,
                          venue.cancellation_fee_pence), (12, 150))
        entry = AuditLogEntry.objects.get()
        self.assertEqual(entry.actor, self.manager)
        self.assertEqual(entry.action_type,
                         AuditLogEntry.Action.SETTING_CHANGED)
        self.assertEqual(
            entry.reason,
            'Seat hold length: 10 minutes to 12 minutes; Cancellation fee: '
            '£0.00 to £1.50; Seat delivery by default: on to off; Box office '
            'phone: "01632 960 123" to "01632 960 456". Reason: Busy '
            'weekend',
        )

    def test_a_value_left_as_it_was_isnt_logged(self):
        self.assertEqual(change_venue_settings(
            {'seat_hold_minutes': 10, 'address': ''}, self.manager, 'Tidy',
        ), [])
        self.assertFalse(AuditLogEntry.objects.exists())

    def test_a_blank_text_field_reads_as_blank(self):
        change_venue_settings({'opening_hours': 'Daily\n10:00 to 23:00'},
                              self.manager, 'New hours')
        self.assertIn('Opening hours: blank to "Daily 10:00 to 23:00"',
                      AuditLogEntry.objects.get().reason)

    def test_a_reason_is_needed(self):
        with self.assertRaises(ValueError):
            change_venue_settings({'seat_hold_minutes': 12}, self.manager,
                                  '  ')
        self.assertEqual(get_settings().seat_hold_minutes, 10)

    def test_a_refused_value_saves_nothing(self):
        with self.assertRaises(ValidationError):
            change_venue_settings(
                {'seat_hold_minutes': 31, 'withdrawal_days': 7},
                self.manager, 'Longer holds',
            )
        venue = get_settings()
        self.assertEqual((venue.seat_hold_minutes, venue.withdrawal_days),
                         (10, 14))
        self.assertFalse(AuditLogEntry.objects.exists())

    def test_pausing_online_sales_isnt_done_here(self):
        """It has its own page and permission (4.23)."""
        with self.assertRaises(ValueError):
            change_venue_settings({'online_sales_paused': True},
                                  self.manager, 'Card machine down')
        self.assertFalse(get_settings().online_sales_paused)
