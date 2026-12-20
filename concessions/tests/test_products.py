from django.core.exceptions import ValidationError
from django.test import TestCase

from concessions.models import Product


class ProductTests(TestCase):
    """What the bar sells (architecture 4.3)."""

    def test_a_new_product_is_on_sale_at_the_standard_rate(self):
        product = Product.objects.create(
            name='Classic popcorn', price_pence=450,
            category=Product.Category.SNACK,
        )
        self.assertEqual(product.vat_rate_percent, 20)
        self.assertIsNone(product.min_age)
        self.assertTrue(product.is_available)
        self.assertTrue(product.is_active)
        self.assertEqual(str(product), 'Classic popcorn')

    def test_a_vat_rate_over_100_is_refused(self):
        product = Product(name='Cola', price_pence=300,
                          category=Product.Category.DRINK,
                          vat_rate_percent=120)
        with self.assertRaises(ValidationError):
            product.full_clean()

    def test_drinks_are_listed_before_snacks(self):
        for name, category in [('Popcorn', 'snack'), ('Cola', 'drink')]:
            Product.objects.create(name=name, price_pence=300,
                                   category=category)
        self.assertEqual(
            [product.name for product in Product.objects.all()],
            ['Cola', 'Popcorn'],
        )
