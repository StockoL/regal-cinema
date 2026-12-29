import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from bookings.models import StripeEvent
from membership.models import (MEMBERSHIP_LENGTH, MembershipPurchase,
                               MembershipTier)
from membership.services import confirm_membership
from payments.fake import FakeProvider

User = get_user_model()


def completed(session_id, event_id='evt_1', payment_status='paid',
              payment_intent='pi_1', amount=3000):
    return {
        'id': event_id, 'type': 'checkout.session.completed',
        'data': {'object': {
            'id': session_id, 'payment_status': payment_status,
            'payment_intent': payment_intent, 'amount_total': amount,
            'client_reference_id': 'MEMBER-1',
        }},
    }


class ConfirmSetUp(TestCase):

    def setUp(self):
        self.user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        self.friend = MembershipTier.objects.create(name='Friend',
                                                    annual_fee_pence=3000)
        self.purchase = MembershipPurchase.objects.create(
            user=self.user, tier=self.friend, amount_paid_pence=3000,
            stripe_checkout_session_id='cs_fake_9',
        )

    def profile(self):
        self.user.profile.refresh_from_db()
        return self.user.profile

    def member_until(self, expires_at):
        profile = self.user.profile
        profile.membership_tier = self.friend
        profile.membership_expires_at = expires_at
        profile.save()


class ConfirmMembershipTests(ConfirmSetUp):
    """Stripe's confirmation is what makes a membership (journey 8,
    "Purchase"; architecture 4.4, 4.13, 4.18)."""

    def test_payment_marks_it_paid_and_sets_the_profile(self):
        before = timezone.now()
        confirm_membership(self.purchase, 'pi_1', 3000)
        self.purchase.refresh_from_db()
        self.assertEqual(self.purchase.status, MembershipPurchase.Status.PAID)
        self.assertEqual(self.purchase.stripe_payment_intent_id, 'pi_1')
        self.assertGreaterEqual(self.purchase.purchased_at, before)
        self.assertEqual(self.purchase.expires_at,
                         self.purchase.purchased_at + MEMBERSHIP_LENGTH)
        profile = self.profile()
        self.assertEqual(profile.current_tier(), self.friend)
        self.assertEqual(profile.membership_expires_at,
                         self.purchase.expires_at)

    def test_the_amount_recorded_is_what_was_charged(self):
        confirm_membership(self.purchase, 'pi_1', 2900)
        self.purchase.refresh_from_db()
        self.assertEqual(self.purchase.amount_paid_pence, 2900)

    def test_confirming_again_changes_nothing(self):
        """However many times Stripe tells us, one year is added."""
        confirm_membership(self.purchase, 'pi_1', 3000)
        expires = self.profile().membership_expires_at
        confirm_membership(self.purchase, 'pi_1', 3000)
        self.assertEqual(self.profile().membership_expires_at, expires)

    def test_renewing_early_runs_on_from_the_current_expiry(self):
        """Renewing a month early loses nothing (agreed 29 December)."""
        current_end = timezone.now() + timedelta(days=30)
        self.member_until(current_end)
        confirm_membership(self.purchase, 'pi_1', 3000)
        self.purchase.refresh_from_db()
        self.assertEqual(self.purchase.expires_at,
                         current_end + MEMBERSHIP_LENGTH)
        self.assertEqual(self.profile().membership_expires_at,
                         current_end + MEMBERSHIP_LENGTH)

    def test_renewing_after_it_lapsed_starts_from_now(self):
        self.member_until(timezone.now() - timedelta(days=10))
        confirm_membership(self.purchase, 'pi_1', 3000)
        self.purchase.refresh_from_db()
        self.assertEqual(self.purchase.expires_at,
                         self.purchase.purchased_at + MEMBERSHIP_LENGTH)


class MembershipWebhookTests(ConfirmSetUp):
    """The same webhook that confirms bookings confirms memberships, by
    the session that was paid (4.13 step 5)."""

    url = '/payments/webhook/'

    def send(self, event):
        payload = json.dumps(event).encode()
        return self.client.post(
            self.url, payload, content_type='application/json',
            HTTP_STRIPE_SIGNATURE=FakeProvider.sign(payload),
        )

    def test_a_paid_session_confirms_its_membership(self):
        self.assertEqual(self.send(completed('cs_fake_9')).status_code, 200)
        self.assertEqual(self.profile().current_tier(), self.friend)
        self.assertTrue(StripeEvent.objects.filter(event_id='evt_1')
                        .exists())

    def test_an_unpaid_session_grants_nothing(self):
        self.send(completed('cs_fake_9', payment_status='unpaid'))
        self.assertIsNone(self.profile().current_tier())
        self.purchase.refresh_from_db()
        self.assertEqual(self.purchase.status, 'pending')

    def test_the_same_payment_reported_twice_adds_one_year(self):
        self.send(completed('cs_fake_9'))
        expires = self.profile().membership_expires_at
        self.send(completed('cs_fake_9'))
        self.send(completed('cs_fake_9', event_id='evt_2'))
        self.assertEqual(self.profile().membership_expires_at, expires)

    def test_a_session_for_nothing_we_know_is_recorded_and_ignored(self):
        self.assertEqual(self.send(completed('cs_unknown')).status_code, 200)
        self.assertIsNone(self.profile().current_tier())
