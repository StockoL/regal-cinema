from datetime import timedelta

from django.shortcuts import render
from django.utils import timezone

from screenings.models import Screening
from staff.views import staff_permission_required
from venue.models import get_settings

from .services import seats_left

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
