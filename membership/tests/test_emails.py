from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.utils import timezone

from bookings.models import OutboundEmail
from membership.models import MembershipPurchase, MembershipTier
from membership.services import confirm_membership

User = get_user_model()


class ConfirmationEmailTests(TestCase):
    """A customer is told their membership is paid, once, and only
    after it's saved (journey 8, "Purchase"; architecture 4.2)."""

    def setUp(self):
        self.user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        self.friend = MembershipTier.objects.create(name='Friend',
                                                    annual_fee_pence=3000)
        self.purchase = MembershipPurchase.objects.create(
            user=self.user, tier=self.friend, amount_paid_pence=3000,
            stripe_checkout_session_id='cs_fake_9',
        )

    def test_it_names_the_tier_the_price_and_the_end_date(self):
        with self.captureOnCommitCallbacks(execute=True):
            confirm_membership(self.purchase, 'pi_1', 3000)
        self.purchase.refresh_from_db()
        sent, = mail.outbox
        self.assertEqual(sent.to, ['jo@example.com'])
        self.assertEqual(sent.subject, "You're a Friend of Regal Cinema")
        ends = timezone.localtime(self.purchase.expires_at)
        self.assertIn(f'{ends.day} {ends:%B %Y}', sent.body)
        self.assertIn('£30.00', sent.body)
        self.assertIn("never renews by itself", sent.body)
        email = OutboundEmail.objects.get()
        self.assertEqual(email.kind,
                         OutboundEmail.Kind.MEMBERSHIP_CONFIRMATION)
        self.assertEqual(email.status, OutboundEmail.Status.SENT)

    def test_nothing_is_sent_before_the_payment_is_saved(self):
        with self.captureOnCommitCallbacks(execute=False):
            confirm_membership(self.purchase, 'pi_1', 3000)
        self.assertEqual(mail.outbox, [])
        self.assertEqual(OutboundEmail.objects.get().status,
                         OutboundEmail.Status.QUEUED)

    def test_the_same_payment_reported_twice_sends_one(self):
        with self.captureOnCommitCallbacks(execute=True):
            confirm_membership(self.purchase, 'pi_1', 3000)
            confirm_membership(self.purchase, 'pi_1', 3000)
        self.assertEqual(len(mail.outbox), 1)
