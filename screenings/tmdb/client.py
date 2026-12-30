import requests
from django.conf import settings

from .base import (
    SearchResult, TmdbNotConfigured, TmdbProvider, TmdbUnavailable,
)

API = 'https://api.themoviedb.org/3'
# Seconds to connect, then to wait for the answer. Staff are waiting on
# the page, so a slow TMDb is reported rather than waited out.
TIMEOUT = (3.05, 10)
# Enough to find a remake or a re-release without a long list.
MOST_RESULTS = 10


def year_of(date):
    """The year from TMDb's YYYY-MM-DD date, or None without one."""
    year = str(date or '')[:4]
    return int(year) if year.isdigit() else None


class TmdbClient(TmdbProvider):
    """TMDb's API, with the site's read access token. The only code
    that calls TMDb (4.15)."""

    def __init__(self):
        if not settings.TMDB_API_TOKEN:
            raise TmdbNotConfigured('There is no TMDb token.')
        self.headers = {
            'Authorization': f'Bearer {settings.TMDB_API_TOKEN}',
            'Accept': 'application/json',
        }

    def get(self, path, **params):
        try:
            response = requests.get(
                f'{API}{path}', params={'language': 'en-GB', **params},
                headers=self.headers, timeout=TIMEOUT)
        except requests.RequestException as error:
            raise TmdbUnavailable(str(error)) from error
        if response.status_code == 401:
            raise TmdbNotConfigured('TMDb refused the token.')
        if not response.ok:
            raise TmdbUnavailable(f'TMDb answered {response.status_code}.')
        try:
            data = response.json()
        except ValueError as error:
            raise TmdbUnavailable('TMDb sent something other than JSON.') \
                from error
        if not isinstance(data, dict):
            raise TmdbUnavailable('TMDb sent an answer of the wrong shape.')
        return data

    def search(self, title):
        data = self.get('/search/movie', query=title, include_adult='false')
        results = []
        for item in data.get('results') or []:
            if (not isinstance(item, dict) or not item.get('id')
                    or not item.get('title')):
                continue
            results.append(SearchResult(
                tmdb_id=int(item['id']), title=str(item['title']),
                year=year_of(item.get('release_date')),
                poster_path=str(item.get('poster_path') or '')))
        return results[:MOST_RESULTS]
