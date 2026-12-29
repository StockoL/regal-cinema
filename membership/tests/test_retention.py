from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.reconcile import forget_old_members, tidy_up, years_before
from membership.models import (MEMBERSHIP_LENGTH, MembershipPurchase,
                               MembershipTier)


class OldMemberTests(TestCase):
    """A membership bought stays linked to the customer for six years
    after it ends, then is kept only as a sales figure, as bookings are
    (architecture 4.30, 4.32)."""

    def setUp(self):
        self.customer = get_user_model().objects.create_user(
            'jo@example.com', 'a-long-pw-1')
        tier = MembershipTier.objects.create(name='Friend',
                                             annual_fee_pence=3000)
        self.purchase = MembershipPurchase.objects.create(
            user=self.customer, tier=tier, amount_paid_pence=3000,
            status=MembershipPurchase.Status.PAID,
            purchased_at=timezone.now(),
            expires_at=timezone.now() + MEMBERSHIP_LENGTH)

    def ended(self, **ago):
        ends = years_before(timezone.now(), 6) - timedelta(**ago)
        MembershipPurchase.objects.filter(pk=self.purchase.pk).update(
            purchased_at=ends - MEMBERSHIP_LENGTH, expires_at=ends)

    def test_one_ended_over_six_years_ago_loses_its_customer(self):
        self.ended(days=1)
        self.assertEqual(forget_old_members(), 1)
        self.purchase.refresh_from_db()
        self.assertIsNone(self.purchase.user)
        self.assertEqual(self.purchase.amount_paid_pence, 3000)

    def test_one_ended_under_six_years_ago_keeps_it(self):
        self.ended(days=-1)
        self.assertEqual(forget_old_members(), 0)
        self.purchase.refresh_from_db()
        self.assertEqual(self.purchase.user, self.customer)

    def test_running_twice_is_harmless(self):
        self.ended(days=1)
        forget_old_members()
        self.assertEqual(forget_old_members(), 0)

    def test_the_command_reports_it(self):
        self.ended(days=1)
        out = StringIO()
        call_command('reconcile_pending', stdout=out)
        self.assertIn('Removed the customer from 1 membership over six '
                      'years old.', out.getvalue())


class PrivacyPageMembershipTests(TestCase):
    """The privacy page says what's kept about a membership and for how
    long (architecture 4.30)."""

    def test_it_says_what_and_how_long(self):
        page = self.client.get(reverse('privacy'))
        self.assertContains(page, 'Your membership: the tier, when it '
                                  'ends, what you paid and any refund.')
        self.assertContains(page, 'six years after it ends')


class AbandonedPurchaseTests(TestCase):
    """A membership started but never paid for is cleared after seven
    days, as an unpaid booking is (architecture 4.30, 4.32)."""

    def setUp(self):
        self.customer = get_user_model().objects.create_user(
            'jo@example.com', 'a-long-pw-1')
        self.tier = MembershipTier.objects.create(name='Friend',
                                                  annual_fee_pence=3000)

    def started(self, days_ago, **fields):
        purchase = MembershipPurchase.objects.create(
            user=self.customer, tier=self.tier, amount_paid_pence=3000,
            **fields)
        MembershipPurchase.objects.filter(pk=purchase.pk).update(
            created_at=timezone.now() - timedelta(days=days_ago))
        return purchase

    def test_one_unpaid_for_over_a_week_is_cleared(self):
        self.started(days_ago=8)
        self.assertEqual(tidy_up()['memberships'], 1)
        self.assertFalse(MembershipPurchase.objects.exists())

    def test_one_started_this_week_stays(self):
        self.started(days_ago=6)
        self.assertEqual(tidy_up()['memberships'], 0)
        self.assertTrue(MembershipPurchase.objects.exists())

    def test_a_paid_or_refunded_one_is_never_cleared(self):
        for status in (MembershipPurchase.Status.PAID,
                       MembershipPurchase.Status.REFUNDED):
            self.started(days_ago=400, status=status,
                         purchased_at=timezone.now(),
                         expires_at=timezone.now())
        self.assertEqual(tidy_up()['memberships'], 0)
        self.assertEqual(MembershipPurchase.objects.count(), 2)

    def test_the_command_reports_it(self):
        self.started(days_ago=8)
        out = StringIO()
        call_command('reconcile_pending', stdout=out)
        self.assertIn('Removed 1 membership never paid for.',
                      out.getvalue())
