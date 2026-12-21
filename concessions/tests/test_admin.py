from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from concessions.models import Product


class ProductAdminTests(TestCase):
    """A Manager looks after the menu in the admin (architecture 4.3)."""

    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser(
            email='manager@example.com', password='a-long-password'
        ))
        self.product = Product.objects.create(
            name='Cola', price_pence=300, category=Product.Category.DRINK,
            is_available=False,
        )

    def test_the_list_and_add_pages_load(self):
        for page in ('changelist', 'add'):
            with self.subTest(page=page):
                url = reverse(f'admin:concessions_product_{page}')
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_sold_out_today_cant_be_switched_here(self):
        """It's switched on the staff page, which all staff use."""
        response = self.client.post(
            reverse('admin:concessions_product_change',
                    args=[self.product.pk]),
            {'name': 'Cola, medium', 'price_pence': 300, 'category': 'drink',
             'vat_rate_percent': 20, 'allergens': '', 'is_active': 'on',
             'is_available': 'on'},
        )
        self.assertEqual(response.status_code, 302)
        self.product.refresh_from_db()
        self.assertEqual(self.product.name, 'Cola, medium')
        self.assertFalse(self.product.is_available)
