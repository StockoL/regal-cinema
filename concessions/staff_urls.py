from django.urls import path

from . import staff_views

app_name = 'concessions_staff'

# Mounted under /staff/concessions/ (4.25).
urlpatterns = [
    path('screenings/<int:pk>/service/', staff_views.service_list_page,
         name='service_list'),
]
