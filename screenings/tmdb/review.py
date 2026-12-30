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


def youtube(videos):
    return [video for video in videos if video.site == 'YouTube']


def trailer_choices(videos):
    """The YouTube videos staff can choose as the trailer, then none.
    The film page only embeds YouTube."""
    official = {True: 'official', False: 'not official'}
    return [
        (video.key, f'{video.name} ({video.type}, {official[video.official]}'
                    f'{", " + video.language if video.language else ""})')
        for video in youtube(videos)
    ] + [('', 'No trailer')]


def suggested_trailer(videos):
    """An official English trailer, then any official trailer, then any
    trailer, all on YouTube, or none (4.15)."""
    trailers = [video for video in youtube(videos) if video.type == 'Trailer']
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


def status(now, new):
    if new in ('', None, ()):
        return 'TMDb has none'
    return 'Same' if now == new else 'Changed'


def comparison(film, detail):
    """What's saved beside what TMDb has now, field by field, for the
    refresh screen (4.15). field is set where staff can take TMDb's
    value: only a changed one, and never the rating."""
    new = {'title': detail.title, 'synopsis': detail.synopsis,
           'duration_minutes': detail.runtime,
           'poster_path': detail.poster_path}
    rows = [{
        'field': field if status(getattr(film, field), new[field])
        == 'Changed' else None,
        'label': label, 'now': getattr(film, field), 'new': new[field],
        'status': status(getattr(film, field), new[field]),
    } for field, label in TAKEABLE]
    keys = [video.key for video in youtube(detail.videos)]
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
