from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from regal.ratelimit import over_limit
from staff.views import staff_permission_required

from .forms import FilmReviewForm, FilmSearchForm
from .models import TMDB_IMAGES, Film
from .tmdb import get_tmdb
from .tmdb.base import TmdbNotConfigured, TmdbUnavailable
from .tmdb.review import (
    rating_note, suggested_rating, suggested_trailer, to_session,
    trailer_choices,
)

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


def review_key(tmdb_id):
    return f'tmdb-review-{tmdb_id}'


@require_GET
@staff_permission_required('screenings.manage_films')
def film_review(request, tmdb_id):
    """What TMDb has for one film, filled in for staff to check. Nothing
    is saved here. What TMDb sent is kept in the session, so saving
    doesn't need TMDb again (4.15 steps 2 and 3, journey 13)."""
    film = Film.objects.filter(tmdb_id=tmdb_id).first()
    if film:
        messages.info(request, f'{film.title} has already been added.')
        return redirect('admin:screenings_film_change', film.pk)
    try:
        detail = get_tmdb().film(tmdb_id)
    except TmdbNotConfigured:
        return render(request, 'screenings/staff/film_review.html',
                      {'problem': 'not_configured'})
    except TmdbUnavailable:
        return render(request, 'screenings/staff/film_review.html',
                      {'problem': 'unavailable'})
    request.session[review_key(tmdb_id)] = to_session(detail)
    form = FilmReviewForm(
        trailers=trailer_choices(detail.videos),
        rating_note=rating_note(detail.certificates),
        initial={
            'title': detail.title, 'synopsis': detail.synopsis,
            'duration_minutes': detail.runtime,
            'age_rating': suggested_rating(detail.certificates),
            'trailer_key': suggested_trailer(detail.videos),
            'is_active': True,
        })
    return render(request, 'screenings/staff/film_review.html', {
        'detail': detail, 'form': form,
        'poster': f'{TMDB_IMAGES}/w342/{detail.poster_path.lstrip("/")}'
        if detail.poster_path else '',
    })
