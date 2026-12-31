from datetime import datetime, timedelta
from html import unescape
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import caches
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.tests.test_views import text_of
from screenings.models import (
    TMDB_TRACKED, Film, Screen, Screening, SeatingLayout, TicketClass,
)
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
        response = self.page()
        page = self.text(response)
        for text in ('Films', 'Metropolis', 'PG', '150 minutes',
                     'NT Live: Hamlet', 'Not on sale', 'Not applicable'):
            with self.subTest(text):
                self.assertIn(text, page)
        # "Not applicable" under TMDb content marks a film added by hand,
        # so that needs no column of its own.
        self.assertNotContains(response, '<th scope="col">Added</th>')
        self.assertIn('Films', self.text(self.client.get(
            reverse('staff:home'))))
        self.assertEqual(FakeTmdb.calls, [])

    def test_each_film_shows_how_old_its_tmdb_content_is(self):
        """Staff refresh or remove TMDb's content within six months, and
        nothing does it for them (4.15)."""
        self.join('Manager')
        Film.objects.create(title='NT Live: Hamlet', duration_minutes=200)
        Film.objects.create(title='Metropolis', duration_minutes=150,
                            tmdb_id=19)
        Film.objects.create(
            title='Nosferatu', duration_minutes=132, tmdb_id=426063,
            tmdb_fields=['title'],
            tmdb_fetched_at=timezone.make_aware(datetime(2026, 12, 30, 12)))
        page = ' '.join(self.text(self.page()).split())
        rows = {row: page.split(row)[1][:80]
                for row in ('NT Live: Hamlet', 'Metropolis', 'Nosferatu')}
        self.assertIn('Not applicable', rows['NT Live: Hamlet'])
        self.assertIn('Refresh required', rows['Metropolis'])
        self.assertIn('Fetched 30 Dec 2026', rows['Nosferatu'])

    def test_a_rating_not_checked_against_the_bbfc_is_flagged(self):
        self.join('Manager')
        for title, rating, source in (
                ('From TMDb', '15', 'tmdb'), ('Unknown', '12A', ''),
                ('Checked', 'PG', 'bbfc'),
                ('Unclassified', '', 'unclassified'), ('Unrated', '', '')):
            Film.objects.create(title=title, duration_minutes=100,
                                age_rating=rating, age_rating_source=source)
        response = self.page()
        page = ' '.join(self.text(response).split())
        self.assertEqual(page.count('Not checked with the BBFC'), 2)
        for title in ('From TMDb', 'Unknown'):
            with self.subTest(title):
                self.assertIn('Not checked with the BBFC',
                              page.split(title)[1][:60])
        # It wraps with the rating's column, so the table fits.
        self.assertContains(response, '<br>Not checked with the BBFC</td>',
                            count=2)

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
CLIP = Video('cli', 'Clip', 'YouTube', 'Clip', True, 'en')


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

    def test_only_youtube_trailers_and_teasers_can_be_chosen(self):
        """The film page only embeds YouTube, and clips or featurettes
        would bury the trailers."""
        self.assertEqual(
            [key for key, _ in trailer_choices(
                (TRAILER, CLIP, VIMEO, TEASER))],
            ['abc', 'tea', ''])
        self.assertEqual(trailer_choices(())[-1], ('', 'No trailer'))

    def test_an_official_english_trailer_is_suggested_first(self):
        self.assertEqual(
            suggested_trailer((TEASER, GERMAN, FAN_TRAILER, TRAILER)), 'abc')
        self.assertEqual(suggested_trailer((TEASER, FAN_TRAILER)), 'fan')
        self.assertEqual(suggested_trailer((TEASER, VIMEO)), '')


class FilmReviewTests(StaffFilmsTestCase):
    """Picking a match shows what TMDb has on a review screen, and
    nothing is saved (architecture 4.15 steps 2 and 3, journey 13
    "Review")."""

    def setUp(self):
        super().setUp()
        self.join('Manager')
        FakeTmdb.add(detail(videos=(TEASER, TRAILER, VIMEO)))

    def review(self, tmdb_id=426063):
        return self.client.get(reverse('screenings_staff:film_review',
                                       args=[tmdb_id]))

    def test_each_match_not_yet_added_links_to_its_review(self):
        response = self.page(title='Nosferatu')
        self.assertContains(response, reverse(
            'screenings_staff:film_review', args=[426063]))

    def test_the_review_shows_what_tmdb_has_and_saves_nothing(self):
        response = self.review()
        page = self.text(response)
        for text in ('Nosferatu', '2024', 'A gothic tale of obsession.',
                     'Official Trailer', 'No trailer'):
            with self.subTest(text):
                self.assertIn(text, page)
        self.assertContains(response, 'https://image.tmdb.org/t/p/w342/a.jpg')
        form = response.context['form']
        self.assertEqual(
            (form['duration_minutes'].value(), form['age_rating'].value(),
             form['trailer_key'].value()), (132, '15', 'abc'))
        self.assertIn('TMDb lists 15 for the UK.', page)
        self.assertEqual(Film.objects.count(), 0)
        self.assertEqual(FakeTmdb.calls, [('film', 426063)])

    def test_a_conflict_leaves_the_rating_unchosen(self):
        FakeTmdb.add(detail(certificates=('12A', '15')))
        response = self.review()
        self.assertEqual(response.context['form']['age_rating'].value(), '')
        self.assertIn("TMDb lists 12A and 15 for the UK, which don't agree.",
                      self.text(response))

    def test_a_missing_runtime_is_left_for_staff(self):
        FakeTmdb.add(detail(runtime=None, synopsis='', poster_path=''))
        form = self.review().context['form']
        self.assertIsNone(form['duration_minutes'].value())

    def test_what_tmdb_sent_is_kept_for_saving(self):
        self.review()
        self.assertEqual(
            self.client.session['tmdb-review-426063']['title'], 'Nosferatu')

    def test_a_film_already_added_goes_to_it(self):
        film = Film.objects.create(title='Nosferatu', duration_minutes=132,
                                   tmdb_id=426063)
        response = self.review()
        self.assertRedirects(response, reverse(
            'admin:screenings_film_change', args=[film.pk]),
            fetch_redirect_response=False)
        self.assertEqual(FakeTmdb.calls, [])

    def test_tmdb_down_offers_a_retry(self):
        FakeTmdb.reachable = False
        response = self.review()
        self.assertIn(
            "Couldn't reach the film database, try again in a moment.",
            self.text(response))
        self.assertContains(response, 'Try again</a>')

    def test_no_token_says_its_not_set_up(self):
        FakeTmdb.configured = False
        self.assertIn("The film database isn't set up on this site.",
                      self.text(self.review()))

    def test_errors_are_shown_on_the_page_not_by_the_browser(self):
        """The site's own error text, linked to its field (4.17)."""
        self.assertContains(self.review(), '<form class="flow" method="post" '
                            'novalidate>')

    def test_front_of_house_cant_review(self):
        self.staff.groups.clear()
        self.join('FrontOfHouse')
        self.assertEqual(self.review().status_code, 403)


class FilmSaveTests(StaffFilmsTestCase):
    """Adding the film once staff have checked it, and only then
    (architecture 4.15 step 4, journey 13 "Confirm")."""

    def setUp(self):
        super().setUp()
        self.join('Manager')
        FakeTmdb.add(detail(videos=(TEASER, TRAILER)))
        self.url = reverse('screenings_staff:film_review', args=[426063])
        self.client.get(self.url)
        self.form = {
            'title': 'Nosferatu', 'synopsis': 'A gothic tale.',
            'duration_minutes': '132', 'age_rating': '15',
            'age_rating_source': 'bbfc',
            'content_advice': 'Includes gory images', 'trailer_key': 'abc',
            'is_active': 'on',
        }

    def add(self, **changes):
        return self.client.post(self.url, {**self.form, **changes})

    def test_confirming_saves_the_film_locally(self):
        response = self.add()
        self.assertRedirects(response, reverse('screenings_staff:films'),
                             fetch_redirect_response=False)
        film = Film.objects.get()
        self.assertEqual(
            (film.tmdb_id, film.title, film.synopsis, film.duration_minutes,
             film.age_rating, film.age_rating_source, film.content_advice,
             film.trailer_key, film.poster_path, film.is_active),
            (426063, 'Nosferatu', 'A gothic tale.', 132, '15', 'bbfc',
             'Includes gory images', 'abc', '/a.jpg', True))
        self.assertNotIn('tmdb-review-426063', self.client.session)
        self.assertIn('Nosferatu has been added.',
                      self.text(self.client.get(response.url)))
        self.assertEqual(FakeTmdb.calls, [('film', 426063)])

    def test_a_trailer_that_wasnt_offered_is_refused(self):
        response = self.add(trailer_key='someone-elses')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Film.objects.exists())

    def test_a_missing_rating_is_explained_and_the_form_kept(self):
        response = self.add(age_rating='', title='Nosferatu (2024)')
        page = self.text(response)
        self.assertIn('Choose the UK age rating.', page)
        self.assertContains(response, 'value="Nosferatu (2024)"')
        self.assertContains(response, 'https://image.tmdb.org/t/p/w342/a.jpg')
        self.assertFalse(Film.objects.exists())

    def test_where_the_rating_comes_from_has_to_be_chosen(self):
        """Confirming a rating shows it was reviewed, not that it was
        checked, so nothing is chosen for staff (4.15)."""
        form = self.client.get(self.url).context['form']
        self.assertIsNone(form['age_rating_source'].value())
        response = self.add(age_rating_source='')
        self.assertIn('Choose where the rating comes from.',
                      self.text(response))
        self.assertFalse(Film.objects.exists())

    def test_a_rating_from_tmdb_has_to_be_one_it_lists(self):
        response = self.add(age_rating='18', age_rating_source='tmdb')
        self.assertIn("TMDb doesn't list 18 for the UK, so that rating "
                      "can't be from TMDb.", self.text(response))
        self.assertFalse(Film.objects.exists())
        self.add(age_rating_source='tmdb')
        self.assertEqual(Film.objects.get().age_rating_source, 'tmdb')

    def test_a_film_the_bbfc_hasnt_classified_needs_no_rating(self):
        self.add(age_rating='', age_rating_source='unclassified')
        film = Film.objects.get()
        self.assertEqual((film.age_rating, film.age_rating_source),
                         ('', 'unclassified'))

    def test_an_expired_review_is_fetched_again_and_nothing_saved(self):
        session = self.client.session
        del session['tmdb-review-426063']
        session.save()
        response = self.add()
        self.assertRedirects(response, self.url,
                             fetch_redirect_response=False)
        self.assertFalse(Film.objects.exists())
        self.assertIn("That review had expired, so it's been fetched again.",
                      self.text(self.client.get(self.url)))

    def test_a_film_added_meanwhile_isnt_added_twice(self):
        film = Film.objects.create(title='Nosferatu', duration_minutes=132,
                                   tmdb_id=426063)
        response = self.add()
        self.assertRedirects(response, reverse(
            'admin:screenings_film_change', args=[film.pk]),
            fetch_redirect_response=False)
        self.assertEqual(Film.objects.count(), 1)

    def test_two_people_adding_at_once_get_one_film(self):
        """The second to save passed the check before the first saved,
        so the database's unique TMDb id stops it."""
        film = Film.objects.create(title='Nosferatu', duration_minutes=132,
                                   tmdb_id=426063)
        with mock.patch('screenings.staff_views.added_film',
                        side_effect=[None, film]):
            response = self.add()
        self.assertRedirects(response, reverse(
            'admin:screenings_film_change', args=[film.pk]),
            fetch_redirect_response=False)
        self.assertEqual(Film.objects.count(), 1)

    def fetch(self, **fields):
        FakeTmdb.add(detail(videos=(TEASER, TRAILER), **fields))
        self.fetched = timezone.now() - timedelta(minutes=20)
        with mock.patch('django.utils.timezone.now',
                        return_value=self.fetched):
            self.client.get(self.url)

    def test_the_fetch_time_and_tmdb_fields_are_recorded(self):
        """When TMDb was asked, not when the film was saved. A field
        TMDb sent stays TMDb's even when staff tidy it (4.15)."""
        self.fetch()
        self.add(title='Nosferatu (2024)')
        film = Film.objects.get()
        self.assertEqual(film.tmdb_fetched_at, self.fetched)
        self.assertEqual(film.tmdb_fields, [
            'title', 'synopsis', 'duration_minutes', 'poster_path',
            'trailer_key'])

    def test_what_staff_filled_in_where_tmdb_sent_nothing_is_ours(self):
        self.fetch(synopsis='', runtime=None)
        self.add(trailer_key='')
        self.assertEqual(Film.objects.get().tmdb_fields,
                         ['title', 'poster_path'])


class ManualEntryTests(StaffFilmsTestCase):
    """An event with no TMDb entry is added by hand, with every field
    filled in and no TMDb id (architecture 4.15, journey 13 "No TMDb
    entry")."""

    def setUp(self):
        super().setUp()
        self.join('Manager')
        self.add_url = reverse('admin:screenings_film_add')

    def test_the_films_page_links_to_adding_by_hand(self):
        response = self.page()
        self.assertContains(
            response, f'<a href="{self.add_url}">Add a film by hand</a>')

    def test_no_token_points_to_adding_by_hand(self):
        FakeTmdb.configured = False
        review = reverse('screenings_staff:film_review', args=[426063])
        for response in (self.page(title='Nosferatu'),
                         self.client.get(review)):
            with self.subTest(response.request['PATH_INFO']):
                self.assertContains(
                    response, f'<a href="{self.add_url}">added by hand</a>')

    def test_every_field_can_be_filled_in_by_hand(self):
        response = self.client.post(self.add_url, {
            'title': 'NT Live: Hamlet', 'slug': '',
            'synopsis': 'Filmed live on stage.',
            'poster_path': '/hamlet.jpg', 'trailer_key': 'xyz',
            'age_rating': '12A', 'content_advice': 'Includes violence',
            'duration_minutes': '200', 'is_active': 'on', '_save': 'Save',
        })
        self.assertEqual(response.status_code, 302)
        film = Film.objects.get()
        self.assertEqual(
            (film.tmdb_id, film.title, film.synopsis, film.poster_path,
             film.trailer_key, film.age_rating, film.content_advice,
             film.duration_minutes, film.is_active),
            (None, 'NT Live: Hamlet', 'Filmed live on stage.', '/hamlet.jpg',
             'xyz', '12A', 'Includes violence', 200, True))


class RefreshTestCase(StaffFilmsTestCase):
    """A Manager, and a film all from TMDb whose runtime, poster and UK
    certificate TMDb has since changed."""

    def setUp(self):
        super().setUp()
        self.join('Manager')
        self.film = Film.objects.create(
            tmdb_id=426063, title='Nosferatu', duration_minutes=130,
            synopsis='A gothic tale of obsession.', poster_path='/old.jpg',
            trailer_key='tea', age_rating='15', age_rating_source='bbfc',
            content_advice='Includes gory images', is_active=False,
            tmdb_fields=list(TMDB_TRACKED))
        FakeTmdb.add(detail(videos=(TEASER, TRAILER),
                            certificates=('18',)))
        self.url = reverse('screenings_staff:film_refresh',
                           args=[self.film.pk])

    def provenance(self, fields):
        self.film.tmdb_fields = fields
        self.film.save()
        return self.client.get(self.url).context['form']


class RefreshScreenTests(RefreshTestCase):
    """Refreshing a film from TMDb shows what's changed beside what's
    saved, and changes nothing by itself. A confirmed rating stays
    unless staff choose another (architecture 4.15, journey 13
    "Refresh")."""

    def test_films_from_tmdb_can_be_refreshed(self):
        by_hand = Film.objects.create(title='NT Live: Hamlet',
                                      duration_minutes=200)
        response = self.page()
        self.assertContains(response, self.url)
        self.assertNotContains(response, reverse(
            'screenings_staff:film_refresh', args=[by_hand.pk]))
        self.assertEqual(self.client.get(reverse(
            'screenings_staff:film_refresh', args=[by_hand.pk])).status_code,
            404)

    def test_the_changes_are_shown_beside_whats_saved(self):
        response = self.client.get(self.url)
        rows = {row['label']: row['status']
                for row in response.context['comparison']}
        self.assertEqual(rows, {
            'Title': 'Same', 'Synopsis': 'Same', 'Runtime': 'Changed',
            'Poster': 'Changed', 'Trailer': 'Same',
            'UK certificate': 'Changed'})
        page = self.text(response)
        for text in ('130 minutes', '132 minutes', 'Changed'):
            with self.subTest(text):
                self.assertIn(text, page)
        self.assertEqual(FakeTmdb.calls, [('film', 426063)])
        self.assertEqual(
            self.client.session['tmdb-refresh-426063']['runtime'], 132)

    def test_each_changed_field_offers_three_choices_kept_as_it_is(self):
        form = self.client.get(self.url).context['form']
        self.assertEqual(
            sorted(name for name in form.fields if name.startswith('take_')),
            ['take_duration_minutes', 'take_poster_path'])
        self.assertEqual(
            [label for _, label in form.fields['take_poster_path'].choices],
            ["Use TMDb's new version", 'Keep the existing TMDb text',
             'Keep ours: written by our staff'])
        self.assertEqual(form['take_duration_minutes'].value(), 'kept')
        self.assertEqual(form['trailer_key'].value(), 'keep')

    def test_a_field_of_ours_starts_as_ours(self):
        form = self.provenance(['title', 'synopsis', 'trailer_key'])
        self.assertEqual(form['take_poster_path'].value(), 'ours')

    def test_a_field_nobody_knows_about_starts_unchosen(self):
        form = self.provenance(None)
        self.assertIsNone(form['take_poster_path'].value())

    def test_a_field_tmdb_no_longer_has_can_only_be_kept(self):
        FakeTmdb.add(detail(videos=(TEASER, TRAILER), synopsis=''))
        form = self.client.get(self.url).context['form']
        self.assertEqual(dict(form.fields['take_synopsis'].choices),
                         {'kept': 'Keep the existing TMDb text',
                          'ours': 'Keep ours: written by our staff'})

    def test_a_trailer_tmdb_now_lists_as_a_clip_is_no_longer_listed(self):
        FakeTmdb.add(detail(videos=(TEASER, TRAILER, CLIP),
                            certificates=('18',)))
        self.film.trailer_key = 'cli'
        form = self.provenance(list(TMDB_TRACKED))
        self.assertEqual(form['trailer_key'].value(), 'kept')

    def test_an_empty_field_can_take_tmdbs_or_stay_empty(self):
        self.film.poster_path = ''
        form = self.provenance(['title', 'synopsis', 'trailer_key'])
        self.assertEqual(dict(form.fields['take_poster_path'].choices),
                         {'new': "Use TMDb's new version",
                          'ours': 'Leave it empty'})
        self.assertEqual(form['take_poster_path'].value(), 'ours')

    def test_a_trailer_tmdb_no_longer_lists_is_kept_as_tmdbs_or_ours(self):
        self.film.trailer_key = 'gone'
        form = self.provenance(list(TMDB_TRACKED))
        self.assertEqual(form['trailer_key'].value(), 'kept')
        self.assertIn(('ours', 'Keep ours: chosen by our staff (gone)'),
                      form.fields['trailer_key'].choices)

    def test_the_confirmed_rating_stays_chosen(self):
        response = self.client.get(self.url)
        self.assertEqual(response.context['form']['age_rating'].value(),
                         '15')
        self.assertIn('The confirmed rating is 15, and it stays unless you '
                      'choose another.', self.text(response))
        self.film.refresh_from_db()
        self.assertEqual(
            (self.film.age_rating, self.film.duration_minutes,
             self.film.content_advice, self.film.is_active),
            ('15', 130, 'Includes gory images', False))

    def test_where_the_rating_comes_from_is_kept_by_default(self):
        response = self.client.get(self.url)
        self.assertEqual(
            response.context['form']['age_rating_source'].value(), 'keep')
        self.assertIn('Keep as it is (Checked against the BBFC)',
                      self.text(response))

    def test_an_unknown_rating_source_has_to_be_chosen(self):
        self.film.age_rating_source = ''
        self.film.save()
        form = self.client.get(self.url).context['form']
        self.assertIsNone(form['age_rating_source'].value())
        self.assertNotIn('keep', dict(form.fields['age_rating_source']
                                      .choices))

    def test_tmdb_down_offers_a_retry(self):
        FakeTmdb.reachable = False
        response = self.client.get(self.url)
        self.assertIn(
            "Couldn't reach the film database, try again in a moment.",
            self.text(response))
        self.assertContains(response, 'Try again</a>')

    def test_no_token_says_its_not_set_up(self):
        FakeTmdb.configured = False
        self.assertIn("The film database isn't set up on this site.",
                      self.text(self.client.get(self.url)))

    def test_errors_are_shown_on_the_page_not_by_the_browser(self):
        self.assertContains(self.client.get(self.url),
                            '<form class="flow" method="post" novalidate>')

    def test_front_of_house_cant_refresh(self):
        self.staff.groups.clear()
        self.join('FrontOfHouse')
        self.assertEqual(self.client.get(self.url).status_code, 403)


class RefreshSaveTests(RefreshTestCase):
    """Saving a refresh takes only what staff chose, from what TMDb sent,
    and keeps the film's identity, address, screenings and staff-written
    details (architecture 4.15, journey 13 "Refresh")."""

    def setUp(self):
        super().setUp()
        self.client.get(self.url)
        screen = Screen.objects.create(name='Screen 1')
        self.layout = SeatingLayout.objects.create(screen=screen,
                                                   name='Rows')
        self.standard = TicketClass.objects.create(name='Standard')
        start = (timezone.localtime() + timedelta(days=1)).replace(
            hour=14, minute=0, second=0, microsecond=0)
        self.screening = self.show(self.film, start)
        self.before = (self.film.pk, self.film.slug)

    def show(self, film, start):
        return Screening.objects.create(
            film=film, screen=self.layout.screen, layout=self.layout,
            ticket_class=self.standard, date_time=start)

    def save(self, **choices):
        data = {'trailer_key': 'keep', 'age_rating': '15',
                'age_rating_source': 'keep', 'take_duration_minutes': 'kept',
                'take_poster_path': 'kept', **choices}
        return self.client.post(self.url, data)

    def saved(self):
        self.film.refresh_from_db()
        return self.film

    def test_saving_with_nothing_chosen_changes_nothing(self):
        response = self.save()
        self.assertRedirects(response, reverse('screenings_staff:films'),
                             fetch_redirect_response=False)
        film = self.saved()
        self.assertEqual(
            (film.duration_minutes, film.poster_path, film.trailer_key,
             film.age_rating), (130, '/old.jpg', 'tea', '15'))
        self.assertIn('Nothing was changed.',
                      self.text(self.client.get(response.url)))
        self.assertNotIn('tmdb-refresh-426063', self.client.session)

    def test_only_the_chosen_field_is_taken(self):
        old_end = self.screening.ends_at
        response = self.save(take_duration_minutes='new')
        film = self.saved()
        self.assertEqual(
            (film.duration_minutes, film.poster_path, film.title,
             film.synopsis, film.trailer_key, film.age_rating,
             film.content_advice, film.is_active),
            (132, '/old.jpg', 'Nosferatu', 'A gothic tale of obsession.',
             'tea', '15', 'Includes gory images', False))
        self.assertEqual((film.pk, film.slug), self.before)
        self.screening.refresh_from_db()
        self.assertEqual(self.screening.film_id, film.pk)
        self.assertEqual(self.screening.ends_at - old_end,
                         timedelta(minutes=2))
        self.assertIn('Nosferatu refreshed: runtime changed.',
                      self.text(self.client.get(response.url)))

    def test_a_poster_and_trailer_can_be_taken_together(self):
        response = self.save(take_poster_path='new', trailer_key='abc')
        film = self.saved()
        self.assertEqual((film.poster_path, film.trailer_key),
                         ('/a.jpg', 'abc'))
        self.assertIn('Nosferatu refreshed: poster and trailer changed.',
                      self.text(self.client.get(response.url)))

    def test_the_rating_changes_only_when_staff_choose_another(self):
        response = self.save(age_rating='18', age_rating_source='tmdb')
        film = self.saved()
        self.assertEqual((film.age_rating, film.age_rating_source),
                         ('18', 'tmdb'))
        self.assertIn('Nosferatu refreshed: rating and rating source '
                      'changed.', self.text(self.client.get(response.url)))

    def test_a_new_rating_cant_keep_the_old_source(self):
        """A BBFC check of the old rating says nothing about the new
        one (4.15)."""
        response = self.save(age_rating='18')
        self.assertIn('The rating has changed, so choose where it comes '
                      'from.', self.text(response))
        self.assertEqual(self.saved().age_rating, '15')

    def test_an_unknown_source_cant_be_kept(self):
        self.film.age_rating_source = ''
        self.film.save()
        self.client.get(self.url)
        self.assertIn('Choose where the rating comes from.',
                      self.text(self.save(age_rating_source='')))
        self.save(age_rating_source='bbfc')
        self.assertEqual(self.saved().age_rating_source, 'bbfc')

    def test_a_rating_from_tmdb_has_to_be_one_it_lists(self):
        response = self.save(age_rating_source='tmdb')
        self.assertIn("TMDb doesn't list 15 for the UK, so that rating "
                      "can't be from TMDb.", self.text(response))
        self.assertEqual(self.saved().age_rating_source, 'bbfc')

    def test_a_film_the_bbfc_hasnt_classified_needs_no_rating(self):
        self.save(age_rating='', age_rating_source='unclassified')
        film = self.saved()
        self.assertEqual((film.age_rating, film.age_rating_source),
                         ('', 'unclassified'))

    def test_keeping_ours_takes_a_field_from_tmdbs_content(self):
        response = self.save(take_poster_path='ours')
        film = self.saved()
        self.assertEqual(film.poster_path, '/old.jpg')
        self.assertNotIn('poster_path', film.tmdb_fields)
        self.assertIn('Nosferatu refreshed: only the record of what came '
                      'from TMDb changed.',
                      self.text(self.client.get(response.url)))

    def test_a_matching_field_of_ours_stays_ours(self):
        self.provenance(['duration_minutes', 'poster_path', 'trailer_key'])
        self.save()
        self.assertEqual(self.saved().tmdb_fields,
                         ['duration_minutes', 'poster_path', 'trailer_key'])

    def test_unknown_fields_are_chosen_and_matching_ones_become_tmdbs(self):
        self.provenance(None)
        response = self.save(take_duration_minutes='', take_poster_path='')
        self.assertIn('Choose which runtime to keep.', self.text(response))
        self.assertIsNone(self.saved().tmdb_fields)
        self.save(take_duration_minutes='new', take_poster_path='ours')
        self.assertEqual(self.saved().tmdb_fields, [
            'title', 'synopsis', 'duration_minutes', 'trailer_key'])

    def test_a_trailer_tmdb_no_longer_lists_can_be_kept_as_ours(self):
        self.film.trailer_key = 'gone'
        self.provenance(list(TMDB_TRACKED))
        self.save(trailer_key='ours')
        film = self.saved()
        self.assertEqual(film.trailer_key, 'gone')
        self.assertNotIn('trailer_key', film.tmdb_fields)

    def test_a_chosen_tmdb_trailer_becomes_tmdbs(self):
        self.provenance(['title', 'synopsis'])
        self.save(trailer_key='abc')
        self.assertIn('trailer_key', self.saved().tmdb_fields)

    def fetch_again(self):
        """The film last fetched 200 days ago, and TMDb asked again 20
        minutes ago."""
        self.old = timezone.now() - timedelta(days=200)
        self.film.tmdb_fetched_at = self.old
        self.film.save()
        self.fetched = timezone.now() - timedelta(minutes=20)
        with mock.patch('django.utils.timezone.now',
                        return_value=self.fetched):
            self.client.get(self.url)

    def test_taking_every_change_moves_the_fetch_date(self):
        """TMDb's content on the film is as new as TMDb's answer (4.15)."""
        self.fetch_again()
        self.save(take_duration_minutes='new', take_poster_path='new')
        self.assertEqual(self.saved().tmdb_fetched_at, self.fetched)

    def test_keeping_old_tmdb_content_keeps_the_old_date(self):
        self.fetch_again()
        self.save(take_duration_minutes='new')
        self.assertEqual(self.saved().tmdb_fetched_at, self.old)

    def test_keeping_ours_lets_the_date_move(self):
        self.fetch_again()
        self.save(take_duration_minutes='new', take_poster_path='ours')
        self.assertEqual(self.saved().tmdb_fetched_at, self.fetched)

    def test_a_trailer_kept_as_tmdbs_but_no_longer_listed_keeps_it(self):
        self.film.trailer_key = 'gone'
        self.fetch_again()
        self.save(take_duration_minutes='new', take_poster_path='new',
                  trailer_key='kept')
        self.assertEqual(self.saved().tmdb_fetched_at, self.old)

    def test_a_film_already_matching_only_moves_its_date(self):
        self.film.duration_minutes, self.film.poster_path = 132, '/a.jpg'
        self.fetch_again()
        response = self.save()
        film = self.saved()
        self.assertEqual((film.tmdb_fetched_at, film.duration_minutes),
                         (self.fetched, 132))
        self.assertIn('Nosferatu refreshed: only the record of what came '
                      'from TMDb changed.',
                      self.text(self.client.get(response.url)))

    def test_a_trailer_tmdb_didnt_send_is_refused(self):
        response = self.save(trailer_key='someone-elses')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.saved().trailer_key, 'tea')

    def test_a_runtime_clash_is_shown_and_nothing_saved(self):
        self.show(Film.objects.create(title='Metropolis',
                                      duration_minutes=150),
                  self.screening.ends_at)
        response = self.save(take_duration_minutes='new',
                             take_poster_path='new')
        self.assertEqual(response.status_code, 200)
        self.assertIn('With 132 minutes, these showings would overlap',
                      self.text(response))
        film = self.saved()
        self.assertEqual((film.duration_minutes, film.poster_path),
                         (130, '/old.jpg'))

    def test_a_clash_only_the_database_caught_is_explained(self):
        self.show(Film.objects.create(title='Metropolis',
                                      duration_minutes=150),
                  self.screening.ends_at)
        with mock.patch('screenings.services.runtime_clashes',
                        return_value=[]):
            response = self.save(take_duration_minutes='new')
        self.assertRedirects(response, self.url,
                             fetch_redirect_response=False)
        self.assertIn('Not saved. Another showing was scheduled',
                      self.text(self.client.get(self.url)))
        self.assertEqual(self.saved().duration_minutes, 130)

    def test_an_expired_refresh_is_fetched_again_and_nothing_saved(self):
        session = self.client.session
        del session['tmdb-refresh-426063']
        session.save()
        response = self.save(take_duration_minutes='new')
        self.assertRedirects(response, self.url,
                             fetch_redirect_response=False)
        self.assertEqual(self.saved().duration_minutes, 130)
        self.assertIn("That refresh had expired, so it's been fetched again.",
                      self.text(self.client.get(self.url)))
