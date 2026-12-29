from datetime import timedelta
from html import unescape

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.models import SeatHold
from bookings.tests import test_views
from bookings.tests.test_views import make_future_screening, text_of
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
        self.page = test_views.TicketTypesTests('setUp')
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

    def test_a_member_waiting_is_told_their_own_time(self):
        premium = MembershipTier.objects.create(
            name='Premium Friend', annual_fee_pence=6000,
            priority_booking_hours=60)
        user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        profile = user.profile
        profile.membership_tier = premium
        profile.membership_expires_at = timezone.now() + timedelta(days=99)
        profile.save()
        self.client.force_login(user)
        theirs = self.onsale - timedelta(hours=60)
        self.assertIn(
            f'Friends can book from {theirs:%A} {theirs.day} '
            f'{theirs:%B} at {theirs:%H:%M}', self.text())

    def test_seats_cant_be_chosen_by_posting(self):
        response = self.client.post(self.page.seats_url, {
            'seats': [seat.pk for seat in self.page.seats]})
        self.assertNotEqual(response.status_code, 302)

    def test_seats_cant_be_held_by_posting_the_ticket_step(self):
        response = self.page.submit()
        self.assertRedirects(response, self.page.seats_url)
        self.assertFalse(SeatHold.objects.exists())


class PriorityListingTests(TestCase):
    """A screening not yet open to someone stays listed, greyed, with a
    label saying when it opens that links to membership (journey 9,
    "Not eligible", "Friends only"; architecture 4.18)."""

    def setUp(self):
        start = (timezone.localtime() + timedelta(days=5)).replace(
            hour=19, minute=30, second=0, microsecond=0)
        self.onsale = start - timedelta(days=1)
        self.screening = make_future_screening(
            date_time=start, public_onsale_at=self.onsale)
        self.friends = self.onsale - timedelta(hours=24)
        self.friend = MembershipTier.objects.create(
            name='Friend', annual_fee_pence=3000, priority_booking_hours=24)
        self.list_url = (reverse('screenings:screening_list')
                         + f'?date={start.date().isoformat()}')
        self.film_url = (reverse('screenings:film_detail',
                                 args=[self.screening.film.slug])
                         + f'?date={start.date().isoformat()}')
        self.seats_url = reverse('bookings:screening_seats',
                                 args=[self.screening.pk])

    def text(self, url):
        return unescape(text_of(self.client.get(url).content.decode()))

    def test_whats_on_says_when_friends_can_book(self):
        page = self.client.get(self.list_url).content.decode()
        self.assertIn(f'Friends from {self.friends:%a} {self.friends.day} '
                      f'{self.friends:%b} {self.friends:%H:%M}',
                      self.text(self.list_url))
        self.assertIn('data-state="priority"', page)
        self.assertIn('href="/membership/"', page)
        self.assertNotIn(f'href="{self.seats_url}"', page)

    def test_once_friends_can_book_the_label_gives_the_public_date(self):
        self.friend.priority_booking_hours = 24 * 30
        self.friend.save()
        self.assertIn(f'Open to all {self.onsale:%a} {self.onsale.day} '
                      f'{self.onsale:%b} {self.onsale:%H:%M}',
                      self.text(self.list_url))

    def test_a_friends_only_screening_is_labelled_so(self):
        self.screening.public_onsale_at = None
        self.screening.save()
        self.assertIn('Friends only', self.text(self.list_url))

    def test_a_member_in_their_window_gets_the_usual_link(self):
        user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        profile = user.profile
        profile.membership_tier = self.friend
        profile.membership_expires_at = timezone.now() + timedelta(days=99)
        profile.save()
        self.friend.priority_booking_hours = 24 * 30
        self.friend.save()
        self.client.force_login(user)
        page = self.client.get(self.list_url).content.decode()
        self.assertIn(f'href="{self.seats_url}"', page)
        self.assertNotIn('data-state="priority"', page)

    def test_a_member_waiting_is_given_their_own_time(self):
        premium = MembershipTier.objects.create(
            name='Premium Friend', annual_fee_pence=6000,
            priority_booking_hours=48)
        user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        profile = user.profile
        profile.membership_tier = premium
        profile.membership_expires_at = timezone.now() + timedelta(days=99)
        profile.save()
        self.client.force_login(user)
        theirs = self.onsale - timedelta(hours=48)
        label = (f'Friends from {theirs:%a} {theirs.day} {theirs:%b} '
                 f'{theirs:%H:%M}')
        self.assertIn(label, self.text(self.list_url))
        self.assertIn(label, self.text(self.film_url))

    def test_the_film_page_gives_the_label_in_place_of_the_button(self):
        page = self.client.get(self.film_url).content.decode()
        self.assertIn(f'Friends from {self.friends:%a} {self.friends.day} '
                      f'{self.friends:%b} {self.friends:%H:%M}',
                      self.text(self.film_url))
        self.assertIn('href="/membership/"', page)
        self.assertNotIn(f'href="{self.seats_url}"', page)
