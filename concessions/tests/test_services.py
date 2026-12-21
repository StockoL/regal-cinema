from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from bookings.models import Booking
from bookings.tests.test_holds import make_screening
from concessions.models import Product
from concessions.services import (
    FoodOrderError,
    food_orders_closed,
    menu,
    set_food_order,
)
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


class SetFoodOrderTests(TestCase):
    """Choosing how many of each item (journey 3, "Add" and "Adjust")."""

    def setUp(self):
        screening, _ = make_screening()
        self.booking = Booking.objects.create(screening=screening,
                                              seat_count=1)
        self.cola = Product.objects.create(
            name='Cola', price_pence=300, category='drink',
        )
        self.crisps = Product.objects.create(
            name='Crisps', price_pence=150, category='snack',
            vat_rate_percent=0,
        )

    def order(self):
        return [(i.product.name, i.quantity, i.unit_price_pence,
                 i.vat_rate_percent)
                for i in self.booking.order_items.order_by('product__name')]

    def test_each_item_keeps_the_price_and_vat_of_the_moment(self):
        set_food_order(self.booking, {self.cola.pk: 2, self.crisps.pk: 1})
        self.cola.price_pence = 350
        self.cola.save()
        self.assertEqual(self.order(), [('Cola', 2, 300, 20),
                                        ('Crisps', 1, 150, 0)])

    def test_choosing_again_replaces_the_order(self):
        set_food_order(self.booking, {self.cola.pk: 2, self.crisps.pk: 1})
        set_food_order(self.booking, {self.cola.pk: 3, self.crisps.pk: 0})
        self.assertEqual(self.order(), [('Cola', 3, 300, 20)])

    def test_more_than_ten_of_one_item_is_refused(self):
        with self.assertRaisesMessage(FoodOrderError, 'up to 10'):
            set_food_order(self.booking, {self.cola.pk: 11})
        self.assertEqual(self.order(), [])

    def test_an_item_off_the_menu_is_refused(self):
        self.cola.is_available = False
        self.cola.save()
        with self.assertRaisesMessage(FoodOrderError, 'Cola'):
            set_food_order(self.booking, {self.cola.pk: 1})
