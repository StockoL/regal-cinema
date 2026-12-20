from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from bookings.tests.test_holds import make_screening
from concessions.models import Product
from concessions.services import food_orders_closed, menu
from venue.models import get_settings


class MenuTests(TestCase):
    """What the food step offers (journey 3, "Browse products" and
    "Sold out")."""

    def product(self, name, **fields):
        return Product.objects.create(name=name, price_pence=300,
                                      category='drink', **fields)

    def test_the_menu_leaves_out_sold_out_and_retired_products(self):
        self.product('Cola')
        self.product('House wine, glass', is_available=False)
        self.product('Lager', is_active=False)
        self.assertEqual([p.name for p in menu()], ['Cola'])


class FoodCutoffTests(TestCase):
    """Orders close a set time before the start (journey 3, "Order
    cutoff"; 4.23)."""

    def setUp(self):
        self.screening, _ = make_screening()
        self.venue = get_settings()

    def starts_in(self, minutes):
        self.screening.date_time = timezone.now() + timedelta(
            minutes=minutes
        )

    def test_orders_are_open_before_the_cutoff(self):
        self.starts_in(91)
        self.assertFalse(food_orders_closed(self.screening, self.venue))

    def test_orders_close_at_the_cutoff(self):
        self.starts_in(90)
        self.assertTrue(food_orders_closed(self.screening, self.venue))

    def test_the_cutoff_is_the_venues_to_set(self):
        self.venue.food_order_cutoff_minutes = 30
        self.starts_in(60)
        self.assertFalse(food_orders_closed(self.screening, self.venue))
