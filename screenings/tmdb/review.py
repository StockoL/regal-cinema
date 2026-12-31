"""What the review screen suggests from TMDb's answer (4.15 step 3). A
UK certificate is advice for staff, never a decision: only a single
certificate the site recognises is filled in."""

from dataclasses import asdict
from datetime import datetime

from django.utils.text import get_text_list

from ..models import TMDB_TRACKED, Film
from .base import FilmDetail, Video

RATINGS = set(Film.AgeRating.values)
CHECK = "Check the BBFC's rating and choose one."


def suggested_rating(certificates):
    """The rating to fill in, or '' when staff have to judge it."""
    if len(certificates) == 1 and certificates[0] in RATINGS:
        return certificates[0]
    return ''


def rating_note(certificates):
    """What TMDb listed for the UK, and what staff should do about it."""
    if not certificates:
        return f"TMDb doesn't list a UK certificate. {CHECK}"
    listed = get_text_list(list(certificates), 'and')
    if len(certificates) > 1:
        return f"TMDb lists {listed} for the UK, which don't agree. {CHECK}"
    if certificates[0] not in RATINGS:
        return (f"TMDb lists {listed} for the UK, which isn't one of the "
                f'ratings here. {CHECK}')
    return f'TMDb lists {listed} for the UK. Check it before saving.'


def offered(videos):
    """The videos staff can choose as the trailer: trailers and teasers
    on YouTube, which is all the film page embeds. Clips and featurettes
    are left out, as a film can have dozens."""
    return [video for video in videos if video.site == 'YouTube'
            and video.type in ('Trailer', 'Teaser')]


def trailer_choices(videos):
    """The videos staff can choose as the trailer, then none."""
    official = {True: 'official', False: 'not official'}
    return [
        (video.key, f'{video.name} ({video.type}, {official[video.official]}'
                    f'{", " + video.language if video.language else ""})')
        for video in offered(videos)
    ] + [('', 'No trailer')]


def suggested_trailer(videos):
    """An official English trailer, then any official trailer, then any
    trailer, all on YouTube, or none (4.15)."""
    trailers = [video for video in offered(videos) if video.type == 'Trailer']
    for test in (lambda v: v.official and v.language == 'en',
                 lambda v: v.official, lambda v: True):
        for video in trailers:
            if test(video):
                return video.key
    return ''


def to_session(detail, fetched_at):
    """A FilmDetail as plain data the session can keep, with when TMDb
    sent it."""
    return {**asdict(detail), 'fetched_at': fetched_at.isoformat()}


def fetched_at(data):
    return datetime.fromisoformat(data['fetched_at'])


def from_session(data):
    data = {key: value for key, value in data.items() if key != 'fetched_at'}
    return FilmDetail(**{
        **data,
        'videos': tuple(Video(**video) for video in data['videos']),
        'certificates': tuple(data['certificates']),
    })


def supplied_fields(detail, trailer_key):
    """The tracked fields a new film takes from TMDb: those it sent, even
    if staff tidied them, and the trailer if one was chosen, as only
    TMDb's are offered. What staff filled in where TMDb sent nothing is
    ours (4.15)."""
    sent = {'title': detail.title, 'synopsis': detail.synopsis,
            'duration_minutes': detail.runtime,
            'poster_path': detail.poster_path, 'trailer_key': trailer_key}
    return [field for field in TMDB_TRACKED if sent[field]]


# The fields a refresh can take from TMDb, and their labels.
TAKEABLE = [('title', 'Title'), ('synopsis', 'Synopsis'),
            ('duration_minutes', 'Runtime'), ('poster_path', 'Poster')]

# What staff can do with a field TMDb's answer doesn't match: take
# TMDb's new version, keep the old one as TMDb's, or keep it as ours.
USE_NEW, KEEP_TMDB, KEEP_OURS = 'new', 'kept', 'ours'


def new_values(detail):
    return {'title': detail.title, 'synopsis': detail.synopsis,
            'duration_minutes': detail.runtime,
            'poster_path': detail.poster_path}


def kept_default(film, field, has_now):
    """The choice that leaves a field as it's recorded now. When nobody
    knows whose it is, there's none, so staff have to choose (4.15)."""
    if not has_now:
        return KEEP_OURS
    if film.tmdb_fields is None:
        return None
    return KEEP_TMDB if field in film.tmdb_fields else KEEP_OURS


def trailer_keep(film, detail):
    """The choices that keep the saved trailer, and which is chosen. One
    TMDb still lists matches it, but one it doesn't list is kept either
    as TMDb's or as ours."""
    current = film.trailer_key
    if not current:
        return [('keep', 'Keep having no trailer')], 'keep'
    if current in [video.key for video in offered(detail.videos)]:
        return [('keep', f'Keep the current one ({current})')], 'keep'
    return [(KEEP_TMDB, f'Keep the existing TMDb trailer ({current})'),
            (KEEP_OURS, f'Keep ours: chosen by our staff ({current})')], \
        kept_default(film, 'trailer_key', True)


def refreshed_fields(film, detail, chosen):
    """Which tracked fields hold TMDb's content once staff's choices are
    saved, worked out before they're applied. A field matching TMDb's
    answer stays TMDb's, or becomes TMDb's if nobody knew, but one of
    ours stays ours. A field staff chose for is whatever they chose
    (4.15)."""
    before = film.tmdb_fields
    new = new_values(detail)
    fields = set()
    for field, _ in TAKEABLE:
        choice = chosen.get(f'take_{field}')
        now = getattr(film, field)
        matching = (choice is None and now and now == new[field]
                    and (before is None or field in before))
        if choice in (USE_NEW, KEEP_TMDB) or matching:
            fields.add(field)
    trailer = chosen['trailer_key']
    keys = [video.key for video in offered(detail.videos)]
    if (trailer == KEEP_TMDB or trailer in keys
            or (trailer == 'keep' and film.trailer_key
                and (before is None or 'trailer_key' in before))):
        fields.add('trailer_key')
    return [field for field in TMDB_TRACKED if field in fields]


def still_current(film, detail):
    """Whether every field recorded as TMDb's matches TMDb's answer, so
    the film's TMDb content is as new as the answer. A rating from TMDb
    always matches, as the forms only take one TMDb lists (4.15)."""
    new = new_values(detail)
    keys = [video.key for video in offered(detail.videos)]
    return all(
        film.trailer_key in keys if field == 'trailer_key'
        else getattr(film, field) == new[field]
        for field in film.tmdb_fields)


def status(now, new):
    if new in ('', None, ()):
        return 'TMDb has none'
    return 'Same' if now == new else 'Changed'


def choosable(now, new):
    """Whether staff choose what to keep: TMDb has changed it, or no
    longer has what's saved."""
    return status(now, new) == 'Changed' or (
        status(now, new) == 'TMDb has none' and bool(now))


def comparison(film, detail):
    """What's saved beside what TMDb has now, field by field, for the
    refresh screen (4.15). field is set where staff choose what to keep:
    a changed one, or one TMDb no longer has, and never the rating."""
    new = new_values(detail)
    rows = [{
        'field': field if choosable(getattr(film, field), new[field])
        else None,
        'label': label, 'now': getattr(film, field), 'new': new[field],
        'status': status(getattr(film, field), new[field]),
    } for field, label in TAKEABLE]
    keys = [video.key for video in offered(detail.videos)]
    rows.append({
        'field': None, 'label': 'Trailer', 'now': film.trailer_key,
        'new': suggested_trailer(detail.videos),
        'status': 'Same' if film.trailer_key in keys
        or (not film.trailer_key and not keys) else status(
            film.trailer_key, suggested_trailer(detail.videos))})
    certificates = detail.certificates
    rows.append({
        'field': None, 'label': 'UK certificate', 'now': film.age_rating,
        'new': get_text_list(list(certificates), 'and'),
        'status': status((film.age_rating,), certificates)})
    return rows
