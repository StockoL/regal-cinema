from django.test import TestCase
from django.urls import reverse

from bookings.models import Booking
from bookings.tests import test_views
from concessions.models import Product


class FoodStepTests(TestCase):
    """The optional food and drink step, between the tickets and the
    order check (journey 3, "Browse products" and "Skip"; 4.3)."""

    def setUp(self):
        test = test_views.TicketTypesTests('setUp')
        test.client = self.client
        test.setUp()
        test.submit()
        self.booking = Booking.objects.get()
        self.url = reverse('bookings:booking_food',
                           args=[self.booking.reference])

    def test_the_menu_shows_each_product_with_its_price(self):
        Product.objects.create(name='Cola', price_pence=300,
                               category='drink')
        Product.objects.create(name='House wine, glass', price_pence=600,
                               category='drink', is_available=False)
        text = test_views.text_of(self.client.get(self.url).content.decode())
        self.assertIn('Cola £3.00', ' '.join(text.split()))
        self.assertNotIn('House wine', text)

    def test_skipping_goes_on_to_the_order_check(self):
        checkout = reverse('bookings:booking_checkout',
                           args=[self.booking.reference])
        self.assertContains(self.client.get(self.url), f'href="{checkout}"')

    def test_the_step_links_back_to_change_seats_or_tickets(self):
        seats = reverse('bookings:screening_seats',
                        args=[self.booking.screening.pk])
        response = self.client.get(self.url)
        self.assertContains(response, 'Change seats or tickets')
        self.assertContains(response, f'href="{seats}"')

    def test_nobody_else_can_see_the_step(self):
        self.client.logout()
        self.client.cookies.clear()
        self.assertEqual(self.client.get(self.url).status_code, 404)
