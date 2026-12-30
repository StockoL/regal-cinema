from datetime import date, datetime, timedelta
from html import unescape

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking
from bookings.tests.test_holds import make_screening
from bookings.tests.test_views import text_of
from staff.reports import takings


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


def paid(screening, when, card, voucher=0, status=Booking.Status.PAID):
    """A booking paid at a local time, for the money reports."""
    return Booking.objects.create(
        screening=screening, status=status, amount_charged_pence=card,
        voucher_applied_pence=voucher,
        paid_at=timezone.make_aware(datetime(*when)))


class TakingsTests(ReportsTestCase):
    """Takings by the day, week and month they were paid, from what each
    booking stored when it was paid (journey 17, "Live revenue")."""

    def setUp(self):
        super().setUp()
        screening, _ = make_screening()
        paid(screening, (2026, 12, 1, 10, 0), 1550)
        paid(screening, (2026, 12, 1, 23, 30), 900, voucher=650)
        # Refunded later, but the money was taken on the 2nd.
        paid(screening, (2026, 12, 2, 12, 0), 1000,
             status=Booking.Status.REFUNDED)
        # Paid wholly by voucher, so the card took nothing.
        paid(screening, (2026, 12, 8, 9, 0), None, voucher=1200)
        paid(screening, (2026, 11, 30, 23, 59), 5000)  # Before the range.
        Booking.objects.create(screening=screening)  # Never paid.

    def test_each_day_with_takings_has_a_row(self):
        rows = takings(date(2026, 12, 1), date(2026, 12, 31), 'day')
        self.assertEqual(
            [(row['period'], row['bookings'], row['card'], row['voucher'],
              row['total']) for row in rows],
            [(date(2026, 12, 1), 2, 2450, 650, 3100),
             (date(2026, 12, 2), 1, 1000, 0, 1000),
             (date(2026, 12, 8), 1, 0, 1200, 1200)])

    def test_weeks_start_on_monday_and_months_on_the_first(self):
        weeks = takings(date(2026, 12, 1), date(2026, 12, 31), 'week')
        self.assertEqual([(row['period'], row['total']) for row in weeks],
                         [(date(2026, 11, 30), 4100),
                          (date(2026, 12, 7), 1200)])
        months = takings(date(2026, 11, 1), date(2026, 12, 31), 'month')
        self.assertEqual([(row['period'], row['total']) for row in months],
                         [(date(2026, 11, 1), 5000),
                          (date(2026, 12, 1), 5300)])

    def test_the_page_shows_each_period_and_the_totals(self):
        self.join('Manager')
        page = text_of(self.page(start='2026-12-01',
                                 end='2026-12-31').content.decode())
        for text in ('Takings', 'Tue 1 Dec 2026', 'Week of 7 Dec 2026',
                     'December 2026', '£31.00', '£53.00', '£34.50',
                     '£18.50'):
            with self.subTest(text):
                self.assertIn(text, page)
