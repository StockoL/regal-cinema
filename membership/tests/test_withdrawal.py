from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from bookings.models import Booking, Refund
from bookings.tests.test_views import make_future_screening
from membership.models import (MEMBERSHIP_LENGTH, MembershipPurchase,
                               MembershipTier)
from membership.services import WithdrawalRefused, withdraw_membership
from payments.fake import FakeProvider
from staff.models import AuditLogEntry
from venue.models import VenueSettings

User = get_user_model()


class WithdrawalTests(TestCase):
    """Staff can refund a membership in full within the withdrawal
    period if no booking has used it, and the profile goes back to what
    it was (journey 8, "Withdrawal"; architecture 4.22)."""

    def setUp(self):
        FakeProvider.reset()
        self.staff = User.objects.create_user('manager@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        self.tier = MembershipTier.objects.create(
            name='Premium Friend', annual_fee_pence=6000,
            ticket_discount_percent=10, priority_booking_hours=72)
        self.purchase = self.bought(days_ago=3)

    def bought(self, days_ago, starts=None):
        when = timezone.now() - timedelta(days=days_ago)
        expires = (starts or when) + MEMBERSHIP_LENGTH
        purchase = MembershipPurchase.objects.create(
            user=self.user, tier=self.tier, amount_paid_pence=6000,
            status=MembershipPurchase.Status.PAID, purchased_at=when,
            expires_at=expires, stripe_payment_intent_id=f'pi_{days_ago}')
        profile = self.user.profile
        profile.membership_tier = self.tier
        profile.membership_expires_at = expires
        profile.save()
        return purchase

    def withdraw(self, purchase=None, reason='Changed their mind'):
        with self.captureOnCommitCallbacks(execute=True):
            return withdraw_membership(purchase or self.purchase,
                                       self.staff, reason)

    def booked(self, **fields):
        screening = make_future_screening(
            public_onsale_at=timezone.now() - timedelta(days=1))
        fields.setdefault('status', Booking.Status.PAID)
        return Booking.objects.create(
            screening=screening, user=self.user,
            paid_at=timezone.now() - timedelta(hours=1),
            membership_tier_at_booking=self.tier, **fields)

    def test_an_unused_membership_is_refunded_and_reset(self):
        self.withdraw()
        self.purchase.refresh_from_db()
        self.assertEqual(self.purchase.status,
                         MembershipPurchase.Status.REFUNDED)
        refund = Refund.objects.get()
        self.assertEqual(refund.membership_purchase, self.purchase)
        self.assertEqual(refund.amount_pence, 6000)
        self.assertEqual(refund.stripe_payment_intent_id, 'pi_3')
        self.assertEqual(refund.created_by, self.staff)
        self.assertEqual(refund.status, Refund.Status.SUCCEEDED)
        profile = self.user.profile
        profile.refresh_from_db()
        self.assertIsNone(profile.membership_tier)
        self.assertIsNone(profile.membership_expires_at)
        entry = AuditLogEntry.objects.get()
        self.assertEqual(entry.action_type, AuditLogEntry.Action.REFUND)
        self.assertEqual(entry.actor, self.staff)
        self.assertEqual(entry.related_user, self.user)
        self.assertEqual(entry.reason, 'Changed their mind')

    def test_withdrawing_a_renewal_goes_back_to_the_year_before(self):
        first = self.purchase
        renewal = self.bought(days_ago=1, starts=first.expires_at)
        self.withdraw(renewal)
        profile = self.user.profile
        profile.refresh_from_db()
        self.assertEqual(profile.membership_tier, self.tier)
        self.assertEqual(profile.membership_expires_at, first.expires_at)

    def test_an_earlier_year_waits_for_the_renewal_after_it(self):
        self.bought(days_ago=1, starts=self.purchase.expires_at)
        with self.assertRaisesMessage(WithdrawalRefused, 'renewal'):
            self.withdraw()

    def test_its_too_late_after_the_withdrawal_period(self):
        VenueSettings.objects.filter(pk=1).update(withdrawal_days=2)
        with self.assertRaisesMessage(WithdrawalRefused, '2 days'):
            self.withdraw()
        self.assertFalse(Refund.objects.exists())

    def test_a_booking_with_its_discount_has_used_it(self):
        booking = self.booked(ticket_discount_percent=10)
        with self.assertRaisesMessage(WithdrawalRefused, booking.reference):
            self.withdraw()
        self.purchase.refresh_from_db()
        self.assertEqual(self.purchase.status,
                         MembershipPurchase.Status.PAID)

    def test_a_free_ticket_has_used_it(self):
        self.booked(free_ticket_used=True)
        with self.assertRaises(WithdrawalRefused):
            self.withdraw()

    def test_booking_before_general_sale_has_used_it(self):
        booking = self.booked()
        booking.screening.public_onsale_at = timezone.now()
        booking.screening.save()
        with self.assertRaises(WithdrawalRefused):
            self.withdraw()

    def test_a_booking_with_nothing_from_the_membership_hasnt(self):
        self.booked()
        self.withdraw()
        self.assertTrue(Refund.objects.exists())

    def test_a_cancelled_booking_doesnt_count(self):
        self.booked(ticket_discount_percent=10,
                    status=Booking.Status.CANCELLED)
        self.withdraw()
        self.assertTrue(Refund.objects.exists())

    def test_it_cant_be_refunded_twice(self):
        self.withdraw()
        with self.assertRaises(WithdrawalRefused):
            self.withdraw()
        self.assertEqual(Refund.objects.count(), 1)

    def test_a_reason_is_needed(self):
        with self.assertRaises(ValueError):
            self.withdraw(reason='  ')
        self.assertFalse(Refund.objects.exists())
