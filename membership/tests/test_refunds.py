from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse

from accounts.models import get_system_user
from bookings.models import Booking, Refund
from bookings.services import retry_refund
from bookings.tests.test_holds import make_screening
from membership.models import MembershipPurchase, MembershipTier
from payments.fake import FakeProvider
from staff.models import AuditLogEntry

User = get_user_model()


class MembershipRefundTests(TestCase):
    """A refund is for a booking or for a membership, never both and
    never neither (4.2, 4.21; journey 8, "Withdrawal")."""

    def setUp(self):
        FakeProvider.reset()
        self.user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        friend = MembershipTier.objects.create(name='Friend',
                                               annual_fee_pence=3000)
        self.purchase = MembershipPurchase.objects.create(
            user=self.user, tier=friend, amount_paid_pence=3000,
            stripe_payment_intent_id='pi_member')

    def refund(self, **fields):
        fields.setdefault('membership_purchase', self.purchase)
        return Refund.objects.create(
            amount_pence=3000, reason='Changed their mind',
            stripe_payment_intent_id='pi_member',
            created_by=get_system_user(), **fields)

    def test_a_refund_can_be_for_a_membership(self):
        refund = self.refund()
        self.assertIsNone(refund.booking)
        self.assertEqual(refund.paid_for, 'Friend membership')
        self.assertEqual(refund.customer, self.user)
        self.assertEqual(str(refund), '3000p refund for Friend membership')

    def test_a_booking_refund_still_names_its_booking(self):
        screening, _ = make_screening()
        booking = Booking.objects.create(screening=screening, user=self.user)
        refund = self.refund(membership_purchase=None, booking=booking)
        self.assertEqual(refund.paid_for, booking.reference)
        self.assertEqual(refund.customer, self.user)

    def test_it_must_be_for_exactly_one_thing(self):
        screening, _ = make_screening()
        booking = Booking.objects.create(screening=screening)
        for fields in ({'membership_purchase': None},
                       {'booking': booking}):
            with self.subTest(fields=fields), self.assertRaises(
                    IntegrityError), transaction.atomic():
                self.refund(**fields)

    def test_a_refunded_purchase_cant_be_deleted(self):
        self.refund()
        with self.assertRaises(ProtectedError):
            self.purchase.delete()

    def test_a_failed_one_is_shown_to_staff_and_can_be_sent_again(self):
        refund = self.refund(status=Refund.Status.FAILED,
                             error='Card closed')
        staff = User.objects.create_user('staff@example.com', 'a-long-pw-1',
                                         is_staff=True)
        staff.groups.add(Group.objects.get(name='Manager'))
        self.client.force_login(staff)
        page = self.client.get(reverse('bookings_staff:attention'))
        self.assertContains(page, 'Friend membership')
        retry_refund(refund, staff)
        refund.refresh_from_db()
        self.assertEqual(refund.status, Refund.Status.SUCCEEDED)
        entry = AuditLogEntry.objects.get(action_type='refund')
        self.assertIsNone(entry.related_booking)
        self.assertEqual(entry.related_user, self.user)
