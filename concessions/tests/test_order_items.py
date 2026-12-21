from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from bookings.models import Booking
from bookings.tests.test_holds import make_screening
from concessions.models import OrderItem, Product


class OrderItemTests(TestCase):
    """Food and drink on a booking (architecture 4.3, 4.21)."""

    def setUp(self):
        screening, _ = make_screening()
        self.booking = Booking.objects.create(screening=screening,
                                              seat_count=1)
        self.product = Product.objects.create(
            name='Cola', price_pence=300, category=Product.Category.DRINK,
        )

    def item(self, quantity=2):
        return OrderItem.objects.create(
            booking=self.booking, product=self.product, quantity=quantity,
            unit_price_pence=300, vat_rate_percent=20,
        )

    def test_a_new_item_is_ordered(self):
        item = self.item()
        self.assertEqual(item.status, OrderItem.Status.ORDERED)
        self.assertEqual(str(item), '2 × Cola')

    def test_an_item_needs_at_least_one(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.item(quantity=0)

    def test_an_ordered_product_cant_be_deleted(self):
        self.item()
        with self.assertRaises(ProtectedError):
            self.product.delete()

    def test_a_booking_with_food_cant_be_deleted(self):
        self.item()
        with self.assertRaises(ProtectedError):
            self.booking.delete()
