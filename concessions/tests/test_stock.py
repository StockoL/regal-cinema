from django.contrib.auth import get_user_model
from django.db.models import ProtectedError
from django.test import TestCase

from concessions.models import Product, StockMovement

User = get_user_model()


class StockMovementTests(TestCase):
    """Stock is a ledger of movements, never a counter (architecture
    4.3)."""

    def setUp(self):
        self.beer = Product.objects.create(name='Craft beer',
                                           price_pence=550, category='drink')
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)

    def move(self, quantity, reason=StockMovement.Reason.RESTOCK):
        return StockMovement.objects.create(
            product=self.beer, quantity=quantity, reason=reason,
            created_by=self.staff,
        )

    def test_a_movement_records_who_what_and_when(self):
        movement = self.move(24)
        self.assertEqual(
            (movement.product, movement.quantity, movement.reason,
             movement.created_by),
            (self.beer, 24, 'restock', self.staff),
        )
        self.assertIsNotNone(movement.created_at)

    def test_waste_is_a_negative_movement(self):
        self.assertEqual(self.move(-2, StockMovement.Reason.WASTE).quantity,
                         -2)

    def test_the_reasons_are_restock_waste_and_count(self):
        self.assertEqual(StockMovement.Reason.values,
                         ['restock', 'waste', 'count'])

    def test_a_product_with_movements_cant_be_deleted(self):
        """Its history has value: retire it with is_active (4.21)."""
        self.move(24)
        with self.assertRaises(ProtectedError):
            self.beer.delete()

    def test_a_staff_account_with_movements_cant_be_deleted(self):
        """Staff are deactivated, never deleted, so the ledger always
        names a real person (4.21)."""
        self.move(24)
        with self.assertRaises(ProtectedError):
            self.staff.delete()

    def test_it_reads_as_the_change(self):
        self.assertEqual(str(self.move(24)), 'Craft beer +24, restock')
        self.assertEqual(str(self.move(-2, StockMovement.Reason.WASTE)),
                         'Craft beer -2, waste')
