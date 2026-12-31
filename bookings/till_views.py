from datetime import timedelta

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from screenings.models import Screening
from staff.views import staff_permission_required
from venue.models import get_settings

from .services import seat_plan, seats_left

# How far ahead the till lists screenings: a walk-up sale is nearly
# always for today, and sometimes for later in the week.
TILL_DAYS = 7


@staff_permission_required('bookings.create_in_venue_booking')
def till_screenings(request):
    """The first step of a sale at the till: the screenings staff can
    still sell, private ones included (4.14, 4.19)."""
    venue = get_settings()
    now = timezone.now()
    screenings = (
        Screening.objects
        .filter(cancelled_at__isnull=True,
                date_time__gt=now - timedelta(minutes=venue.trailer_minutes),
                date_time__date__lt=(timezone.localdate()
                                     + timedelta(days=TILL_DAYS)))
        .select_related('film', 'screen')
        .order_by('date_time')
    )
    rows = [
        {'screening': screening, 'seats_left': seats_left(screening),
         'online_closed': screening.online_sales_closed_under(venue)}
        for screening in screenings if screening.till_open_under(venue, now)
    ]
    return render(request, 'bookings/staff/till_screenings.html', {
        'rows': rows, 'online_paused': venue.online_sales_paused,
    })


def till_key_for(screening):
    """The session key for seats chosen at the till, kept apart from
    the online flow's so the two never mix in one browser."""
    return f'till:{screening.pk}'


@staff_permission_required('bookings.create_in_venue_booking')
def till_seats(request, pk):
    """Choosing seats at the till, on the same seat map and the same
    rules about who holds what as the online flow (4.14)."""
    screening = get_object_or_404(
        Screening.objects.select_related('film', 'screen'), pk=pk
    )
    if not screening.till_open_under(get_settings()):
        messages.info(request,
                      'That screening can no longer be sold at the till.')
        return redirect('bookings_staff:till_screenings')
    error = None
    if request.method == 'POST':
        ids = [int(i) for i in request.POST.getlist('seats') if i.isdecimal()]
        if ids:
            request.session[till_key_for(screening)] = ids
            return redirect('bookings_staff:till_seats', pk=screening.pk)
        error = 'Choose at least one seat.'
    return render(request, 'bookings/staff/till_seats.html', {
        'screening': screening,
        'seat_areas': seat_plan(screening),
        'ticked': set(request.session.get(till_key_for(screening), [])),
        'error': error,
    })
