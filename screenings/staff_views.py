from django.shortcuts import render

from regal.ratelimit import over_limit
from staff.views import staff_permission_required

from .forms import FilmSearchForm
from .models import TMDB_IMAGES, Film
from .tmdb import get_tmdb
from .tmdb.base import TmdbNotConfigured, TmdbUnavailable

# Searches use the site's TMDb token, so a stuck button or a script
# can't run through TMDb's limits for everyone (4.15, 4.29).
SEARCHES_ALLOWED = 30
SEARCH_WINDOW_SECONDS = 10 * 60


def search_tmdb(request, title):
    """TMDb's matches for a title, each with the local film it's
    already been added as, or the problem that stopped the search."""
    if over_limit(request, 'film-search', SEARCHES_ALLOWED,
                  SEARCH_WINDOW_SECONDS):
        return None, 'busy'
    try:
        found = get_tmdb().search(title)
    except TmdbNotConfigured:
        return None, 'not_configured'
    except TmdbUnavailable:
        return None, 'unavailable'
    added = dict(Film.objects.filter(
        tmdb_id__in=[result.tmdb_id for result in found]).values_list(
        'tmdb_id', 'pk'))
    return [{
        'result': result,
        'poster': f'{TMDB_IMAGES}/w92/{result.poster_path.lstrip("/")}'
        if result.poster_path else '',
        'film_pk': added.get(result.tmdb_id),
    } for result in found], None


@staff_permission_required('screenings.manage_films')
def films(request):
    """The local catalogue, and a search of TMDb to add a film. TMDb is
    only called when staff search (4.15, journey 13)."""
    form = FilmSearchForm(request.GET or None)
    results = problem = None
    if form.is_bound and form.is_valid():
        results, problem = search_tmdb(request, form.cleaned_data['title'])
    return render(request, 'screenings/staff/films.html', {
        'form': form,
        'title': form.cleaned_data.get('title') if form.is_bound
        and form.is_valid() else '',
        'results': results,
        'problem': problem,
        'films': Film.objects.order_by('title'),
    }, status=429 if problem == 'busy' else 200)
