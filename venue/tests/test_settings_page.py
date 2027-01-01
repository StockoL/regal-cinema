from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from bookings.tests.test_views import text_of
from staff.models import AuditLogEntry
from venue.models import get_settings


class VenueSettingsPageTests(TestCase):
    """Managers change the venue settings on their own page, with a
    reason, and every change is logged (architecture 4.23; wireframe
    17)."""

    def setUp(self):
        self.url = reverse('venue_staff:settings')
        self.manager = get_user_model().objects.create_user(
            'manager@example.com', 'a-long-pw-1', is_staff=True,
        )
        self.manager.groups.add(Group.objects.get(name='Manager'))
        self.client.force_login(self.manager)

    def form(self, **changes):
        venue = get_settings()
        data = {
            'seat_hold_minutes': venue.seat_hold_minutes,
            'online_sales_close_minutes': venue.online_sales_close_minutes,
            'trailer_minutes': venue.trailer_minutes,
            'turnaround_minutes': venue.turnaround_minutes,
            'max_tickets_per_booking': venue.max_tickets_per_booking,
            'cancellation_cutoff_hours': venue.cancellation_cutoff_hours,
            'cancellation_fee': '0.00',
            'withdrawal_days': venue.withdrawal_days,
            'gift_voucher_min_pounds': venue.gift_voucher_min_pounds,
            'gift_voucher_max_pounds': venue.gift_voucher_max_pounds,
            'food_order_cutoff_minutes': venue.food_order_cutoff_minutes,
            'bar_collection_minutes_before':
                venue.bar_collection_minutes_before,
            'table_service_default': 'on',
            'phone': venue.phone,
            'address': venue.address,
            'opening_hours': venue.opening_hours,
            'reason': 'Longer holds for the festival',
        }
        data.update(changes)
        return {key: value for key, value in data.items()
                if value is not None}

    def test_front_of_house_cant_open_it(self):
        """They can pause online sales, but nothing else here (4.9)."""
        staff = get_user_model().objects.create_user(
            'foh@example.com', 'a-long-pw-1', is_staff=True,
        )
        staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.post(self.url, self.form(seat_hold_minutes=12))
        self.assertEqual(get_settings().seat_hold_minutes, 10)

    def test_it_shows_each_group_with_the_current_values(self):
        response = self.client.get(self.url)
        text = text_of(response.content.decode())
        for heading in ('Booking', 'Cancellations and refunds',
                        'Gift vouchers', 'Food and drink', 'Venue details'):
            with self.subTest(heading=heading):
                self.assertContains(response, f'<legend class="legend">'
                                              f'{heading}</legend>')
        self.assertIn('Seat hold length', text)
        self.assertContains(response, 'name="seat_hold_minutes" value="10"')
        self.assertContains(response, 'name="cancellation_fee" value="0.00"')
        self.assertContains(response, 'name="table_service_default"')
        self.assertContains(response, 'checked')

    def test_each_venue_detail_says_where_customers_see_it(self):
        text = text_of(self.client.get(self.url).content.decode())
        self.assertEqual(text.count('Shown in the footer and on the '
                                    'cancellation page.'), 2)

    def test_pausing_online_sales_is_left_to_its_own_page(self):
        response = self.client.get(self.url)
        self.assertNotContains(response, 'name="online_sales_paused"')
        self.assertContains(response,
                            f'href="{reverse("venue_staff:online_sales")}"')

    def test_a_change_is_saved_and_logged(self):
        response = self.client.post(self.url, self.form(
            seat_hold_minutes='12', cancellation_fee='1.50',
        ), follow=True)
        self.assertRedirects(response, self.url)
        venue = get_settings()
        self.assertEqual((venue.seat_hold_minutes,
                          venue.cancellation_fee_pence), (12, 150))
        self.assertContains(response, 'Saved: seat hold length and '
                                      'cancellation fee.')
        entry = AuditLogEntry.objects.get()
        self.assertEqual(entry.actor, self.manager)
        self.assertIn('Reason: Longer holds for the festival', entry.reason)

    def test_turning_seat_delivery_off_is_saved(self):
        self.client.post(self.url, self.form(table_service_default=None))
        self.assertFalse(get_settings().table_service_default)

    def test_saving_with_nothing_changed_says_so(self):
        response = self.client.post(self.url, self.form(), follow=True)
        self.assertContains(response, 'Nothing was changed.')
        self.assertFalse(AuditLogEntry.objects.exists())

    def test_a_reason_is_needed(self):
        response = self.client.post(self.url, self.form(
            seat_hold_minutes='12', reason=' ',
        ))
        self.assertContains(response, 'Say why, so the log explains it '
                                      'later.')
        self.assertContains(response, 'aria-invalid="true"')
        self.assertEqual(get_settings().seat_hold_minutes, 10)

    def test_a_value_outside_the_rules_says_why(self):
        response = self.client.post(self.url, self.form(
            seat_hold_minutes='31', withdrawal_days='7',
        ))
        self.assertContains(response, 'A hold lasts from 1 to 30 minutes.')
        self.assertEqual(get_settings().withdrawal_days, 14)
        self.assertFalse(AuditLogEntry.objects.exists())

    def test_a_missing_number_says_what_to_enter(self):
        response = self.client.post(self.url, self.form(
            trailer_minutes='', phone='',
        ))
        self.assertContains(response, 'Enter a whole number, 0 or more.')
        self.assertContains(response, 'Enter the box office phone number.')

    def test_the_largest_voucher_cant_be_below_the_smallest(self):
        response = self.client.post(self.url, self.form(
            gift_voucher_min_pounds='50', gift_voucher_max_pounds='20',
        ))
        self.assertContains(response, 'The largest gift voucher must be at '
                                      'least the smallest.')

    def test_the_fee_is_pounds_and_pence(self):
        for fee in ('-1', '1.505', 'lots'):
            with self.subTest(fee=fee):
                response = self.client.post(self.url,
                                            self.form(cancellation_fee=fee))
                self.assertContains(response, 'aria-invalid="true"')
        self.assertEqual(get_settings().cancellation_fee_pence, 0)

    def test_the_staff_menu_links_here(self):
        response = self.client.get(reverse('staff:home'))
        self.assertContains(response, f'href="{self.url}"')
