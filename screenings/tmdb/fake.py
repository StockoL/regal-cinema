from .base import (
    SearchResult, TmdbNotConfigured, TmdbProvider, TmdbUnavailable,
)


class FakeTmdb(TmdbProvider):
    """Stands in for TMDb in the tests. Films are added with add(), and
    what it was asked for is kept in calls. A test can make it act as
    if there's no token or TMDb is down, and reset() clears it all."""

    films = {}
    calls = []
    configured = True
    reachable = True

    @classmethod
    def reset(cls):
        cls.films.clear()
        cls.calls.clear()
        cls.configured = True
        cls.reachable = True

    @classmethod
    def add(cls, detail):
        cls.films[detail.tmdb_id] = detail

    def __init__(self):
        if not self.configured:
            raise TmdbNotConfigured('The fake was told it has no token.')

    def answer(self, *call):
        if not self.reachable:
            raise TmdbUnavailable('The fake was told TMDb is down.')
        self.calls.append(call)

    def search(self, title):
        self.answer('search', title)
        return [
            SearchResult(film.tmdb_id, film.title, film.year,
                         film.poster_path)
            for film in self.films.values()
            if title.casefold() in film.title.casefold()
        ]

    def film(self, tmdb_id):
        self.answer('film', tmdb_id)
        try:
            return self.films[tmdb_id]
        except KeyError:
            raise TmdbUnavailable('The fake has no such film.') from None
