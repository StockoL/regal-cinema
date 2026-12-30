from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.forms.models import model_to_dict
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from screenings.models import (
    Film, Screen, Screening, SeatingLayout, TicketClass,
)
from screenings.services import RuntimeClash, save_film


class RuntimeTestCase(TestCase):
    """A film on a screen, with tomorrow afternoon free."""

    def setUp(self):
        self.screen = Screen.objects.create(name='Screen 1')
        self.layout = SeatingLayout.objects.create(
            screen=self.screen, name='Rows')
        self.standard = TicketClass.objects.create(name='Standard')
        self.film = Film.objects.create(title='Nosferatu',
                                        duration_minutes=100)
        self.tomorrow = (timezone.localtime() + timedelta(days=1)).replace(
            hour=14, minute=0, second=0, microsecond=0)

    def show(self, start, film=None, **fields):
        return Screening.objects.create(
            film=film or self.film, screen=self.screen, layout=self.layout,
            ticket_class=self.standard, date_time=start, **fields)


class RuntimeChangeTests(RuntimeTestCase):
    """A new runtime moves the end of every upcoming, uncancelled
    screening of the film, or nothing at all if one would then overlap
    another showing (architecture 4.1)."""

    def change_runtime(self, minutes):
        self.film.duration_minutes = minutes
        save_film(self.film)

    def test_upcoming_screenings_end_later(self):
        screening = self.show(self.tomorrow)
        old_end = screening.ends_at
        self.change_runtime(130)
        screening.refresh_from_db()
        self.assertEqual(screening.ends_at - old_end, timedelta(minutes=30))

    def test_a_shorter_runtime_ends_them_sooner(self):
        screening = self.show(self.tomorrow)
        old_end = screening.ends_at
        self.change_runtime(90)
        screening.refresh_from_db()
        self.assertEqual(old_end - screening.ends_at, timedelta(minutes=10))

    def test_screenings_that_have_started_keep_their_end(self):
        """What happened stays as it happened."""
        started = self.show(timezone.now() - timedelta(minutes=5))
        old_end = started.ends_at
        self.change_runtime(130)
        started.refresh_from_db()
        self.assertEqual(started.ends_at, old_end)

    def test_cancelled_screenings_keep_their_end(self):
        cancelled = self.show(self.tomorrow, cancelled_at=timezone.now())
        old_end = cancelled.ends_at
        self.change_runtime(130)
        cancelled.refresh_from_db()
        self.assertEqual(cancelled.ends_at, old_end)

    def test_a_clash_saves_nothing_and_names_both_showings(self):
        screening = self.show(self.tomorrow)
        old_end = screening.ends_at
        other = self.show(old_end, film=Film.objects.create(
            title='Metropolis', duration_minutes=150))
        with self.assertRaises(RuntimeClash) as raised:
            self.change_runtime(101)
        self.assertEqual(raised.exception.clashes, [(screening, other)])
        screening.refresh_from_db()
        self.film.refresh_from_db()
        self.assertEqual(
            (self.film.duration_minutes, screening.ends_at), (100, old_end))

    def test_a_clash_between_two_showings_of_the_film_is_found(self):
        first = self.show(self.tomorrow)
        second = self.show(first.ends_at)
        with self.assertRaises(RuntimeClash) as raised:
            self.change_runtime(101)
        self.assertEqual(raised.exception.clashes, [(first, second)])

    def test_a_clash_found_only_by_the_database_saves_nothing(self):
        """Another showing scheduled after the check but before the
        save is caught by the overlap constraint, and nothing is kept."""
        screening = self.show(self.tomorrow)
        self.show(screening.ends_at, film=Film.objects.create(
            title='Metropolis', duration_minutes=150))
        with mock.patch('screenings.services.runtime_clashes',
                        return_value=[]):
            with self.assertRaises(RuntimeClash) as raised:
                self.change_runtime(101)
        self.assertEqual(raised.exception.clashes, [])
        self.film.refresh_from_db()
        self.assertEqual(self.film.duration_minutes, 100)

    def test_a_new_film_is_simply_saved(self):
        film = Film(title='Metropolis', duration_minutes=150)
        save_film(film)
        self.assertIsNotNone(film.pk)

    def test_a_duplicate_new_film_isnt_called_a_runtime_clash(self):
        """Two staff adding the same TMDb film is a different problem
        from a runtime clash, so the database error is left alone."""
        Film.objects.create(title='Metropolis', duration_minutes=150,
                            tmdb_id=19)
        with self.assertRaises(IntegrityError), transaction.atomic():
            save_film(Film(title='Metropolis', duration_minutes=150,
                           tmdb_id=19))


class FilmAdminRuntimeTests(RuntimeTestCase):
    """The same rule on the film's admin page: a clash is a validation
    error naming each pair, with the new runtime still filled in (4.1)."""

    def setUp(self):
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser(
            email='manager@example.com', password='a-long-password'))
        self.url = reverse('admin:screenings_film_change',
                           args=[self.film.pk])

    def change_runtime(self, minutes):
        data = {key: value for key, value in model_to_dict(self.film).items()
                if value is not None}
        data['duration_minutes'] = minutes
        return self.client.post(self.url, data)

    def test_the_admin_saves_through_the_runtime_rule(self):
        screening = self.show(self.tomorrow)
        old_end = screening.ends_at
        response = self.change_runtime(130)
        self.assertEqual(response.status_code, 302)
        screening.refresh_from_db()
        self.assertEqual(screening.ends_at - old_end, timedelta(minutes=30))

    def test_a_clash_is_shown_on_the_form(self):
        screening = self.show(self.tomorrow)
        other = self.show(screening.ends_at, film=Film.objects.create(
            title='Metropolis', duration_minutes=150))
        response = self.change_runtime(101)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'With 101 minutes, these showings')
        for showing in (screening, other):
            self.assertContains(response, '<a href="{}">'.format(reverse(
                'admin:screenings_screening_change', args=[showing.pk])))
        self.assertContains(response, 'value="101"')
        self.film.refresh_from_db()
        self.assertEqual(self.film.duration_minutes, 100)

    def test_a_clash_found_only_by_the_database_is_explained(self):
        screening = self.show(self.tomorrow)
        self.show(screening.ends_at, film=Film.objects.create(
            title='Metropolis', duration_minutes=150))
        with mock.patch('screenings.admin.runtime_clashes',
                        return_value=[]), \
                mock.patch('screenings.services.runtime_clashes',
                           return_value=[]):
            response = self.change_runtime(101)
        self.assertRedirects(response, self.url,
                             fetch_redirect_response=False)
        self.assertContains(self.client.get(self.url),
                            'Another showing was scheduled')
        self.film.refresh_from_db()
        self.assertEqual(self.film.duration_minutes, 100)
