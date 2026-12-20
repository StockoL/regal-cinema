from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase

from screenings.models import Film, TicketType


class FilmTests(TestCase):
    """Films in the local catalogue (architecture 4.1, 4.15)."""

    def make_film(self, **fields):
        fields.setdefault('title', 'Nosferatu')
        fields.setdefault('duration_minutes', 132)
        return Film.objects.create(**fields)

    def test_slug_is_made_from_the_title(self):
        film = self.make_film(title='The Grand Budapest Hotel')
        self.assertEqual(film.slug, 'the-grand-budapest-hotel')

    def test_films_sharing_a_title_get_different_slugs(self):
        """Titles aren't unique: remakes, sequels, re-releases."""
        first = self.make_film()
        second = self.make_film()
        self.assertEqual(first.slug, 'nosferatu')
        self.assertEqual(second.slug, 'nosferatu-2')

    def test_slug_stays_the_same_when_the_title_changes(self):
        """A film's page address shouldn't break if a typo is fixed."""
        film = self.make_film(title='Nosferatoo')
        film.title = 'Nosferatu'
        film.save()
        self.assertEqual(film.slug, 'nosferatoo')

    def test_a_given_slug_is_kept(self):
        film = self.make_film(slug='nosferatu-2024')
        self.assertEqual(film.slug, 'nosferatu-2024')

    def test_tmdb_id_is_optional(self):
        """Event cinema and private hire content has no TMDb entry."""
        first = self.make_film(title='NT Live: Hamlet')
        second = self.make_film(title='Q&A Evening')
        self.assertIsNone(first.tmdb_id)
        self.assertIsNone(second.tmdb_id)

    def test_tmdb_id_is_unique_when_set(self):
        self.make_film(tmdb_id=426063)
        with self.assertRaises(IntegrityError):
            self.make_film(tmdb_id=426063)

    def test_the_poster_comes_from_tmdbs_image_server(self):
        film = self.make_film(poster_path='/nosferatu.jpg')
        self.assertEqual(
            film.poster_url, 'https://image.tmdb.org/t/p/w342/nosferatu.jpg'
        )
        self.assertEqual(self.make_film().poster_url, '')

    def test_age_rating_must_be_a_bbfc_certificate(self):
        film = Film(title='Nosferatu', duration_minutes=132, age_rating='R')
        with self.assertRaises(ValidationError):
            film.full_clean()

    def test_age_rating_can_be_left_blank(self):
        film = Film(title='Q&A Evening', duration_minutes=60)
        film.full_clean()

    def test_duration_must_be_at_least_a_minute(self):
        film = Film(title='Nosferatu', duration_minutes=0)
        with self.assertRaises(ValidationError):
            film.full_clean()

    def test_new_films_are_active(self):
        self.assertTrue(self.make_film().is_active)

    def test_string_is_the_title(self):
        self.assertEqual(str(self.make_film()), 'Nosferatu')


class FilmTicketTypeTests(TestCase):
    """A ticket type isn't offered when its maximum age is below the
    film's minimum age. Journey 2, "Ticket types by rating"; 4.1."""

    def offered(self, rating):
        film = Film.objects.create(
            title=f'A {rating} film', duration_minutes=90, age_rating=rating
        )
        return set(film.ticket_types().values_list('name', flat=True))

    def test_every_type_is_offered_for_u_pg_and_12a(self):
        everyone = {'Adult', 'Student', 'OAP', 'Young person', 'Child',
                    'Companion'}
        for rating in ('U', 'PG', '12A'):
            with self.subTest(rating=rating):
                self.assertEqual(self.offered(rating), everyone)

    def test_child_drops_out_of_15_films(self):
        self.assertEqual(
            self.offered('15'),
            {'Adult', 'Student', 'OAP', 'Young person', 'Companion'},
        )

    def test_child_and_young_person_drop_out_of_18_films(self):
        self.assertEqual(
            self.offered('18'), {'Adult', 'Student', 'OAP', 'Companion'}
        )

    def test_a_12_film_drops_child(self):
        self.assertNotIn('Child', self.offered('12'))

    def test_a_type_switched_off_is_never_offered(self):
        TicketType.objects.filter(name='Companion').update(is_active=False)
        self.assertNotIn('Companion', self.offered('U'))


class FilmInfantTests(TestCase):
    """Infants are only allowed on U, PG and 12A films. Journey 2,
    "Infants on suitable films"; architecture 4.2."""

    def allows(self, rating):
        return Film(
            title='A film', duration_minutes=90, age_rating=rating
        ).allows_infants

    def test_u_pg_and_12a_allow_infants(self):
        for rating in ('U', 'PG', '12A'):
            with self.subTest(rating=rating):
                self.assertTrue(self.allows(rating))

    def test_12_15_and_18_do_not(self):
        for rating in ('12', '15', '18'):
            with self.subTest(rating=rating):
                self.assertFalse(self.allows(rating))

    def test_a_film_with_no_rating_yet_does_not(self):
        """Until staff confirm the rating, nothing assumes it's safe."""
        self.assertFalse(self.allows(''))


class FilmContentAdviceTests(TestCase):
    """A line of advice shown with the rating, whatever the rating is,
    including none yet."""

    def test_advice_is_optional(self):
        film = Film.objects.create(title='A film', duration_minutes=90)
        self.assertEqual(film.content_advice, '')

    def test_advice_is_stored_with_or_without_a_rating(self):
        for rating in ('15', ''):
            with self.subTest(rating=rating):
                film = Film.objects.create(
                    title=f'Film {rating or "unrated"}', duration_minutes=90,
                    age_rating=rating,
                    content_advice='Includes themes of abuse.',
                )
                film.refresh_from_db()
                self.assertEqual(
                    film.content_advice, 'Includes themes of abuse.'
                )

    def test_advice_is_kept_short(self):
        film = Film(
            title='A film', duration_minutes=90, content_advice='x' * 201
        )
        with self.assertRaises(ValidationError):
            film.full_clean()
