from unittest import mock

import requests
from django.test import SimpleTestCase, override_settings

from screenings.tmdb.base import (
    FilmDetail, SearchResult, TmdbNotConfigured, TmdbUnavailable, Video,
)
from screenings.tmdb.client import TmdbClient


def answer(data=None, status=200, bad_json=False):
    """A stand-in for TMDb's reply."""
    response = mock.Mock(status_code=status, ok=status < 400)
    if bad_json:
        response.json.side_effect = ValueError('not JSON')
    else:
        response.json.return_value = data
    return response


@override_settings(TMDB_API_TOKEN='a-read-token')
class TmdbClientTests(SimpleTestCase):
    """The only code that calls TMDb, and only for staff adding or
    refreshing a film (architecture 4.15, journey 13). A missing token
    and TMDb being down are told apart."""

    def search(self, reply, title='Nosferatu'):
        with mock.patch('screenings.tmdb.client.requests.get',
                        return_value=reply) as get:
            results = TmdbClient().search(title)
        return results, get

    @override_settings(TMDB_API_TOKEN='')
    def test_no_token_means_not_set_up_and_nothing_is_sent(self):
        with mock.patch('screenings.tmdb.client.requests.get') as get:
            with self.assertRaises(TmdbNotConfigured):
                TmdbClient()
        get.assert_not_called()

    def test_a_search_sends_the_token_and_the_title(self):
        _, get = self.search(answer({'results': []}))
        url = get.call_args.args[0]
        kwargs = get.call_args.kwargs
        self.assertEqual(url, 'https://api.themoviedb.org/3/search/movie')
        self.assertEqual(kwargs['params']['query'], 'Nosferatu')
        self.assertEqual(kwargs['headers']['Authorization'],
                         'Bearer a-read-token')
        self.assertIn('timeout', kwargs)

    def test_results_have_a_title_year_and_poster(self):
        """Journey 13, "Search": a list with poster, title and year."""
        results, _ = self.search(answer({'results': [
            {'id': 426063, 'title': 'Nosferatu',
             'release_date': '2024-12-25', 'poster_path': '/a.jpg'},
            {'id': 653, 'title': 'Nosferatu', 'release_date': '1922-03-04',
             'poster_path': None},
            {'id': 12, 'title': 'Nosferatu', 'release_date': ''},
        ]}))
        self.assertEqual(results, [
            SearchResult(426063, 'Nosferatu', 2024, '/a.jpg'),
            SearchResult(653, 'Nosferatu', 1922, ''),
            SearchResult(12, 'Nosferatu', None, ''),
        ])

    def test_results_without_an_id_or_title_are_left_out(self):
        results, _ = self.search(answer({'results': [
            {'title': 'No id'}, {'id': 5}, 'not a film',
            {'id': 6, 'title': 'Kept'},
        ]}))
        self.assertEqual([result.tmdb_id for result in results], [6])

    def test_an_answer_without_results_is_an_empty_list(self):
        results, _ = self.search(answer({'page': 1}))
        self.assertEqual(results, [])

    def test_a_refused_token_means_not_set_up(self):
        """A token that's wrong or revoked won't fix itself by trying
        again, so it isn't reported as TMDb being down."""
        with self.assertRaises(TmdbNotConfigured):
            self.search(answer({'status_message': 'Invalid API key'},
                               status=401))

    def test_tmdb_being_down_or_slow_means_unavailable(self):
        """Journey 13, "TMDb unreachable"."""
        failures = {
            'timeout': requests.Timeout('slow'),
            'no connection': requests.ConnectionError('down'),
        }
        for name, error in failures.items():
            with self.subTest(name):
                with mock.patch('screenings.tmdb.client.requests.get',
                                side_effect=error):
                    with self.assertRaises(TmdbUnavailable):
                        TmdbClient().search('Nosferatu')
        for name, reply in {'server error': answer(status=503),
                            'not JSON': answer(bad_json=True),
                            'not an object': answer(['a list'])}.items():
            with self.subTest(name):
                with self.assertRaises(TmdbUnavailable):
                    self.search(reply)


NOSFERATU = {
    'id': 426063, 'title': 'Nosferatu', 'release_date': '2024-12-25',
    'overview': 'A gothic tale of obsession.', 'runtime': 132,
    'poster_path': '/a.jpg',
    'videos': {'results': [
        {'key': 'abc', 'name': 'Official Trailer', 'site': 'YouTube',
         'type': 'Trailer', 'official': True, 'iso_639_1': 'en'},
        {'key': 'def', 'name': 'A clip', 'site': 'Vimeo', 'type': 'Clip',
         'official': False, 'iso_639_1': 'de'},
        {'name': 'No key'},
    ]},
    'release_dates': {'results': [
        {'iso_3166_1': 'US', 'release_dates': [{'certification': 'R'}]},
        {'iso_3166_1': 'GB', 'release_dates': [
            {'certification': '15', 'type': 3},
            {'certification': '', 'type': 4},
            {'certification': '15', 'type': 5},
        ]},
    ]},
}


@override_settings(TMDB_API_TOKEN='a-read-token')
class TmdbFilmTests(SimpleTestCase):
    """A film's detail, videos and UK certificates in one request
    (architecture 4.15 step 2, journey 13 "Review")."""

    def film(self, data):
        with mock.patch('screenings.tmdb.client.requests.get',
                        return_value=answer(data)) as get:
            detail = TmdbClient().film(426063)
        return detail, get

    def test_one_request_brings_the_videos_and_release_dates(self):
        _, get = self.film(NOSFERATU)
        self.assertEqual(get.call_count, 1)
        self.assertEqual(get.call_args.args[0],
                         'https://api.themoviedb.org/3/movie/426063')
        self.assertEqual(get.call_args.kwargs['params']['append_to_response'],
                         'videos,release_dates')

    def test_the_detail_is_read_from_the_answer(self):
        detail, _ = self.film(NOSFERATU)
        self.assertEqual(detail, FilmDetail(
            tmdb_id=426063, title='Nosferatu', year=2024,
            synopsis='A gothic tale of obsession.', runtime=132,
            poster_path='/a.jpg',
            videos=(
                Video('abc', 'Official Trailer', 'YouTube', 'Trailer', True,
                      'en'),
                Video('def', 'A clip', 'Vimeo', 'Clip', False, 'de'),
            ),
            certificates=('15',)))

    def test_every_uk_certificate_is_kept_so_a_conflict_shows(self):
        data = dict(NOSFERATU, release_dates={'results': [
            {'iso_3166_1': 'GB', 'release_dates': [
                {'certification': '12A'}, {'certification': '15'},
                {'certification': '12A'},
            ]},
        ]})
        detail, _ = self.film(data)
        self.assertEqual(detail.certificates, ('12A', '15'))

    def test_an_incomplete_answer_leaves_gaps_for_staff(self):
        """Missing pieces come back empty, so the review screen asks
        for them instead of guessing (4.15)."""
        detail, _ = self.film({'id': 426063, 'title': 'Nosferatu',
                               'runtime': 0, 'videos': None})
        self.assertEqual(
            (detail.year, detail.synopsis, detail.runtime,
             detail.poster_path, detail.videos, detail.certificates),
            (None, '', None, '', (), ()))

    def test_an_answer_without_a_title_cant_be_used(self):
        with self.assertRaises(TmdbUnavailable):
            self.film({'id': 426063, 'runtime': 132})
