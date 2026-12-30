from html import unescape

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import caches
from django.test import TestCase
from django.urls import reverse

from bookings.tests.test_views import text_of
from screenings.models import Film
from screenings.tests.test_tmdb import detail
from screenings.tmdb.fake import FakeTmdb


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
    """The films in the catalogue, for staff who manage films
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
