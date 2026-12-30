from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class SearchResult:
    """One match for a title, enough for staff to pick the right film:
    TMDb's id, the title, the year it came out and the poster's path on
    TMDb's image server. A year or poster TMDb doesn't have is None or
    empty."""

    tmdb_id: int
    title: str
    year: int | None
    poster_path: str


class TmdbNotConfigured(Exception):
    """The site has no TMDb token, or TMDb refused the one it has.
    Trying again won't help, but films can still be added by hand."""


class TmdbUnavailable(Exception):
    """TMDb couldn't be reached, was too slow, or sent an answer that
    can't be used. Trying again in a moment may work (4.15)."""


class TmdbProvider(ABC):
    @abstractmethod
    def search(self, title):
        """Films matching a title, as SearchResults, best match first."""
