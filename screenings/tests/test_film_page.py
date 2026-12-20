from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from screenings.models import (
    Film,
    Screen,
    Screening,
    SeatingLayout,
    TicketClass,
)
from screenings.templatetags.screenings_extras import has_long_word, runtime
from venue.models import VenueSettings


class FilmPageTests(TestCase):
    """A film's own page. Journey 1, "Film detail"; architecture 4.25."""

    def setUp(self):
        self.film = Film.objects.create(
            title='Nosferatu', duration_minutes=132, age_rating='15',
            content_advice='Strong bloody images.',
            synopsis='A young estate agent travels to Transylvania.',
        )

    def get(self, film=None):
        film = film or self.film
        return self.client.get(
            reverse('screenings:film_detail', args=[film.slug])
        )

    def test_the_address_uses_the_slug(self):
        self.assertEqual(
            reverse('screenings:film_detail', args=['nosferatu']),
            '/films/nosferatu/',
        )

    def test_shows_the_film(self):
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<h1>Nosferatu', html=False)
        self.assertContains(response, 'A young estate agent')
        self.assertContains(response, '2 hours 12 minutes')

    def test_its_search_description_is_its_own(self):
        self.film.synopsis = 'An "odd" estate agent. ' + 'word ' * 60
        self.film.save()
        page = self.get().content.decode()
        self.assertEqual(page.count('<meta name="description"'), 1)
        text = page.split('<meta name="description" content="')[1]
        text = text.split('">')[0]
        self.assertTrue(text.startswith(
            'Nosferatu at Regal Cinema: showtimes and tickets. '
            'An &quot;odd&quot; estate agent.'
        ))
        self.assertLess(len(text), 200)

    def test_a_title_with_a_very_long_word_is_marked_to_fit(self):
        """Josefin capitals at full size can't fit a word of more than 12
        letters across a phone, so the heading steps down rather than
        split the word."""
        film = Film.objects.create(
            title='The Misadventures of Christopher Featherstonehaugh',
            duration_minutes=95,
        )
        self.assertContains(self.get(film), '<h1 data-fit="long">')
        self.assertContains(self.get(), '<h1>Nosferatu</h1>')

    def test_long_words_are_those_over_12_letters(self):
        self.assertFalse(has_long_word('Extraordinary'[:12]))
        self.assertTrue(has_long_word('Extraordinary'))
        self.assertTrue(has_long_word('Featherstonehaugh: A Life'))
        self.assertFalse(has_long_word(''))

    def test_shows_the_rating_with_its_advice(self):
        """The same certificate mark as on What's on, read out as
        "Rated 15"."""
        response = self.get()
        self.assertContains(
            response,
            '<span class="rating"><span class="visually-hidden">Rated '
            '</span>15</span>',
            html=True,
        )
        self.assertContains(response, 'Strong bloody images.')

    def test_the_title_has_the_brass_rule(self):
        self.assertInHTML(
            '<div class="heading-rule"><h1>Nosferatu</h1>'
            '<span class="heading-rule__line" aria-hidden="true"></span>'
            '</div>',
            self.get().content.decode(),
        )

    def test_showtimes_has_the_section_rule(self):
        self.assertContains(
            self.get(),
            '<div class="heading-rule" data-variant="section">'
            '<h2 id="showtimes">Showtimes</h2>',
        )

    def test_shows_the_poster_or_the_house_picture(self):
        self.assertContains(self.get(), 'poster-unavailable')
        self.film.poster_path = '/nosferatu.jpg'
        self.film.save()
        self.assertContains(self.get(), f'src="{self.film.poster_url}"')

    def test_a_film_with_no_rating_yet_says_so(self):
        film = Film.objects.create(title='Preview', duration_minutes=90)
        self.assertContains(self.get(film), 'Rating to be confirmed')

    def test_an_age_rated_film_asks_for_photo_id(self):
        """Architecture 4.1: age is checked at the door."""
        line = 'Bring photo ID showing your date of birth.'
        for rating, shown in (('U', False), ('PG', False), ('12A', True),
                              ('15', True), ('18', True)):
            with self.subTest(rating=rating):
                film = Film.objects.create(
                    title=f'Film {rating}', duration_minutes=90,
                    age_rating=rating,
                )
                if shown:
                    self.assertContains(self.get(film), line)
                else:
                    self.assertNotContains(self.get(film), line)

    def test_says_whether_under_2s_can_come(self):
        family = Film.objects.create(
            title='Paddington', duration_minutes=95, age_rating='PG'
        )
        self.assertContains(
            self.get(family), 'Under 2s go free and sit on a lap.'
        )
        self.assertContains(
            self.get(), "Under 2s can't come to this film."
        )

    def test_says_the_circle_is_stairs_only(self):
        self.assertContains(
            self.get(),
            'The circle is reached by stairs only. The stalls are '
            'step-free.',
        )

    def test_the_trailer_is_a_link_that_never_autoplays(self):
        self.film.trailer_key = 'abc123'
        self.film.save()
        response = self.get()
        self.assertContains(
            response, 'href="https://www.youtube.com/watch?v=abc123"'
        )
        self.assertContains(response, 'Watch the trailer')
        self.assertNotContains(response, '<iframe')
        self.assertNotContains(response, 'autoplay')

    def test_no_trailer_means_no_trailer_link(self):
        self.assertNotContains(self.get(), 'Watch the trailer')

    def test_the_title_names_the_film(self):
        self.assertContains(
            self.get(), '<title>Nosferatu | Regal Cinema</title>'
        )

    def test_a_retired_film_is_not_found(self):
        self.film.is_active = False
        self.film.save()
        self.assertEqual(self.get().status_code, 404)

    def test_an_unknown_film_is_not_found(self):
        response = self.client.get('/films/no-such-film/')
        self.assertEqual(response.status_code, 404)


class RuntimeFilterTests(TestCase):

    def test_hours_and_minutes_read_naturally(self):
        cases = {
            132: '2 hours 12 minutes',
            95: '1 hour 35 minutes',
            60: '1 hour',
            121: '2 hours 1 minute',
            45: '45 minutes',
        }
        for minutes, text in cases.items():
            with self.subTest(minutes=minutes):
                self.assertEqual(runtime(minutes), text)


class FilmShowtimesTests(TestCase):
    """The film page's showtimes for a chosen day. Journey 1, "Date and
    showtime picker"."""

    def setUp(self):
        self.today = timezone.localdate()
        self.screen = Screen.objects.create(name='Screen 1')
        self.layout = SeatingLayout.objects.create(
            screen=self.screen, name='Rows'
        )
        self.silver = TicketClass.objects.create(name='Silver Screen')
        self.film = Film.objects.create(
            title='Nosferatu', duration_minutes=100, age_rating='15'
        )
        self.other = Film.objects.create(
            title='Paddington', duration_minutes=95, age_rating='PG'
        )

    def schedule(self, film, day, hour, **fields):
        return Screening.objects.create(
            film=film, screen=self.screen, layout=self.layout,
            ticket_class=self.silver,
            date_time=datetime.combine(
                day, time(hour), tzinfo=ZoneInfo('Europe/London')
            ),
            **fields,
        )

    def get(self, day=None):
        url = reverse('screenings:film_detail', args=[self.film.slug])
        return self.client.get(url, {'date': day.isoformat()} if day else {})

    def test_lists_this_films_times_for_the_day(self):
        self.schedule(self.film, self.today, 14)
        self.schedule(self.other, self.today, 18)
        response = self.get()
        self.assertEqual(len(response.context['screenings']), 1)
        self.assertContains(response, 'Silver Screen')
        self.assertContains(response, 'Screen 1')

    def test_another_day_shows_that_days_times(self):
        tomorrow = self.today + timedelta(days=1)
        self.schedule(self.film, tomorrow, 20, has_captions=True)
        response = self.get(tomorrow)
        self.assertEqual(response.context['day'], tomorrow)
        self.assertEqual(len(response.context['screenings']), 1)
        self.assertContains(response, 'Captioned')
        url = reverse('bookings:screening_seats',
                      args=[response.context['screenings'][0].pk])
        self.assertContains(
            response,
            f'<a class="button" data-variant="primary" href="{url}">'
            'Choose seats<span class="visually-hidden"> for 20:00</span></a>',
            html=True,
        )

    def test_a_showing_with_sales_closed_has_no_button(self):
        # Three days, so tomorrow's screening is past its cut-off.
        VenueSettings.objects.filter(pk=1).update(
            online_sales_close_minutes=3 * 24 * 60
        )
        tomorrow = self.today + timedelta(days=1)
        self.schedule(self.film, tomorrow, 14)
        response = self.get(tomorrow)
        self.assertContains(response, 'Sales closed')
        self.assertNotContains(response, 'Choose seats')
        # Set apart as on What's on, by its edge as well as its words.
        self.assertContains(
            response, '<li class="card showing" data-state="closed">'
        )

    def test_a_bookable_showing_is_not_marked_closed(self):
        self.schedule(self.film, self.today + timedelta(days=1), 20)
        response = self.get(self.today + timedelta(days=1))
        self.assertContains(response, '<li class="card showing">')

    def test_the_way_back_keeps_the_chosen_day(self):
        tomorrow = self.today + timedelta(days=1)
        home = reverse('screenings:screening_list')
        self.assertContains(
            self.get(tomorrow),
            f'<a href="{home}?date={tomorrow.isoformat()}">',
        )

    def test_hidden_screenings_are_left_out(self):
        self.schedule(self.film, self.today, 11, is_private=True)
        self.schedule(self.film, self.today, 20,
                      cancelled_at=timezone.now())
        self.assertEqual(len(self.get().context['screenings']), 0)

    def test_a_day_without_this_film_says_so(self):
        self.assertContains(
            self.get(), "Nosferatu isn't showing on this day."
        )

    def test_the_day_strip_stays_on_the_film_page(self):
        response = self.get()
        self.assertEqual(len(response.context['days']), 7)
        self.assertContains(response, 'aria-current="date"', count=1)

    def test_the_day_strip_comment_is_not_shown(self):
        self.assertNotContains(self.get(), 'The days a visitor can choose')
