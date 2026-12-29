from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from membership.models import MembershipPurchase, MembershipTier

User = get_user_model()


class MembershipPurchaseTests(TestCase):
    """One row for each membership bought, saying how the profile got
    its tier (journey 8, "Purchase"; architecture 4.4)."""

    def setUp(self):
        self.user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        self.friend = MembershipTier.objects.create(name='Friend',
                                                    annual_fee_pence=3000)

    def buy(self, **fields):
        return MembershipPurchase.objects.create(
            user=self.user, tier=self.friend, amount_paid_pence=3000,
            **fields)

    def test_a_purchase_starts_pending(self):
        purchase = self.buy(stripe_checkout_session_id='cs_fake_1')
        self.assertEqual(purchase.status, MembershipPurchase.Status.PENDING)
        self.assertIsNone(purchase.purchased_at)
        self.assertIsNone(purchase.expires_at)
        self.assertEqual(str(purchase), 'Friend for jo@example.com, pending')

    def test_a_purchase_records_when_it_was_started(self):
        """So one never paid for can be cleared after seven days, as the
        privacy page says of unpaid bookings (4.30)."""
        before = timezone.now()
        purchase = self.buy()
        self.assertGreaterEqual(purchase.created_at, before)
        self.assertLessEqual(purchase.created_at, timezone.now())

    def test_a_paid_purchase_needs_its_dates(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.buy(status=MembershipPurchase.Status.PAID)
        now = timezone.now()
        paid = self.buy(status=MembershipPurchase.Status.PAID,
                        purchased_at=now,
                        expires_at=now + timedelta(days=365))
        self.assertEqual(paid.status, 'paid')

    def test_one_checkout_session_pays_for_one_purchase(self):
        """The webhook finds what was paid for by its session (4.13)."""
        self.buy(stripe_checkout_session_id='cs_fake_1')
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.buy(stripe_checkout_session_id='cs_fake_1')
        self.buy()
        self.buy()

    def test_the_tier_bought_cant_be_deleted(self):
        self.buy()
        with self.assertRaises(ProtectedError):
            self.friend.delete()

    def test_a_deleted_account_leaves_its_purchases(self):
        """Under UK GDPR the account goes, and the sale stays with no
        one attached (4.21)."""
        purchase = self.buy()
        self.user.delete()
        purchase.refresh_from_db()
        self.assertIsNone(purchase.user)
        self.assertEqual(str(purchase), 'Friend for a deleted account, '
                                        'pending')
