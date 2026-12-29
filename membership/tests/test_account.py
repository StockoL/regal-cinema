from datetime import timedelta
from html import unescape

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.tests.test_views import text_of
from membership.models import MembershipTier

User = get_user_model()


class AccountMembershipTests(TestCase):
    """My bookings says where a customer's membership stands, and asks
    them to renew once it has ended (journey 8, "Lapsed")."""

    def setUp(self):
        self.user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        self.friend = MembershipTier.objects.create(name='Friend',
                                                    annual_fee_pence=3000)
        self.client.force_login(self.user)

    def member_until(self, expires_at):
        profile = self.user.profile
        profile.membership_tier = self.friend
        profile.membership_expires_at = expires_at
        profile.save()
        return timezone.localtime(expires_at)

    def page(self):
        return unescape(text_of(self.client.get(
            reverse('bookings:booking_list')).content.decode()))

    def test_a_member_sees_their_tier_and_end_date(self):
        ends = self.member_until(timezone.now() + timedelta(days=100))
        self.assertIn(f"You're a Friend until {ends.day} {ends:%B %Y}.",
                      self.page())

    def test_a_lapsed_member_is_asked_to_renew(self):
        ended = self.member_until(timezone.now() - timedelta(days=3))
        page = self.page()
        self.assertIn(f'Your Friend membership ended on {ended.day} '
                      f'{ended:%B %Y}.', page)
        self.assertIn('Renew your membership', page)
        self.assertIn('Nothing is taken automatically.', page)
        self.assertNotIn("You're a Friend", page)

    def test_someone_who_never_joined_gets_a_plain_link(self):
        page = self.page()
        self.assertIn('Membership: see the tiers', page)
        self.assertNotIn('Renew', page)
