from django.shortcuts import render

from staff.views import staff_permission_required

from .models import Film


@staff_permission_required('screenings.manage_films')
def films(request):
    """The local catalogue, where staff add and change films (4.15,
    journey 13)."""
    return render(request, 'screenings/staff/films.html', {
        'films': Film.objects.order_by('title'),
    })
