from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.utils import timezone

from screenings.models import (
    Film,
    Screen,
    Screening,
    SeatingLayout,
    TicketClass,
)
from venue.models import VenueSettings, get_settings

LONDON = ZoneInfo('Europe/London')


class PublicScreeningsTests(TestCase):
    """What the public can see. Journey 1, "Private screenings hidden"
    and "Cancelled screening hidden"; architecture 4.11, 4.19."""

    def setUp(self):
        self.screen = Screen.objects.create(name='Screen 1')
        self.layout = SeatingLayout.objects.create(
            screen=self.screen, name='Rows'
        )
        self.film = Film.objects.create(title='Nosferatu', duration_minutes=90)
        self.ticket_class = TicketClass.objects.create(name='Standard')
        self.start = datetime(2026, 11, 14, 11, 0, tzinfo=LONDON)
        self.slot = 0

    def schedule(self, start=None, **fields):
        # Each one three hours after the last, so none overlap.
        if start is None:
            start = self.start + timedelta(hours=3 * self.slot)
            self.slot += 1
        fields.setdefault('film', self.film)
        return Screening.objects.create(
            screen=self.screen, layout=self.layout,
            ticket_class=self.ticket_class, date_time=start, **fields,
        )

    def test_an_ordinary_screening_is_public(self):
        screening = self.schedule()
        self.assertIn(screening, Screening.objects.public())

    def test_a_private_screening_is_never_public(self):
        screening = self.schedule(is_private=True)
        self.assertNotIn(screening, Screening.objects.public())

    def test_a_cancelled_screening_is_never_public(self):
        screening = self.schedule(cancelled_at=self.start)
        self.assertNotIn(screening, Screening.objects.public())

    def test_a_retired_films_screenings_are_not_public(self):
        retired = Film.objects.create(
            title='Old print', duration_minutes=90, is_active=False
        )
        screening = self.schedule(film=retired)
        self.assertNotIn(screening, Screening.objects.public())

    def test_on_date_keeps_one_day_in_the_venues_time(self):
        """A screening at 00:30 on the 15th belongs to the 15th, though
        it's still the 14th in UTC during British Summer Time."""
        late = self.schedule(datetime(2026, 6, 15, 0, 30, tzinfo=LONDON))
        day = self.schedule(datetime(2026, 6, 14, 19, 0, tzinfo=LONDON))
        self.assertEqual(
            list(Screening.objects.public().on_date(date(2026, 6, 14))),
            [day],
        )
        self.assertEqual(
            list(Screening.objects.public().on_date(date(2026, 6, 15))),
            [late],
        )


class OnlineSalesCutoffTests(TestCase):
    """Online booking stops a set number of minutes before the listed
    start, 0 by default (architecture 4.23)."""

    def screening_starting_in(self, minutes):
        return Screening(
            film=Film(title='Nosferatu', duration_minutes=90),
            date_time=timezone.now() + timedelta(minutes=minutes),
        )

    def test_sales_stay_open_until_the_start(self):
        self.assertFalse(self.screening_starting_in(5).online_sales_closed)
        self.assertTrue(self.screening_starting_in(-1).online_sales_closed)

    def test_a_venue_can_close_sales_earlier(self):
        VenueSettings.objects.update(online_sales_close_minutes=30)
        self.assertTrue(self.screening_starting_in(20).online_sales_closed)
        self.assertFalse(self.screening_starting_in(40).online_sales_closed)


class TillWindowTests(TestCase):
    """Staff can sell at the till until the film itself starts: the
    advertised start plus the venue's trailer time, whatever online
    sales are doing (architecture 4.14)."""

    def setUp(self):
        self.start = datetime(2027, 1, 5, 19, 30, tzinfo=LONDON)
        self.screening = Screening(
            film=Film(title='Nosferatu', duration_minutes=90),
            date_time=self.start)

    def open_at(self, minutes_after_start):
        return self.screening.till_open_under(
            get_settings(),
            now=self.start + timedelta(minutes=minutes_after_start))

    def test_the_till_sells_until_the_trailers_end(self):
        self.assertTrue(self.open_at(20 - 1 / 60))
        self.assertFalse(self.open_at(20))

    def test_the_venues_trailer_time_moves_it(self):
        VenueSettings.objects.update(trailer_minutes=10)
        self.assertTrue(self.open_at(10 - 1 / 60))
        self.assertFalse(self.open_at(10))

    def test_online_closing_or_pausing_doesnt_close_the_till(self):
        VenueSettings.objects.update(online_sales_close_minutes=30,
                                     online_sales_paused=True)
        self.assertTrue(self.open_at(-10))

    def test_a_cancelled_screening_cant_be_sold(self):
        self.screening.cancelled_at = self.start - timedelta(days=1)
        self.assertFalse(self.open_at(-60))
