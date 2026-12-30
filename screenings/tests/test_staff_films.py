from html import unescape

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import caches
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from bookings.tests.test_views import text_of
from screenings.models import Film
from screenings.tests.test_tmdb import detail
from screenings.tmdb.base import Video
from screenings.tmdb.fake import FakeTmdb
from screenings.tmdb.review import (
    rating_note, suggested_rating, suggested_trailer, trailer_choices,
)


class StaffFilmsTestCase(TestCase):
    """A member of staff logged in, and the fake TMDb with two films
    called Nosferatu."""

    def setUp(self):
        FakeTmdb.reset()
        FakeTmdb.add(detail())
        FakeTmdb.add(detail(653, 'Nosferatu', year=1922, poster_path=''))
        caches['ratelimit'].clear()
        self.staff = get_user_model().objects.create_user(
            'staff@example.com', 'a-long-pw-1', is_staff=True)
        self.client.force_login(self.staff)
        self.url = reverse('screenings_staff:films')

    def join(self, group):
        self.staff.groups.add(Group.objects.get(name=group))

    def page(self, **params):
        return self.client.get(self.url, params)

    def text(self, response):
        return unescape(text_of(response.content.decode()))


class FilmsPageTests(StaffFilmsTestCase):
    """The films in the catalogue, and a search of TMDb to add one
    (architecture 4.15, journey 13)."""

    def test_front_of_house_cant_manage_films(self):
        self.join('FrontOfHouse')
        self.assertEqual(self.page().status_code, 403)
        menu = self.text(self.client.get(reverse('staff:home')))
        self.assertNotIn('Films', menu)

    def test_a_manager_sees_the_catalogue(self):
        self.join('Manager')
        Film.objects.create(title='Metropolis', duration_minutes=150,
                            age_rating='PG')
        Film.objects.create(title='NT Live: Hamlet', duration_minutes=200,
                            is_active=False, tmdb_id=None)
        page = self.text(self.page())
        for text in ('Films', 'Metropolis', 'PG', '150 minutes',
                     'NT Live: Hamlet', 'Not on sale', 'By hand'):
            with self.subTest(text):
                self.assertIn(text, page)
        self.assertIn('Films', self.text(self.client.get(
            reverse('staff:home'))))
        self.assertEqual(FakeTmdb.calls, [])

    def test_a_search_lists_poster_title_and_year(self):
        """Journey 13, "Search"."""
        self.join('Manager')
        response = self.page(title='Nosferatu')
        page = self.text(response)
        self.assertIn('Nosferatu (2024)', page)
        self.assertIn('Nosferatu (1922)', page)
        self.assertContains(response,
                            'https://image.tmdb.org/t/p/w92/a.jpg')
        self.assertEqual(FakeTmdb.calls, [('search', 'Nosferatu')])

    def test_a_film_already_added_is_linked_not_offered_again(self):
        self.join('Manager')
        film = Film.objects.create(title='Nosferatu', duration_minutes=132,
                                   tmdb_id=426063)
        response = self.page(title='Nosferatu')
        self.assertIn('Already added', self.text(response))
        self.assertContains(response, reverse(
            'admin:screenings_film_change', args=[film.pk]))

    def test_nothing_found_says_so(self):
        self.join('Manager')
        self.assertIn('TMDb has nothing called "Zzz".',
                      self.text(self.page(title='Zzz')))

    def test_an_empty_search_asks_for_a_title(self):
        self.join('Manager')
        self.assertIn('Enter a title to search for.',
                      self.text(self.page(title='  ')))
        self.assertEqual(FakeTmdb.calls, [])

    def test_no_token_says_its_not_set_up(self):
        self.join('Manager')
        FakeTmdb.configured = False
        page = self.text(self.page(title='Nosferatu'))
        self.assertIn("The film database isn't set up on this site.", page)
        self.assertIn('Films can still be added by hand.', page)
        self.assertNotIn('Try again', page)

    def test_tmdb_down_offers_a_retry(self):
        """Journey 13, "TMDb unreachable": a specific message and a
        retry."""
        self.join('Manager')
        FakeTmdb.reachable = False
        response = self.page(title='Nosferatu')
        page = self.text(response)
        self.assertIn(
            "Couldn't reach the film database, try again in a moment.", page)
        self.assertContains(response, '?title=Nosferatu">Try again</a>')
        self.assertNotIn("isn't set up", page)

    def test_too_many_searches_are_slowed_down(self):
        self.join('Manager')
        for _ in range(30):
            self.page(title='Nosferatu')
        response = self.page(title='Nosferatu')
        self.assertEqual(response.status_code, 429)
        self.assertIn('Too many searches', self.text(response))
        self.assertEqual(len(FakeTmdb.calls), 30)


TRAILER = Video('abc', 'Official Trailer', 'YouTube', 'Trailer', True, 'en')
TEASER = Video('tea', 'Teaser', 'YouTube', 'Teaser', True, 'en')
FAN_TRAILER = Video('fan', 'Trailer', 'YouTube', 'Trailer', False, 'en')
GERMAN = Video('ger', 'Trailer', 'YouTube', 'Trailer', True, 'de')
VIMEO = Video('vim', 'Trailer', 'Vimeo', 'Trailer', True, 'en')


class ReviewRuleTests(SimpleTestCase):
    """What the review screen suggests. A UK certificate is advice:
    only one recognised certificate is filled in, and anything else is
    left for staff to judge (4.15, journey 13 "Review")."""

    def test_one_recognised_certificate_is_suggested(self):
        self.assertEqual(suggested_rating(('15',)), '15')
        self.assertEqual(rating_note(('15',)),
                         'TMDb lists 15 for the UK. Check it before saving.')

    def test_no_certificate_is_left_for_staff(self):
        self.assertEqual(suggested_rating(()), '')
        self.assertEqual(rating_note(()), (
            "TMDb doesn't list a UK certificate. Check the BBFC's "
            'rating and choose one.'))

    def test_conflicting_certificates_are_left_for_staff(self):
        self.assertEqual(suggested_rating(('12A', '15')), '')
        self.assertEqual(rating_note(('12A', '15')), (
            "TMDb lists 12A and 15 for the UK, which don't agree. Check "
            "the BBFC's rating and choose one."))

    def test_a_certificate_the_site_cant_use_is_left_for_staff(self):
        self.assertEqual(suggested_rating(('R18',)), '')
        self.assertEqual(rating_note(('R18',)), (
            "TMDb lists R18 for the UK, which isn't one of the ratings "
            "here. Check the BBFC's rating and choose one."))

    def test_only_youtube_videos_can_be_chosen(self):
        self.assertEqual(
            [key for key, _ in trailer_choices((TRAILER, VIMEO, TEASER))],
            ['abc', 'tea', ''])
        self.assertEqual(trailer_choices(())[-1], ('', 'No trailer'))

    def test_an_official_english_trailer_is_suggested_first(self):
        self.assertEqual(
            suggested_trailer((TEASER, GERMAN, FAN_TRAILER, TRAILER)), 'abc')
        self.assertEqual(suggested_trailer((TEASER, FAN_TRAILER)), 'fan')
        self.assertEqual(suggested_trailer((TEASER, VIMEO)), '')
