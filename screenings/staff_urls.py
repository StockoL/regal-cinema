from django.urls import path

from . import staff_views

app_name = 'screenings_staff'

# Mounted under /staff/screenings/ (4.25).
urlpatterns = [
    path('films/', staff_views.films, name='films'),
]
