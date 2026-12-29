from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.models import Refund
from membership.models import (MEMBERSHIP_LENGTH, MembershipPurchase,
                               MembershipTier)
from payments.fake import FakeProvider

User = get_user_model()


class StaffMembershipRefundTests(TestCase):
    """Staff see a customer's memberships on their account page, and a
    manager can withdraw one there with a reason (journey 8,
    "Withdrawal"; architecture 4.22)."""

    def setUp(self):
        FakeProvider.reset()
        self.customer = User.objects.create_user('jo@example.com',
                                                 'a-long-pw-1')
        tier = MembershipTier.objects.create(name='Premium Friend',
                                             annual_fee_pence=6000)
        bought = timezone.now() - timedelta(days=2)
        self.purchase = MembershipPurchase.objects.create(
            user=self.customer, tier=tier, amount_paid_pence=6000,
            status=MembershipPurchase.Status.PAID, purchased_at=bought,
            expires_at=bought + MEMBERSHIP_LENGTH,
            stripe_payment_intent_id='pi_1')
        profile = self.customer.profile
        profile.membership_tier = tier
        profile.membership_expires_at = self.purchase.expires_at
        profile.save()
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.client.force_login(self.staff)
        self.page = (reverse('accounts_staff:customer')
                     + '?email=jo%40example.com')
        self.refund_url = reverse('accounts_staff:refund_membership',
                                  args=[self.purchase.pk])

    def join(self, group):
        self.staff.groups.add(Group.objects.get(name=group))

    def test_only_a_manager_holds_the_permission(self):
        manager = Group.objects.get(name='Manager')
        front = Group.objects.get(name='FrontOfHouse')
        self.assertTrue(manager.permissions.filter(
            codename='refund_membership').exists())
        self.assertFalse(front.permissions.filter(
            codename='refund_membership').exists())

    def test_the_customer_page_lists_their_memberships(self):
        self.join('FrontOfHouse')
        page = self.client.get(self.page)
        self.assertContains(page, 'Memberships (1)')
        self.assertContains(page, 'Premium Friend')
        self.assertContains(page, '£60.00')
        self.assertNotContains(page, self.refund_url)

    def test_a_manager_gets_the_refund_form(self):
        self.join('Manager')
        self.assertContains(self.client.get(self.page),
                            f'action="{self.refund_url}"')

    def test_a_manager_refunds_it_with_a_reason(self):
        self.join('Manager')
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.refund_url,
                                        {'reason': 'Changed their mind'},
                                        follow=True)
        self.assertRedirects(response, self.page)
        self.assertContains(response, 'Premium Friend membership refunded. '
                                      'The card gets £60.00 back.')
        self.purchase.refresh_from_db()
        self.assertEqual(self.purchase.status,
                         MembershipPurchase.Status.REFUNDED)
        self.assertEqual(Refund.objects.get().created_by, self.staff)

    def test_a_reason_is_needed(self):
        self.join('Manager')
        self.client.post(self.refund_url, {'reason': ' '})
        self.assertFalse(Refund.objects.exists())
        self.assertContains(self.client.get(self.page), 'Say why')

    def test_a_refusal_is_explained(self):
        self.join('Manager')
        self.purchase.purchased_at = timezone.now() - timedelta(days=30)
        self.purchase.save()
        self.client.post(self.refund_url, {'reason': 'Asked late'})
        self.assertFalse(Refund.objects.exists())
        self.assertContains(self.client.get(self.page),
                            'more than 14 days ago')

    def test_front_of_house_cant_refund(self):
        self.join('FrontOfHouse')
        response = self.client.post(self.refund_url,
                                    {'reason': 'Changed their mind'})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Refund.objects.exists())
