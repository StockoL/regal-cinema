from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from membership.models import MembershipTier


class SeedTiersTests(TestCase):
    """The two demo tiers come from a command run by hand, never a
    migration, since they're demo data for a fictional venue."""

    def seed(self):
        out = StringIO()
        call_command('seed_tiers', stdout=out)
        return out.getvalue()

    def test_it_makes_the_two_demo_tiers(self):
        self.seed()
        friend, premium = MembershipTier.objects.all()
        self.assertEqual(
            (friend.name, friend.annual_fee_pence,
             friend.priority_booking_hours, friend.ticket_discount_percent,
             friend.food_drink_discount_percent,
             friend.free_tickets_per_year),
            ('Friend', 3000, 48, 0, None, 0))
        self.assertEqual(
            (premium.name, premium.annual_fee_pence,
             premium.priority_booking_hours, premium.ticket_discount_percent,
             premium.food_drink_discount_percent,
             premium.free_tickets_per_year),
            ('Premium Friend', 6000, 72, 10, 10, 2))
        self.assertTrue(friend.is_active and premium.is_active)

    def test_running_it_again_changes_nothing(self):
        self.seed()
        MembershipTier.objects.filter(name='Friend').update(
            annual_fee_pence=3500)
        out = self.seed()
        self.assertEqual(MembershipTier.objects.count(), 2)
        self.assertEqual(
            MembershipTier.objects.get(name='Friend').annual_fee_pence, 3500)
        self.assertIn('already', out)
