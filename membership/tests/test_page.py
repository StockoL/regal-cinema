from datetime import timedelta
from html import unescape

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.tests.test_views import text_of
from membership.models import MembershipTier

User = get_user_model()


class MembershipPageTests(TestCase):
    """Anyone can see the tiers and what each gives; buying needs an
    account (journey 8, "View tiers"; architecture 4.4, 4.18)."""

    url = '/membership/'

    def setUp(self):
        self.friend = MembershipTier.objects.create(
            name='Friend', annual_fee_pence=3000, priority_booking_hours=48,
            description='Book before everyone else.',
        )
        self.premium = MembershipTier.objects.create(
            name='Premium Friend', annual_fee_pence=6000,
            priority_booking_hours=72, ticket_discount_percent=10,
            food_drink_discount_percent=10, free_tickets_per_year=2,
        )

    def page(self):
        return unescape(text_of(self.client.get(self.url).content.decode()))

    def test_the_address(self):
        self.assertEqual(reverse('membership:tiers'), self.url)

    def test_each_tier_shows_its_fee_and_benefits_in_words(self):
        page = self.page()
        for words in ('Friend', '£30.00 a year', 'Book before everyone else.',
                      '48 hours priority booking', 'Premium Friend',
                      '£60.00 a year', '72 hours priority booking',
                      '10% off tickets', '10% off food and drink',
                      '2 free tickets each membership year'):
            with self.subTest(words=words):
                self.assertIn(words, page)

    def test_a_benefit_a_tier_lacks_says_so_rather_than_looking_like_one(self):
        """A zero is never shown as a perk (REGAL-12)."""
        page = self.page()
        friend = page[page.index('£30.00 a year'):page.index('£60.00')]
        for words in ('No ticket discount', 'No food and drink discount',
                      'No free tickets'):
            with self.subTest(words=words):
                self.assertIn(words, friend)
        self.assertNotRegex(page, r'(?<!\d)0% off')

    def test_a_tier_with_no_priority_hours_says_so(self):
        MembershipTier.objects.filter(pk=self.friend.pk).update(
            priority_booking_hours=0)
        self.assertIn('No priority booking', self.page())

    def test_it_says_there_is_no_automatic_renewal(self):
        self.assertIn('One payment a year. Membership never renews by '
                      'itself.', self.page())

    def test_a_tier_off_sale_isnt_offered(self):
        MembershipTier.objects.filter(pk=self.premium.pk).update(
            is_active=False)
        self.assertNotIn('Premium Friend', self.page())

    def test_with_nothing_on_sale_it_says_so(self):
        MembershipTier.objects.update(is_active=False)
        self.assertIn("Membership isn't on sale at the moment.", self.page())

    def test_a_logged_out_visitor_is_asked_to_log_in(self):
        response = self.client.get(self.url)
        login = reverse('accounts:login')
        self.assertContains(response, f'href="{login}?next=/membership/"')
        self.assertIn('Log in to join', self.page())

    def test_a_current_member_sees_their_tier_and_expiry(self):
        user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        profile = user.profile
        profile.membership_tier = self.friend
        profile.membership_expires_at = timezone.now() + timedelta(days=40)
        profile.save()
        self.client.force_login(user)
        expires = timezone.localtime(profile.membership_expires_at)
        self.assertIn(f"You're a Friend until {expires.day} "
                      f"{expires:%B %Y}.", self.page())

    def test_an_expired_member_isnt_told_they_are_one(self):
        user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        profile = user.profile
        profile.membership_tier = self.friend
        profile.membership_expires_at = timezone.now() - timedelta(days=1)
        profile.save()
        self.client.force_login(user)
        self.assertNotIn("You're a Friend", self.page())

    def test_the_main_nav_links_to_it(self):
        response = self.client.get(reverse('screenings:screening_list'))
        self.assertContains(response, f'href="{self.url}"')

    def test_each_tier_has_its_card_art_hidden_from_screen_readers(self):
        """The art is decoration: the name and benefits are the text
        below it (REGAL-12). The cheapest tier is emerald and the rest
        onyx, so two tiers never look alike by mistake."""
        html = self.client.get(self.url).content.decode()
        emerald = html.index('img/membership/friends-emerald-card-field')
        onyx = html.index('img/membership/premium-onyx-card-field')
        self.assertLess(emerald, onyx)
        self.assertEqual(html.count('class="tier-card__art"'), 2)
        self.assertEqual(
            html.count('class="tier-card__art" aria-hidden="true"'), 2)
