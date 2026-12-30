from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from screenings.models import (
    Film, Screen, Screening, SeatingLayout, TicketClass,
)
from screenings.services import RuntimeClash, save_film


class RuntimeChangeTests(TestCase):
    """A new runtime moves the end of every upcoming, uncancelled
    screening of the film, or nothing at all if one would then overlap
    another showing (architecture 4.1)."""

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
