"""What the review screen suggests from TMDb's answer (4.15 step 3). A
UK certificate is advice for staff, never a decision: only a single
certificate the site recognises is filled in."""

from dataclasses import asdict

from django.utils.text import get_text_list

from ..models import Film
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


def to_session(detail):
    """A FilmDetail as plain data the session can keep."""
    return asdict(detail)


def from_session(data):
    return FilmDetail(**{
        **data,
        'videos': tuple(Video(**video) for video in data['videos']),
        'certificates': tuple(data['certificates']),
    })
