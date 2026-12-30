from unittest import mock

import requests
from django.test import SimpleTestCase, override_settings

from screenings.tmdb.base import (
    SearchResult, TmdbNotConfigured, TmdbUnavailable,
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
