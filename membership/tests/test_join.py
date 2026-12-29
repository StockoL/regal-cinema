from datetime import timedelta
from html import unescape

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.tests.test_views import text_of
from membership.models import MembershipPurchase, MembershipTier
from membership.services import MembershipRefused, start_membership_checkout
from payments.fake import FakeProvider

User = get_user_model()


class JoinSetUp(TestCase):

    def setUp(self):
        FakeProvider.reset()
        self.user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        self.friend = MembershipTier.objects.create(name='Friend',
                                                    annual_fee_pence=3000)
        self.premium = MembershipTier.objects.create(name='Premium Friend',
                                                     annual_fee_pence=6000)

    def member_of(self, tier, days=40):
        profile = self.user.profile
        profile.membership_tier = tier
        profile.membership_expires_at = timezone.now() + timedelta(days=days)
        profile.save()

    def start(self, tier):
        return start_membership_checkout(
            self.user, tier, success_url='https://example.com/back',
            cancel_url='https://example.com/cancelled')


class StartMembershipCheckoutTests(JoinSetUp):
    """Joining opens Stripe's page for the tier's fee, with a pending
    purchase, and grants nothing until Stripe confirms payment
    (journey 8, "Purchase"; 4.4, 4.13, 4.18)."""

    def test_it_opens_a_session_for_the_fee_with_a_pending_purchase(self):
        session = self.start(self.friend)
        purchase = MembershipPurchase.objects.get()
        self.assertEqual(purchase.status, MembershipPurchase.Status.PENDING)
        self.assertEqual(purchase.user, self.user)
        self.assertEqual(purchase.tier, self.friend)
        self.assertEqual(purchase.amount_paid_pence, 3000)
        self.assertEqual(purchase.stripe_checkout_session_id, session.id)
        sent = FakeProvider.sessions[session.id]
        self.assertEqual(sent['amount_pence'], 3000)
        self.assertEqual(sent['description'], 'Friend membership, one year')
        self.assertEqual(sent['success_url'], 'https://example.com/back')

    def test_nothing_is_granted_before_payment(self):
        self.start(self.friend)
        self.user.profile.refresh_from_db()
        self.assertIsNone(self.user.profile.current_tier())

    def test_joining_twice_reuses_the_purchase_and_its_session(self):
        """A double click mustn't open two payments."""
        first = self.start(self.friend)
        second = self.start(self.friend)
        self.assertEqual(first.id, second.id)
        self.assertEqual(MembershipPurchase.objects.count(), 1)

    def test_a_session_that_ran_out_is_replaced(self):
        first = self.start(self.friend)
        FakeProvider.expire(first.id)
        second = self.start(self.friend)
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(MembershipPurchase.objects.get()
                         .stripe_checkout_session_id, second.id)

    def test_a_fee_changed_since_is_charged_as_it_is_now(self):
        self.start(self.friend)
        MembershipTier.objects.filter(pk=self.friend.pk).update(
            annual_fee_pence=3500)
        self.friend.refresh_from_db()
        session = self.start(self.friend)
        self.assertEqual(session.amount_pence, 3500)
        self.assertEqual(MembershipPurchase.objects.get().amount_paid_pence,
                         3500)

    def test_a_tier_off_sale_cant_be_bought(self):
        MembershipTier.objects.filter(pk=self.friend.pk).update(
            is_active=False)
        self.friend.refresh_from_db()
        with self.assertRaisesMessage(MembershipRefused,
                                      "That membership isn't on sale."):
            self.start(self.friend)
        self.assertFalse(MembershipPurchase.objects.exists())

    def test_a_member_can_renew_their_own_tier(self):
        self.member_of(self.friend)
        self.start(self.friend)
        self.assertTrue(MembershipPurchase.objects.exists())

    def test_a_member_cant_switch_tier_until_theirs_ends(self):
        self.member_of(self.friend)
        with self.assertRaisesMessage(
                MembershipRefused, "You're a Friend until"):
            self.start(self.premium)
        self.assertFalse(MembershipPurchase.objects.exists())

    def test_once_it_has_ended_any_tier_can_be_bought(self):
        self.member_of(self.friend, days=-1)
        self.start(self.premium)
        self.assertEqual(MembershipPurchase.objects.get().tier, self.premium)


class JoinViewTests(JoinSetUp):
    """The Join and Renew buttons on the membership page."""

    def url(self, tier):
        return reverse('membership:join', args=[tier.pk])

    def page(self, query=''):
        response = self.client.get(f'/membership/{query}')
        return unescape(text_of(response.content.decode()))

    def test_joining_sends_the_customer_to_stripe(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url(self.friend))
        self.assertEqual(response.status_code, 303)
        self.assertTrue(response['Location'].startswith(
            'https://checkout.example.com/'))
        sent = FakeProvider.sessions[
            MembershipPurchase.objects.get().stripe_checkout_session_id]
        self.assertTrue(sent['success_url'].endswith(
            '/membership/?payment=checking'))
        self.assertTrue(sent['cancel_url'].endswith(
            '/membership/?payment=not-completed'))

    def test_a_logged_out_visitor_logs_in_first(self):
        response = self.client.post(self.url(self.friend))
        self.assertRedirects(
            response, f"{reverse('accounts:login')}?next=/membership/",
            fetch_redirect_response=False)
        self.assertFalse(MembershipPurchase.objects.exists())

    def test_it_only_takes_a_post(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url(self.friend)).status_code,
                         405)

    def test_a_refusal_is_explained_on_the_page(self):
        self.member_of(self.friend)
        self.client.force_login(self.user)
        response = self.client.post(self.url(self.premium), follow=True)
        self.assertIn("You can change tier once it ends.",
                      unescape(text_of(response.content.decode())))

    def test_the_provider_being_down_is_explained(self):
        FakeProvider.fail_checkout = True
        self.client.force_login(self.user)
        response = self.client.post(self.url(self.friend), follow=True)
        self.assertIn("We couldn't reach the payment provider. Nothing has "
                      "been charged, so please try again.",
                      unescape(text_of(response.content.decode())))

    def test_each_tier_has_a_join_button_for_a_signed_in_customer(self):
        self.client.force_login(self.user)
        page = self.page()
        self.assertIn('Join as Friend', page)
        self.assertIn('Join as Premium Friend', page)
        self.assertNotIn('Log in to join', page)

    def test_a_member_is_offered_renewal_of_their_own_tier_only(self):
        self.member_of(self.friend)
        self.client.force_login(self.user)
        page = self.page()
        self.assertIn('Renew Friend', page)
        self.assertNotIn('Join as Premium Friend', page)
        self.assertIn('You can change tier once yours ends.', page)

    def test_coming_back_from_stripe_says_its_being_checked(self):
        """Never success because the customer came back (4.13)."""
        self.client.force_login(self.user)
        page = self.page('?payment=checking')
        self.assertIn("We're checking your payment. Your membership starts "
                      "as soon as Stripe confirms it.", page)
        self.assertNotIn("You're a", page)

    def test_leaving_stripe_without_paying_says_so(self):
        self.client.force_login(self.user)
        self.assertIn('No payment was taken, so you can try again.',
                      self.page('?payment=not-completed'))
