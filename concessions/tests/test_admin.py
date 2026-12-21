from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from concessions.models import Product, StockMovement
from concessions.services import record_movement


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


class StockMovementAdminTests(TestCase):
    """The stock ledger can be read in the admin but not changed there,
    since every movement goes through the Food and drink page and is
    audit-logged (4.3, 4.9)."""

    def setUp(self):
        manager = get_user_model().objects.create_user(
            'manager@example.com', 'a-long-password', is_staff=True,
        )
        manager.groups.add(Group.objects.get(name='Manager'))
        self.client.force_login(manager)
        beer = Product.objects.create(name='Craft beer', price_pence=550,
                                      category=Product.Category.DRINK)
        self.movement = record_movement(beer, 'restock', 24, manager)

    def test_a_manager_can_read_the_ledger(self):
        response = self.client.get(
            reverse('admin:concessions_stockmovement_changelist'))
        self.assertContains(response, 'Craft beer')
        self.assertContains(response, 'manager@example.com')
        view = self.client.get(reverse(
            'admin:concessions_stockmovement_change',
            args=[self.movement.pk]))
        self.assertEqual(view.status_code, 200)
        self.assertNotContains(view, 'name="_save"')

    def test_nothing_can_be_added_changed_or_deleted_here(self):
        pk = self.movement.pk
        add = reverse('admin:concessions_stockmovement_add')
        self.assertEqual(self.client.get(add).status_code, 403)
        change = reverse('admin:concessions_stockmovement_change',
                         args=[pk])
        self.client.post(change, {'quantity': 99})
        delete = reverse('admin:concessions_stockmovement_delete', args=[pk])
        self.assertEqual(self.client.post(delete, {'post': 'yes'})
                         .status_code, 403)
        self.assertEqual(StockMovement.objects.get().quantity, 24)
