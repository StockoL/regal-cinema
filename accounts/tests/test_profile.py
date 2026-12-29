from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from accounts.models import Profile
from membership.models import MembershipTier

User = get_user_model()


class ProfileTests(TestCase):
    """Every account has a profile holding its membership, made with the
    account so signing up stays one form (4.5, 4.16)."""

    def setUp(self):
        self.user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        self.friend = MembershipTier.objects.create(name='Friend',
                                                    annual_fee_pence=3000)

    def join(self, expires_in):
        profile = self.user.profile
        profile.membership_tier = self.friend
        profile.membership_expires_at = timezone.now() + expires_in
        profile.save()
        return profile

    def test_signing_up_makes_a_profile_with_no_membership(self):
        profile = Profile.objects.get(user=self.user)
        self.assertIsNone(profile.membership_tier)
        self.assertIsNone(profile.membership_expires_at)
        self.assertIsNone(profile.current_tier())

    def test_a_membership_counts_until_it_expires(self):
        self.assertEqual(self.join(timedelta(days=30)).current_tier(),
                         self.friend)

    def test_an_expired_membership_doesnt(self):
        """Validity is the expiry date, never a staff judgement
        (journey 8)."""
        self.assertIsNone(self.join(timedelta(seconds=-1)).current_tier())

    def test_it_ends_at_the_moment_of_expiry(self):
        profile = self.join(timedelta(days=1))
        self.assertIsNone(
            profile.current_tier(now=profile.membership_expires_at))
        self.assertEqual(
            profile.current_tier(
                now=profile.membership_expires_at - timedelta(seconds=1)),
            self.friend,
        )

    def test_a_tier_held_by_a_member_cant_be_deleted(self):
        self.join(timedelta(days=30))
        with self.assertRaises(ProtectedError):
            self.friend.delete()

    def test_deleting_the_account_deletes_its_profile(self):
        pk = self.user.pk
        self.user.delete()
        self.assertFalse(Profile.objects.filter(user_id=pk).exists())


class ExistingAccountsTests(TestCase):
    """Accounts made before profiles existed are given one by a data
    migration."""

    def test_an_account_without_a_profile_gets_one(self):
        from importlib import import_module

        from django.apps import apps
        migration = import_module(
            'accounts.migrations.0007_give_existing_users_profiles')
        user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        Profile.objects.filter(user=user).delete()
        migration.give_existing_users_profiles(apps, None)
        migration.give_existing_users_profiles(apps, None)
        self.assertEqual(Profile.objects.filter(user=user).count(), 1)
