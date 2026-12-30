from datetime import datetime
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from screenings.models import Film, add_months

LONDON = ZoneInfo('Europe/London')


def at(year, month, day, hour=12, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=LONDON)


class AddMonthsTests(SimpleTestCase):
    """TMDb's limit is six months, counted in calendar months."""

    def test_the_same_day_and_time_months_later(self):
        self.assertEqual(add_months(at(2026, 6, 30), 6), at(2026, 12, 30))

    def test_a_day_the_month_lacks_becomes_its_last(self):
        self.assertEqual(add_months(at(2026, 8, 31), 6), at(2027, 2, 28))
        self.assertEqual(add_months(at(2027, 8, 31), 6), at(2028, 2, 29))


class FreshnessTests(SimpleTestCase):
    """How old a film's TMDb content is, for staff to refresh or remove it
    within TMDb's six months (architecture 4.15)."""

    def film(self, **fields):
        values = dict(title='Nosferatu', duration_minutes=132, tmdb_id=426063,
                      tmdb_fetched_at=at(2026, 6, 30),
                      tmdb_fields=['title', 'synopsis'])
        values.update(fields)
        return Film(**values)

    def test_the_status_at_each_boundary(self):
        film = self.film()
        for now, expected in (
            (at(2026, 11, 30, 11, 59), 'Up to date'),
            (at(2026, 11, 30, 12, 0), 'Refresh due'),
            (at(2026, 12, 30, 11, 59), 'Refresh due'),
            (at(2026, 12, 30, 12, 0), 'Refresh overdue'),
        ):
            with self.subTest(now=now):
                self.assertEqual(film.tmdb_status(now), expected)

    def test_a_month_without_the_day_counts_from_its_last_day(self):
        film = self.film(tmdb_fetched_at=at(2026, 8, 31))
        self.assertEqual(film.tmdb_status(at(2027, 1, 31, 11, 59)),
                         'Up to date')
        self.assertEqual(film.tmdb_status(at(2027, 2, 28, 12, 0)),
                         'Refresh overdue')

    def test_a_film_added_by_hand_has_no_tmdb_content_to_age(self):
        film = self.film(tmdb_id=None, tmdb_fetched_at=None, tmdb_fields=None)
        self.assertEqual(film.tmdb_status(at(2027, 6, 1)), 'Not applicable')

    def test_unknown_provenance_or_date_needs_a_refresh(self):
        """Films imported before provenance was kept."""
        for fields in ({'tmdb_fields': None},
                       {'tmdb_fetched_at': None}):
            with self.subTest(fields):
                self.assertEqual(self.film(**fields).tmdb_status(
                    at(2026, 7, 1)), 'Refresh required')

    def test_an_empty_list_means_no_tmdb_content(self):
        film = self.film(tmdb_fields=[], tmdb_fetched_at=None)
        self.assertEqual(film.tmdb_status(at(2027, 6, 1)), 'No TMDb content')

    def test_a_rating_from_tmdb_only_still_counts(self):
        film = self.film(tmdb_fields=[], age_rating='15',
                         age_rating_source=Film.RatingSource.TMDB)
        self.assertEqual(film.tmdb_status(at(2026, 12, 30, 12, 0)),
                         'Refresh overdue')
        film.tmdb_fetched_at = None
        self.assertEqual(film.tmdb_status(at(2026, 7, 1)),
                         'Refresh required')


class ProvenanceRuleTests(TestCase):
    """tmdb_fields holds only the tracked fields, once each, and null
    (unknown) stays apart from empty (none). A rating said to be checked
    or from TMDb has to exist."""

    def film(self, **fields):
        values = dict(title='Nosferatu', duration_minutes=132, tmdb_id=426063)
        values.update(fields)
        return Film(**values)

    def test_null_and_empty_are_both_kept(self):
        unknown = self.film(tmdb_fields=None)
        unknown.save()
        none = self.film(tmdb_id=653, tmdb_fields=[])
        none.save()
        unknown.refresh_from_db()
        none.refresh_from_db()
        self.assertEqual((unknown.tmdb_fields, none.tmdb_fields), (None, []))

    def test_only_tracked_fields_once_each_are_valid(self):
        self.film(tmdb_fields=['title', 'trailer_key']).full_clean()
        for fields in (['title', 'age_rating'], ['title', 'title']):
            with self.subTest(fields):
                with self.assertRaises(ValidationError):
                    self.film(tmdb_fields=fields).full_clean()

    def test_the_database_refuses_an_untracked_field(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.film(tmdb_fields=['content_advice']).save()

    def test_a_checked_or_tmdb_rating_has_to_exist(self):
        for source in (Film.RatingSource.BBFC, Film.RatingSource.TMDB):
            with self.subTest(source):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    self.film(age_rating='', age_rating_source=source).save()

    def test_an_unclassified_event_needs_no_rating(self):
        self.film(tmdb_id=None, age_rating='',
                  age_rating_source=Film.RatingSource.UNCLASSIFIED).save()


class FreshnessAdminTests(TestCase):
    """The admin shows when TMDb was fetched and what came from it, but
    nobody types them (4.15)."""

    def test_the_provenance_cant_be_typed_in(self):
        self.client.force_login(get_user_model().objects.create_superuser(
            email='manager@example.com', password='a-long-password'))
        film = Film.objects.create(title='Nosferatu', duration_minutes=132,
                                   tmdb_id=426063, tmdb_fields=['title'])
        response = self.client.get(reverse('admin:screenings_film_change',
                                           args=[film.pk]))
        self.assertNotContains(response, 'name="tmdb_fields"')
        self.assertNotContains(response, 'name="tmdb_fetched_at"')
        self.assertContains(response, 'name="age_rating_source"')
