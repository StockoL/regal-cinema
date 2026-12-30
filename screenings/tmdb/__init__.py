"""Film data from TMDb, for staff adding or refreshing a film only
(architecture 4.15). Customer pages read the local catalogue and never
call TMDb. Views ask get_tmdb() for the provider, so the tests can swap
in the fake."""

from django.conf import settings
from django.utils.module_loading import import_string


def get_tmdb():
    """The configured provider. Raises TmdbNotConfigured when the site
    has no token."""
    return import_string(settings.TMDB_PROVIDER)()
