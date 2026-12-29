from django.db import IntegrityError, transaction
from django.test import TestCase

from membership.models import MembershipTier


class MembershipTierTests(TestCase):
    """A paid Friends scheme in tiers, each with its fee and benefits
    (journey 8, "View tiers"; architecture 4.4, 4.18)."""

    def test_a_tier_holds_its_fee_and_benefits(self):
        tier = MembershipTier.objects.create(
            name='Premium Friend', annual_fee_pence=6000,
            priority_booking_hours=72, ticket_discount_percent=10,
            food_drink_discount_percent=10, free_tickets_per_year=2,
            description='Book first, and save on tickets and food.',
        )
        tier.refresh_from_db()
        self.assertEqual(str(tier), 'Premium Friend')
        self.assertEqual(tier.annual_fee_pence, 6000)
        self.assertEqual(tier.free_tickets_per_year, 2)

    def test_an_entry_tier_needs_only_a_name_and_fee(self):
        tier = MembershipTier.objects.create(name='Friend',
                                             annual_fee_pence=3000)
        self.assertEqual(tier.priority_booking_hours, 0)
        self.assertEqual(tier.ticket_discount_percent, 0)
        self.assertIsNone(tier.food_drink_discount_percent)
        self.assertEqual(tier.free_tickets_per_year, 0)
        self.assertEqual(tier.description, '')

    def test_tiers_list_cheapest_first(self):
        MembershipTier.objects.create(name='Premium Friend',
                                      annual_fee_pence=6000)
        MembershipTier.objects.create(name='Friend', annual_fee_pence=3000)
        self.assertEqual([str(t) for t in MembershipTier.objects.all()],
                         ['Friend', 'Premium Friend'])

    def test_two_tiers_cant_share_a_name(self):
        MembershipTier.objects.create(name='Friend', annual_fee_pence=3000)
        with self.assertRaises(IntegrityError):
            MembershipTier.objects.create(name='Friend',
                                          annual_fee_pence=4000)

    def test_a_discount_cant_pass_100_percent(self):
        """The database refuses it, so a typo can't make tickets pay
        the customer."""
        for field in ('ticket_discount_percent',
                      'food_drink_discount_percent'):
            with self.subTest(field=field), self.assertRaises(
                    IntegrityError):
                with transaction.atomic():
                    MembershipTier.objects.create(
                        name=field, annual_fee_pence=3000, **{field: 101})

    def test_a_tier_is_on_sale_until_it_is_retired(self):
        """A tier that's been bought can't be deleted, so a Manager
        takes it off sale instead. Its members keep it until their
        membership ends."""
        tier = MembershipTier.objects.create(name='Friend',
                                             annual_fee_pence=3000)
        self.assertTrue(tier.is_active)
        tier.is_active = False
        tier.save()
        tier.refresh_from_db()
        self.assertFalse(tier.is_active)
