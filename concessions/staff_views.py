from django.shortcuts import get_object_or_404, render

from screenings.models import Screening
from staff.views import staff_permission_required

from .services import service_list


@staff_permission_required('concessions.serve_orders')
def service_list_page(request, pk):
    """What the bar works from at one screening: food to take to the
    seats in walking order, and food to hand over at the bar (journey
    3, "Service list"; 4.3)."""
    screening = get_object_or_404(
        Screening.objects.select_related('film', 'screen'), pk=pk
    )
    seats, bar = service_list(screening)
    return render(request, 'concessions/staff/service_list.html', {
        'screening': screening,
        'seat_deliveries': seats,
        'bar_collections': bar,
    })
