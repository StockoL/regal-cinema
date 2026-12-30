from datetime import date, timedelta
from html import unescape

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.tests.test_views import text_of


class ReportsTestCase(TestCase):
    """A member of staff logged in, joined to a group by each test."""

    def setUp(self):
        self.staff = get_user_model().objects.create_user(
            'staff@example.com', 'a-long-pw-1', is_staff=True)
        self.client.force_login(self.staff)
        self.url = reverse('staff:reports')

    def join(self, group):
        self.staff.groups.add(Group.objects.get(name=group))

    def page(self, **params):
        return self.client.get(self.url, params)


class ReportsPageTests(ReportsTestCase):
    """The reports, for a date range, behind view_sales_dashboard (4.28,
    journey 17)."""

    def test_front_of_house_cant_see_the_reports(self):
        self.join('FrontOfHouse')
        self.assertEqual(self.page().status_code, 403)
        menu = text_of(self.client.get(
            reverse('staff:home')).content.decode())
        self.assertNotIn('Reports', menu)

    def test_a_manager_sees_the_last_30_days_by_default(self):
        self.join('Manager')
        response = self.page()
        today = timezone.localdate()
        self.assertEqual(
            (response.context['start'], response.context['end']),
            (today - timedelta(days=29), today))
        self.assertContains(response, f'value="{today.isoformat()}"')
        self.assertIn('Reports', text_of(self.client.get(
            reverse('staff:home')).content.decode()))

    def test_a_range_can_be_chosen(self):
        self.join('Manager')
        response = self.page(start='2026-12-01', end='2026-12-24')
        self.assertEqual(
            (response.context['start'], response.context['end']),
            (date(2026, 12, 1), date(2026, 12, 24)))
        self.assertIn('1 December 2026 to 24 December 2026',
                      text_of(response.content.decode()))

    def test_an_end_before_the_start_is_explained(self):
        self.join('Manager')
        response = self.page(start='2026-12-24', end='2026-12-01')
        self.assertEqual(response.status_code, 200)
        self.assertIn('The end has to be on or after the start.',
                      unescape(text_of(response.content.decode())))
        self.assertIsNone(response.context['start'])

    def test_a_date_that_isnt_one_is_explained(self):
        self.join('Manager')
        response = self.page(start='yesterday', end='2026-12-01')
        self.assertIn('Enter a date, such as 1 December 2026.',
                      text_of(response.content.decode()))
