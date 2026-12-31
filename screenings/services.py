from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from .models import Film, Screening, ScreeningPrice, Seat, SeatingLayout


def fill_prices(screening):
    """Give a screening a price for each ticket type its film can be
    booked with, starting from the ticket class's default. Companion
    tickets are free. A price already set is left alone, so staff
    adjust any line afterwards (architecture 4.1)."""
    default = screening.ticket_class.default_price_pence
    already_priced = screening.prices.values('ticket_type')
    for ticket_type in screening.film.ticket_types().exclude(
            pk__in=already_priced):
        if ticket_type.is_companion:
            price = 0
        elif default is None:
            continue
        else:
            price = default
        ScreeningPrice.objects.create(
            screening=screening, ticket_type=ticket_type, price_pence=price,
        )


# Each of Render's workers has its own cache, and a change clears only
# the one that made it, so a copy never lasts longer than this (4.34).
LAYOUT_CACHE_SECONDS = 60


def layout_cache_key(screen_id, layout_id):
    return f'seat-layout:{screen_id}:{layout_id}'


def layout_seats(screen_id, layout_id):
    """A screen's fixed seats plus one layout's, in use, in grid order:
    the shape of the room, which rarely changes. Cached per layout and
    cleared whenever a seat or layout of the screen changes. Who holds
    or has bought a seat is never cached (4.33)."""
    key = layout_cache_key(screen_id, layout_id)
    seats = cache.get(key)
    if seats is None:
        seats = list(Seat.objects.filter(
            Q(layout__isnull=True) | Q(layout=layout_id),
            screen=screen_id, is_active=True,
        ).order_by('row_index', 'column_index'))
        cache.set(key, seats, LAYOUT_CACHE_SECONDS)
    return seats


def clear_layout_seats(screen_id):
    """Forget every cached layout of a screen. A fixed seat belongs to
    all of them, so any change clears the lot."""
    layouts = SeatingLayout.objects.filter(screen=screen_id)
    cache.delete_many([
        layout_cache_key(screen_id, layout_id)
        for layout_id in layouts.values_list('pk', flat=True)
    ])


class RuntimeClash(Exception):
    """A new runtime would make an upcoming screening run into another
    showing on its screen. clashes pairs each one with what it would
    hit, and is empty when only the database caught it, because another
    showing was scheduled in the meantime (4.1)."""

    def __init__(self, clashes):
        self.clashes = clashes
        super().__init__(clashes)


def upcoming_screenings(film):
    """The film's screenings that a new runtime moves: not yet started
    and not cancelled. Earlier ones stay as they happened."""
    return film.screenings.filter(cancelled_at__isnull=True,
                                  date_time__gt=timezone.now())


def runtime_clashes(film, runtime):
    """Each upcoming screening that would overlap another showing on
    its screen if the film ran for runtime minutes, with that showing,
    in time order. Two showings of the film are paired once."""
    upcoming = list(upcoming_screenings(film).select_related('film'))
    if not upcoming:
        return []
    ends = {s.pk: s.calculate_ends_at(runtime) for s in upcoming}
    nearby = list(Screening.objects.filter(
        screen__in={s.screen_id for s in upcoming},
        cancelled_at__isnull=True,
        date_time__lt=max(ends.values()),
        ends_at__gt=min(s.date_time for s in upcoming),
    ).select_related('film', 'screen'))
    clashes = []
    for screening in upcoming:
        for other in nearby:
            if (other.pk == screening.pk
                    or other.screen_id != screening.screen_id
                    or (other.pk in ends
                        and other.date_time < screening.date_time)):
                continue
            if (other.date_time < ends[screening.pk]
                    and ends.get(other.pk, other.ends_at)
                    > screening.date_time):
                clashes.append((screening, other))
    return sorted(clashes, key=lambda pair: pair[0].date_time)


def save_film(film):
    """Save a film. A changed runtime moves the end of every upcoming
    screening in the same transaction, or nothing is saved if one would
    then overlap another showing (4.1). The film's screenings are
    locked while that's checked, and the overlap constraint catches a
    showing scheduled anywhere else in the meantime. A new film has no
    screenings yet, so it's simply saved, and any database error is
    its own."""
    if film.pk is None:
        film.save()
        return
    try:
        with transaction.atomic():
            saved = Film.objects.select_for_update().filter(
                pk=film.pk).values_list('duration_minutes', flat=True)
            if saved.get() == film.duration_minutes:
                film.save()
                return
            upcoming = list(upcoming_screenings(film).select_for_update())
            clashes = runtime_clashes(film, film.duration_minutes)
            if clashes:
                raise RuntimeClash(clashes)
            film.save()
            for screening in upcoming:
                screening.ends_at = screening.calculate_ends_at(
                    film.duration_minutes)
            Screening.objects.bulk_update(upcoming, ['ends_at'])
    except IntegrityError:
        raise RuntimeClash([])
