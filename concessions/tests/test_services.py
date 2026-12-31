from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from bookings.models import Booking
from bookings.tests.test_holds import make_screening
from concessions.models import Product
from concessions.services import (
    FoodOrderError,
    drop_unavailable_food,
    food_orders_closed,
    fulfilment_choices,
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


def future_screening():
    """A screening tomorrow, well before food orders close."""
    screening, _ = make_screening()
    screening.date_time = timezone.now() + timedelta(days=1)
    screening.save()
    return screening


class SetFoodOrderTests(TestCase):
    """Choosing how many of each item (journey 3, "Add" and "Adjust")."""

    def setUp(self):
        self.booking = Booking.objects.create(screening=future_screening(),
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
        set_food_order(self.booking, {self.cola.pk: 2, self.crisps.pk: 1},
                       'bar')
        self.cola.price_pence = 350
        self.cola.save()
        self.assertEqual(self.order(), [('Cola', 2, 300, 20),
                                        ('Crisps', 1, 150, 0)])

    def test_choosing_again_replaces_the_order(self):
        set_food_order(self.booking, {self.cola.pk: 2, self.crisps.pk: 1},
                       'bar')
        set_food_order(self.booking, {self.cola.pk: 3, self.crisps.pk: 0},
                       'bar')
        self.assertEqual(self.order(), [('Cola', 3, 300, 20)])

    def test_more_than_ten_of_one_item_is_refused(self):
        with self.assertRaisesMessage(FoodOrderError, 'up to 10'):
            set_food_order(self.booking, {self.cola.pk: 11}, 'bar')
        self.assertEqual(self.order(), [])

    def test_an_item_off_the_menu_is_refused(self):
        self.cola.is_available = False
        self.cola.save()
        with self.assertRaisesMessage(FoodOrderError, 'Cola'):
            set_food_order(self.booking, {self.cola.pk: 1}, 'bar')


class FulfilmentTests(TestCase):
    """Brought to the seats or collected from the bar, chosen once for
    the booking (journey 3, "Seat or bar" and "Seat delivery off")."""

    def setUp(self):
        self.screening = future_screening()
        self.booking = Booking.objects.create(screening=self.screening,
                                              seat_count=1)
        self.cola = Product.objects.create(name='Cola', price_pence=300,
                                           category='drink')

    def test_the_choice_is_kept_on_the_booking(self):
        set_food_order(self.booking, {self.cola.pk: 1}, 'seat')
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.food_fulfilment, 'seat')

    def test_food_needs_a_choice(self):
        with self.assertRaisesMessage(FoodOrderError, 'from the bar'):
            set_food_order(self.booking, {self.cola.pk: 1}, '')
        self.assertFalse(self.booking.order_items.exists())

    def test_seat_delivery_isnt_offered_when_its_off(self):
        self.screening.table_service_enabled = False
        self.screening.save()
        self.assertEqual(fulfilment_choices(self.screening), ['bar'])
        with self.assertRaisesMessage(FoodOrderError, 'collect it'):
            set_food_order(self.booking, {self.cola.pk: 1}, 'seat')

    def test_food_is_refused_once_orders_close(self):
        """Journey 3, "Order cutoff": a page left open past the cutoff
        can't still send an order."""
        self.screening.date_time = timezone.now() + timedelta(minutes=60)
        self.screening.save()
        with self.assertRaisesMessage(FoodOrderError, '90 minutes before'):
            set_food_order(self.booking, {self.cola.pk: 1}, 'bar')
        self.assertFalse(self.booking.order_items.exists())

    def test_no_food_leaves_the_choice_blank(self):
        set_food_order(self.booking, {self.cola.pk: 1}, 'seat')
        set_food_order(self.booking, {self.cola.pk: 0}, 'seat')
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.food_fulfilment, '')


class DropUnavailableFoodTests(TestCase):
    """Pressing Pay rechecks the food, as it may have sold out or orders
    closed since it was added (journey 3, "Sold out" and "Order
    cutoff")."""

    def setUp(self):
        self.screening = future_screening()
        self.booking = Booking.objects.create(screening=self.screening,
                                              seat_count=1)
        self.cola = Product.objects.create(name='Cola', price_pence=300,
                                           category='drink')
        self.crisps = Product.objects.create(name='Crisps', price_pence=150,
                                             category='snack')
        set_food_order(self.booking, {self.cola.pk: 1, self.crisps.pk: 2},
                       'seat')

    def left(self):
        return [i.product.name for i in self.booking.order_items.all()]

    def test_a_sold_out_item_is_taken_off_and_named(self):
        self.cola.is_available = False
        self.cola.save()
        [reason] = drop_unavailable_food(self.booking)
        self.assertEqual(str(reason), "Sorry, Cola has sold out, so we've "
                                      'taken it off your order.')
        self.assertEqual(reason.reason, 'sold_out')
        self.assertEqual(reason.product, self.cola)
        self.assertEqual(self.left(), ['Crisps'])

    def test_once_orders_close_all_the_food_comes_off(self):
        self.screening.date_time = timezone.now() + timedelta(minutes=60)
        self.screening.save()
        [reason] = drop_unavailable_food(self.booking)
        self.assertIn("so we've taken the food off your order", str(reason))
        self.assertEqual(reason.reason, 'closed_since')
        self.assertEqual(self.left(), [])
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.food_fulfilment, '')

    def test_food_still_available_is_left_alone(self):
        self.assertEqual(drop_unavailable_food(self.booking), [])
        self.assertEqual(sorted(self.left()), ['Cola', 'Crisps'])
