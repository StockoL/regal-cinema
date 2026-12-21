from html import unescape

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from bookings.tests.test_views import text_of
from concessions.models import Product
from concessions.services import menu, set_sold_out

User = get_user_model()


class SoldOutTests(TestCase):
    """Front of House mark an item sold out for today, which takes it
    off the online menu until they put it back on sale (journey 3,
    "Sold out"; 4.3)."""

    def setUp(self):
        self.beer = Product.objects.create(name='Craft beer',
                                           price_pence=550, category='drink')

    def test_a_sold_out_item_leaves_the_menu(self):
        set_sold_out(self.beer, True)
        self.assertNotIn(self.beer, menu())

    def test_putting_it_back_on_sale_returns_it(self):
        set_sold_out(self.beer, True)
        set_sold_out(self.beer, False)
        self.assertIn(self.beer, menu())


class SoldOutPageTests(TestCase):
    """The staff page that lists what's on sale, with the switch."""

    def setUp(self):
        self.beer = Product.objects.create(name='Craft beer',
                                           price_pence=550, category='drink')
        self.url = reverse('concessions_staff:products')
        self.switch_url = reverse('concessions_staff:set_sold_out',
                                  args=[self.beer.pk])
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(self.staff)

    def test_the_address_is_under_staff_concessions(self):
        self.assertEqual(self.url, '/staff/concessions/products/')

    def test_each_item_shows_whether_it_is_on_sale(self):
        Product.objects.create(name='Salted popcorn', price_pence=450,
                               category='snack', is_available=False)
        response = self.client.get(self.url)
        for words in ('Craft beer', '£5.50', 'On sale', 'Mark sold out',
                      'Salted popcorn', 'Sold out', 'Put back on sale'):
            with self.subTest(words=words):
                self.assertContains(response, words)

    def test_a_retired_item_is_left_out(self):
        Product.objects.create(name='Old crisps', price_pence=100,
                               category='snack', is_active=False)
        self.assertNotContains(self.client.get(self.url), 'Old crisps')

    def test_marking_sold_out_switches_it_and_returns_to_it(self):
        response = self.client.post(self.switch_url, {'sold_out': 'yes'})
        self.assertRedirects(response, f'{self.url}#product-{self.beer.pk}',
                             fetch_redirect_response=False)
        self.beer.refresh_from_db()
        self.assertFalse(self.beer.is_available)
        page = unescape(text_of(self.client.get(self.url).content.decode()))
        self.assertIn("Craft beer is sold out. It's off the online menu "
                      "until you put it back on sale.", page)

    def test_putting_back_on_sale_switches_it_back(self):
        Product.objects.filter(pk=self.beer.pk).update(is_available=False)
        self.client.post(self.switch_url, {'sold_out': 'no'})
        self.beer.refresh_from_db()
        self.assertTrue(self.beer.is_available)
        page = self.client.get(self.url)
        self.assertContains(page, 'Craft beer is back on the online menu.')

    def test_it_says_which_way_to_switch_so_a_double_tap_does_no_harm(self):
        self.client.post(self.switch_url, {'sold_out': 'yes'})
        self.client.post(self.switch_url, {'sold_out': 'yes'})
        self.beer.refresh_from_db()
        self.assertFalse(self.beer.is_available)

    def test_switching_only_takes_a_post(self):
        self.assertEqual(self.client.get(self.switch_url).status_code, 405)

    def test_both_need_serve_orders(self):
        """Checked by permission, never by role (4.9)."""
        self.staff.groups.clear()
        self.assertEqual(self.client.get(self.url).status_code, 403)
        response = self.client.post(self.switch_url, {'sold_out': 'yes'})
        self.assertEqual(response.status_code, 403)
