from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from bookings.tests.test_holds import make_screening

User = get_user_model()


class StaffAreaTests(TestCase):
    """The staff area has its own path and login page, apart from the
    customer site (architecture 4.9)."""

    url = reverse('staff:home')
    login = reverse('staff:login')

    def staff(self, group='FrontOfHouse'):
        user = User.objects.create_user('staff@example.com', 'a-long-pw-1',
                                        is_staff=True)
        user.groups.add(Group.objects.get(name=group))
        return user

    def test_the_addresses_are_under_staff(self):
        self.assertEqual((self.url, self.login), ('/staff/', '/staff/login/'))

    def test_a_visitor_is_sent_to_the_staff_login(self):
        response = self.client.get(self.url)
        self.assertRedirects(response, f'{self.login}?next={self.url}')

    def test_staff_pages_look_different_from_the_customer_site(self):
        """Their own colours and the name alone for a logo, which leads
        back to the staff area."""
        self.client.force_login(self.staff('Manager'))
        for name in ('staff:home', 'bookings_staff:check_in',
                     'bookings_staff:screening_list',
                     'bookings_staff:attention',
                     'bookings_staff:cancellation_list',
                     'accounts_staff:customer', 'venue_staff:online_sales'):
            with self.subTest(name=name):
                page = self.client.get(reverse(name))
                self.assertContains(page, '<html lang="en-GB" '
                                          'data-area="staff">')
                self.assertContains(page, 'img/brand/wordmark.svg')
                self.assertNotContains(page, 'img/brand/lockup.svg')
                self.assertContains(page, f'staff-brand" href="{self.url}"')
        self.assertNotContains(self.client.get('/'), 'data-area')

    def test_a_customer_is_refused(self):
        self.client.force_login(
            User.objects.create_user('customer@example.com', 'a-long-pw-1')
        )
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_staff_log_in_on_their_own_page_and_land_in_the_staff_area(self):
        self.staff()
        page = self.client.get(self.login)
        self.assertContains(page, 'Staff log in')
        response = self.client.post(self.login, {
            'username': 'staff@example.com', 'password': 'a-long-pw-1',
        })
        self.assertRedirects(response, self.url)

    def test_a_customer_cant_log_in_on_the_staff_page(self):
        User.objects.create_user('customer@example.com', 'a-long-pw-1')
        response = self.client.post(self.login, {
            'username': 'customer@example.com', 'password': 'a-long-pw-1',
        })
        self.assertContains(response, 'only for staff accounts')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_the_home_page_offers_only_the_tools_staff_may_use(self):
        """Code asks for a permission, never a role (4.9)."""
        self.client.force_login(self.staff('FrontOfHouse'))
        self.assertNotContains(self.client.get(self.url), 'Venue settings')
        User.objects.all().delete()
        self.client.force_login(self.staff('Manager'))
        self.assertContains(self.client.get(self.url), 'Venue settings')

    def menu(self, name='staff:home'):
        html = self.client.get(reverse(name)).content.decode()
        start = html.index('<nav class="staff-menu')
        return html[start:html.index('</nav>', start)]

    def test_the_menu_has_only_the_tools_staff_may_use(self):
        """A permission, never a role (4.9)."""
        user = self.staff('FrontOfHouse')
        self.client.force_login(user)
        self.assertIn(reverse('bookings_staff:check_in'), self.menu())
        self.assertNotIn('Venue settings', self.menu())
        user.groups.clear()
        self.assertNotIn('Check-in', self.menu())

    def test_the_menu_marks_the_current_page(self):
        self.client.force_login(self.staff('Manager'))
        url = reverse('bookings_staff:check_in')
        menu = self.menu('bookings_staff:check_in')
        self.assertIn(f'<a href="{url}" aria-current="page">', menu)
        self.assertEqual(menu.count('aria-current'), 1)

    def test_food_and_drink_is_offered_to_those_who_serve_it(self):
        """serve_orders, never a role (4.9)."""
        user = self.staff('FrontOfHouse')
        self.client.force_login(user)
        url = reverse('concessions_staff:products')
        self.assertIn(url, self.menu())
        self.assertContains(self.client.get(self.url), url)
        user.groups.clear()
        self.assertNotIn(url, self.menu())
        self.assertNotContains(self.client.get(self.url), url)

    def test_the_menu_marks_food_and_drink_when_open(self):
        self.client.force_login(self.staff('FrontOfHouse'))
        url = reverse('concessions_staff:products')
        menu = self.menu('concessions_staff:products')
        self.assertIn(f'<a href="{url}" aria-current="page">', menu)

    def test_a_screenings_lists_sit_under_guest_lists_in_the_menu(self):
        """Both are reached from the screenings list."""
        self.client.force_login(self.staff('FrontOfHouse'))
        screening, _ = make_screening()
        url = reverse('bookings_staff:screening_list')
        for name in ('bookings_staff:guest_list',
                     'concessions_staff:service_list'):
            with self.subTest(page=name):
                html = self.client.get(
                    reverse(name, args=[screening.pk])
                ).content.decode()
                self.assertIn(f'<a href="{url}" aria-current="true">', html)

    def test_the_customer_menu_is_left_out(self):
        self.client.force_login(self.staff())
        page = self.client.get(self.url)
        self.assertNotContains(page, 'aria-label="Main"')
        self.assertNotContains(page, reverse('bookings:booking_list'))
        self.assertContains(page, reverse('accounts:logout'))

    def test_the_login_page_has_no_menu(self):
        self.assertNotContains(self.client.get(self.login), 'staff-menu"')

    def test_no_customer_page_links_to_the_staff_area(self):
        for url in ('/', reverse('accounts:login'),
                    reverse('accounts:register')):
            with self.subTest(url=url):
                self.assertNotContains(self.client.get(url), 'href="/staff/')
