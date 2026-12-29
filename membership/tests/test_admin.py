from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from membership.models import MembershipPurchase, MembershipTier

User = get_user_model()


class MembershipAdminTests(TestCase):
    """A Manager sets up the tiers in the admin and can read what's
    been bought, which only the payment webhook and the refund action
    change (4.4, 4.9)."""

    def setUp(self):
        self.manager = User.objects.create_user(
            'manager@example.com', 'a-long-password', is_staff=True)
        self.manager.groups.add(Group.objects.get(name='Manager'))
        self.client.force_login(self.manager)
        self.friend = MembershipTier.objects.create(name='Friend',
                                                    annual_fee_pence=3000)
        self.purchase = MembershipPurchase.objects.create(
            user=self.manager, tier=self.friend, amount_paid_pence=3000)

    def url(self, model, page, *args):
        return reverse(f'admin:membership_{model}_{page}', args=args)

    def test_a_manager_adds_a_tier(self):
        response = self.client.post(self.url('membershiptier', 'add'), {
            'name': 'Premium Friend', 'annual_fee_pence': 6000,
            'priority_booking_hours': 72, 'ticket_discount_percent': 10,
            'food_drink_discount_percent': 10, 'free_tickets_per_year': 2,
            'description': '', 'is_active': 'on',
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            MembershipTier.objects.filter(name='Premium Friend').exists())

    def test_the_tier_list_shows_fee_and_whether_on_sale(self):
        response = self.client.get(self.url('membershiptier', 'changelist'))
        self.assertContains(response, 'Friend')
        self.assertContains(response, '3000')

    def test_a_tier_is_retired_not_deleted(self):
        delete = self.url('membershiptier', 'delete', self.friend.pk)
        self.assertEqual(self.client.post(delete, {'post': 'yes'})
                         .status_code, 403)
        self.assertTrue(MembershipTier.objects.filter(pk=self.friend.pk)
                        .exists())

    def test_purchases_can_be_read_but_not_changed(self):
        listing = self.client.get(
            self.url('membershippurchase', 'changelist'))
        self.assertContains(listing, 'manager@example.com')
        view = self.client.get(
            self.url('membershippurchase', 'change', self.purchase.pk))
        self.assertEqual(view.status_code, 200)
        self.assertNotContains(view, 'name="_save"')
        self.assertEqual(self.client.get(
            self.url('membershippurchase', 'add')).status_code, 403)
        self.assertEqual(self.client.post(
            self.url('membershippurchase', 'delete', self.purchase.pk),
            {'post': 'yes'}).status_code, 403)

    def test_front_of_house_cant_see_either(self):
        self.manager.groups.set([Group.objects.get(name='FrontOfHouse')])
        for model in ('membershiptier', 'membershippurchase'):
            with self.subTest(model=model):
                self.assertEqual(self.client.get(
                    self.url(model, 'changelist')).status_code, 403)
