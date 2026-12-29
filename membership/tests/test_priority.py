from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from django.utils import timezone

from bookings.tests.test_views import make_future_screening
from membership.models import MembershipTier
from membership.services import can_book

User = get_user_model()


class CanBookTests(TestCase):
    """Who can book a screening before it goes on general sale
    (journey 9; architecture 4.18). The boundary is exact to the
    second."""

    def setUp(self):
        self.onsale = timezone.now() + timedelta(days=1)
        self.screening = make_future_screening(public_onsale_at=self.onsale)
        self.friend = MembershipTier.objects.create(
            name='Friend', annual_fee_pence=3000, priority_booking_hours=48)
        self.member = User.objects.create_user('jo@example.com',
                                               'a-long-pw-1')
        self.join(self.member, self.friend)
        self.public = User.objects.create_user('sam@example.com',
                                               'a-long-pw-1')

    def join(self, user, tier, days=100):
        profile = user.profile
        profile.membership_tier = tier
        profile.membership_expires_at = timezone.now() + timedelta(days=days)
        profile.save()

    def test_a_member_can_book_from_the_exact_second_their_window_opens(self):
        opens = self.onsale - timedelta(hours=48)
        self.assertFalse(can_book(self.member, self.screening,
                                  opens - timedelta(microseconds=1)))
        self.assertTrue(can_book(self.member, self.screening, opens))

    def test_a_non_member_waits_for_the_exact_public_on_sale(self):
        self.assertFalse(can_book(self.public, self.screening,
                                  self.onsale - timedelta(microseconds=1)))
        self.assertTrue(can_book(self.public, self.screening, self.onsale))

    def test_logged_out_visitors_wait_for_the_public_on_sale(self):
        visitor = AnonymousUser()
        self.assertFalse(can_book(visitor, self.screening,
                                  self.onsale - timedelta(seconds=1)))
        self.assertTrue(can_book(visitor, self.screening, self.onsale))

    def test_a_tier_without_priority_hours_waits_like_everyone(self):
        self.join(self.member, MembershipTier.objects.create(
            name='Supporter', annual_fee_pence=1000))
        self.assertFalse(can_book(self.member, self.screening,
                                  self.onsale - timedelta(seconds=1)))

    def test_a_lapsed_member_has_no_priority(self):
        self.join(self.member, self.friend, days=-1)
        self.assertFalse(can_book(self.member, self.screening,
                                  self.onsale - timedelta(hours=1)))

    def test_friends_only_screenings_never_open_to_the_public(self):
        self.screening.public_onsale_at = None
        self.screening.save()
        later = timezone.now() + timedelta(days=365)
        self.assertTrue(can_book(self.member, self.screening))
        self.assertFalse(can_book(self.public, self.screening, later))
        self.assertFalse(can_book(AnonymousUser(), self.screening, later))
