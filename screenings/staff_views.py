from django.contrib import messages
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.text import get_text_list
from django.views.decorators.http import require_http_methods

from regal.ratelimit import over_limit
from staff.views import staff_permission_required

from .admin import LATE_CLASH, clash_message
from .forms import FilmRefreshForm, FilmReviewForm, FilmSearchForm
from .models import TMDB_IMAGES, Film
from .tmdb import get_tmdb
from .tmdb.base import TmdbNotConfigured, TmdbUnavailable
from .services import RuntimeClash, save_film
from .tmdb.review import (
    KEEP_OURS, KEEP_TMDB, TAKEABLE, USE_NEW, comparison, fetched_at,
    from_session, kept_default, new_values, rating_note, refreshed_fields,
    still_current, suggested_rating, suggested_trailer, supplied_fields,
    to_session, trailer_choices, trailer_keep,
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


def added_film(tmdb_id):
    return Film.objects.filter(tmdb_id=tmdb_id).first()


def go_to_added(request, film):
    messages.info(request, f'{film.title} has already been added.')
    return redirect('admin:screenings_film_change', film.pk)


def review_form(detail, data=None):
    """The review form for what TMDb sent, filled in with its
    suggestions. Only its own trailers can be chosen."""
    return FilmReviewForm(
        data, trailers=trailer_choices(detail.videos),
        rating_note=rating_note(detail.certificates),
        certificates=detail.certificates,
        initial={
            'title': detail.title, 'synopsis': detail.synopsis,
            'duration_minutes': detail.runtime,
            'age_rating': suggested_rating(detail.certificates),
            'trailer_key': suggested_trailer(detail.videos),
            'is_active': True,
        })


def poster(path, size='w342'):
    return f'{TMDB_IMAGES}/{size}/{path.lstrip("/")}' if path else ''


def show_review(request, detail, form):
    return render(request, 'screenings/staff/film_review.html', {
        'detail': detail, 'form': form, 'poster': poster(detail.poster_path),
    })


def add_reviewed_film(request, tmdb_id, kept, form):
    """Save the film as staff confirmed it, with when TMDb sent it and
    which fields are TMDb's. Someone else adding the same film first is
    caught by its unique TMDb id (4.15 step 4)."""
    detail = from_session(kept)
    film = Film(tmdb_id=detail.tmdb_id, poster_path=detail.poster_path,
                tmdb_fetched_at=fetched_at(kept),
                tmdb_fields=supplied_fields(
                    detail, form.cleaned_data['trailer_key']),
                **form.cleaned_data)
    try:
        with transaction.atomic():
            save_film(film)
    except IntegrityError:
        first = added_film(tmdb_id)
        if first is None:
            raise
        request.session.pop(review_key(tmdb_id), None)
        return go_to_added(request, first)
    request.session.pop(review_key(tmdb_id), None)
    messages.success(request, f'{film.title} has been added.')
    return redirect('screenings_staff:films')


@require_http_methods(['GET', 'POST'])
@staff_permission_required('screenings.manage_films')
def film_review(request, tmdb_id):
    """What TMDb has for one film, filled in for staff to check, and
    saved only when they add it. What TMDb sent is kept in the session,
    so saving doesn't need TMDb again (4.15, journey 13)."""
    film = added_film(tmdb_id)
    if film:
        return go_to_added(request, film)
    if request.method == 'POST':
        kept = request.session.get(review_key(tmdb_id))
        if kept is None:
            messages.warning(request, (
                "That review had expired, so it's been fetched again. "
                'Check it before adding.'))
            return redirect(request.path)
        detail = from_session(kept)
        form = review_form(detail, request.POST)
        if form.is_valid():
            return add_reviewed_film(request, tmdb_id, kept, form)
        return show_review(request, detail, form)
    try:
        detail = get_tmdb().film(tmdb_id)
    except TmdbNotConfigured:
        return render(request, 'screenings/staff/film_review.html',
                      {'problem': 'not_configured'})
    except TmdbUnavailable:
        return render(request, 'screenings/staff/film_review.html',
                      {'problem': 'unavailable'})
    request.session[review_key(tmdb_id)] = to_session(detail, timezone.now())
    return show_review(request, detail, review_form(detail))


def refresh_key(film):
    return f'tmdb-refresh-{film.tmdb_id}'


def refresh_form(film, detail, data=None):
    """The refresh form for what TMDb sent: a choice for each field that
    doesn't match, TMDb's trailers, and the rating as confirmed."""
    note = rating_note(detail.certificates)
    if film.age_rating:
        note += (f' The confirmed rating is {film.age_rating}, and it stays '
                 'unless you choose another.')
    takeable = [(row['field'], row['label'], bool(row['now']),
                 row['new'] not in ('', None))
                for row in comparison(film, detail) if row['field']]
    keep, kept_trailer = trailer_keep(film, detail)
    return FilmRefreshForm(
        data, takeable=takeable,
        trailers=keep + trailer_choices(detail.videos),
        rating_note=note, certificates=detail.certificates, film=film,
        initial={'trailer_key': kept_trailer, 'age_rating': film.age_rating,
                 'age_rating_source': 'keep' if film.age_rating_source
                 else None, **{
                     f'take_{field}': kept_default(film, field, has_now)
                     for field, _, has_now, _ in takeable}})


def show_refresh(request, film, detail, form):
    return render(request, 'screenings/staff/film_refresh.html', {
        'film': film, 'detail': detail, 'form': form,
        'comparison': comparison(film, detail),
        'poster_now': poster(film.poster_path, 'w92'),
        'poster_new': poster(detail.poster_path, 'w92'),
    })


def take_refresh(film, detail, chosen, fetched):
    """Put what staff chose from TMDb's answer on the film, with which
    fields are TMDb's now, and say what changed. Anything not chosen is
    left as it was. The fetch date moves only if none of TMDb's content
    is kept from an older answer (4.15)."""
    fields = refreshed_fields(film, detail, chosen)
    new = new_values(detail)
    changed = []
    for field, label in TAKEABLE:
        if chosen.get(f'take_{field}') == USE_NEW:
            setattr(film, field, new[field])
            changed.append(label.lower())
    film.tmdb_fields = fields
    if chosen['trailer_key'] not in ('keep', KEEP_TMDB, KEEP_OURS,
                                     film.trailer_key):
        film.trailer_key = chosen['trailer_key']
        changed.append('trailer')
    if chosen['age_rating'] != film.age_rating:
        film.age_rating = chosen['age_rating']
        changed.append('rating')
    if chosen['age_rating_source'] not in ('keep', film.age_rating_source):
        film.age_rating_source = chosen['age_rating_source']
        changed.append('rating source')
    if still_current(film, detail):
        film.tmdb_fetched_at = fetched
    return changed


def save_refresh(request, film, kept, form):
    """Save what staff chose through save_film, so a new runtime moves
    the upcoming screenings or, if one would clash, nothing is saved
    (4.1, 4.15)."""
    detail = from_session(kept)
    record = (film.tmdb_fields, film.tmdb_fetched_at)
    changed = take_refresh(film, detail, form.cleaned_data, fetched_at(kept))
    if changed or (film.tmdb_fields, film.tmdb_fetched_at) != record:
        try:
            save_film(film)
        except RuntimeClash as clash:
            film.refresh_from_db()
            if not clash.clashes:
                messages.error(request, LATE_CLASH)
                return redirect(request.path)
            form.add_error('take_duration_minutes', clash_message(
                detail.runtime, clash.clashes))
            return show_refresh(request, film, detail, form)
    request.session.pop(refresh_key(film), None)
    if changed:
        messages.success(request, f'{film.title} refreshed: '
                         f"{get_text_list(changed, 'and')} changed.")
    elif (film.tmdb_fields, film.tmdb_fetched_at) != record:
        messages.success(request, f'{film.title} refreshed: only the '
                         'record of what came from TMDb changed.')
    else:
        messages.info(request, 'Nothing was changed.')
    return redirect('screenings_staff:films')


@require_http_methods(['GET', 'POST'])
@staff_permission_required('screenings.manage_films')
def film_refresh(request, pk):
    """What TMDb has now for a film already saved, beside what's saved,
    and saving only what staff choose from it. Content advice, whether
    it's on sale, its address and its screenings are never touched, and
    the rating stays as confirmed unless staff choose another (4.15,
    journey 13)."""
    film = get_object_or_404(Film, pk=pk, tmdb_id__isnull=False)
    if request.method == 'POST':
        kept = request.session.get(refresh_key(film))
        if kept is None:
            messages.warning(request, (
                "That refresh had expired, so it's been fetched again. "
                'Check it before saving.'))
            return redirect(request.path)
        detail = from_session(kept)
        form = refresh_form(film, detail, request.POST)
        if form.is_valid():
            return save_refresh(request, film, kept, form)
        return show_refresh(request, film, detail, form)
    try:
        detail = get_tmdb().film(film.tmdb_id)
    except TmdbNotConfigured:
        return render(request, 'screenings/staff/film_refresh.html',
                      {'film': film, 'problem': 'not_configured'})
    except TmdbUnavailable:
        return render(request, 'screenings/staff/film_refresh.html',
                      {'film': film, 'problem': 'unavailable'})
    request.session[refresh_key(film)] = to_session(detail, timezone.now())
    return show_refresh(request, film, detail, refresh_form(film, detail))
