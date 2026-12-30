import requests
from django.conf import settings

from .base import (
    FilmDetail, SearchResult, TmdbNotConfigured, TmdbProvider,
    TmdbUnavailable, Video,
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


def results(data, key):
    """The list of records under data[key]['results'], whatever shape
    TMDb's answer actually had."""
    part = data.get(key)
    found = part.get('results') if isinstance(part, dict) else None
    return [item for item in found or [] if isinstance(item, dict)]


def videos(data):
    return tuple(
        Video(key=str(item['key']), name=str(item.get('name') or ''),
              site=str(item.get('site') or ''),
              type=str(item.get('type') or ''),
              official=bool(item.get('official')),
              language=str(item.get('iso_639_1') or ''))
        for item in results(data, 'videos') if item.get('key'))


def uk_certificates(data):
    """Every distinct certificate TMDb lists for the UK, in its order."""
    found = []
    for country in results(data, 'release_dates'):
        if country.get('iso_3166_1') != 'GB':
            continue
        for release in country.get('release_dates') or []:
            certificate = (release.get('certification') or '').strip() \
                if isinstance(release, dict) else ''
            if certificate and certificate not in found:
                found.append(certificate)
    return tuple(found)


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

    def film(self, tmdb_id):
        """The detail, videos and UK release dates in one request."""
        data = self.get(f'/movie/{int(tmdb_id)}',
                        append_to_response='videos,release_dates')
        if not data.get('title'):
            raise TmdbUnavailable('TMDb sent a film without a title.')
        runtime = data.get('runtime')
        return FilmDetail(
            tmdb_id=int(data.get('id') or tmdb_id),
            title=str(data['title']),
            year=year_of(data.get('release_date')),
            synopsis=str(data.get('overview') or ''),
            runtime=runtime if isinstance(runtime, int) and runtime > 0
            else None,
            poster_path=str(data.get('poster_path') or ''),
            videos=videos(data),
            certificates=uk_certificates(data))
