from datetime import timedelta
from html import unescape

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from django.utils import timezone

from bookings.models import SeatHold
from bookings.tests.test_views import (
    TicketTypesTests, make_future_screening, text_of,
)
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


class PriorityBookingPageTests(TestCase):
    """Before a screening opens to someone, its seat page says when it
    will, and no step lets them hold seats (journey 9, "Not eligible",
    "Friends only")."""

    def setUp(self):
        self.page = TicketTypesTests('setUp')
        self.page.client = self.client
        self.page.setUp()
        self.screening = self.page.screening
        self.onsale = timezone.localtime(timezone.now() + timedelta(days=3))
        self.screening.date_time = timezone.now() + timedelta(days=10)
        self.screening.public_onsale_at = self.onsale
        self.screening.save()
        self.friend = MembershipTier.objects.create(
            name='Friend', annual_fee_pence=3000, priority_booking_hours=48)

    def text(self):
        return unescape(text_of(self.client.get(
            self.page.seats_url).content.decode()))

    def test_the_public_are_told_when_friends_and_everyone_can_book(self):
        friends = self.onsale - timedelta(hours=48)
        page = self.text()
        self.assertIn(
            f'Friends can book from {friends:%A} {friends.day} '
            f'{friends:%B} at {friends:%H:%M}, open to all from '
            f'{self.onsale:%A} {self.onsale.day} {self.onsale:%B} at '
            f'{self.onsale:%H:%M}.', page)
        self.assertNotIn('Tick the seats you want', page)
        self.assertContains(self.client.get(self.page.seats_url),
                            'href="/membership/"')

    def test_once_friends_can_book_the_public_are_told_so(self):
        self.screening.public_onsale_at = timezone.now() + timedelta(hours=1)
        self.screening.save()
        self.assertIn('Friends can book now, open to all from', self.text())

    def test_a_friends_only_screening_says_so(self):
        self.screening.public_onsale_at = None
        self.screening.save()
        page = self.text()
        self.assertIn('Friends only.', page)
        self.assertNotIn('open to all', page)

    def test_a_member_in_their_window_gets_the_seat_map(self):
        user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        profile = user.profile
        profile.membership_tier = self.friend
        profile.membership_expires_at = timezone.now() + timedelta(days=99)
        profile.save()
        self.screening.public_onsale_at = timezone.now() + timedelta(hours=1)
        self.screening.save()
        self.client.force_login(user)
        self.assertIn('Tick the seats you want', self.text())

    def test_seats_cant_be_chosen_by_posting(self):
        response = self.client.post(self.page.seats_url, {
            'seats': [seat.pk for seat in self.page.seats]})
        self.assertNotEqual(response.status_code, 302)

    def test_seats_cant_be_held_by_posting_the_ticket_step(self):
        response = self.page.submit()
        self.assertRedirects(response, self.page.seats_url)
        self.assertFalse(SeatHold.objects.exists())
