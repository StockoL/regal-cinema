from django.urls import path

from . import staff_views

app_name = 'screenings_staff'

# Mounted under /staff/screenings/ (4.25).
urlpatterns = [
    path('films/', staff_views.films, name='films'),
    path('films/tmdb/<int:tmdb_id>/', staff_views.film_review,
         name='film_review'),
    path('films/<int:pk>/refresh/', staff_views.film_refresh,
         name='film_refresh'),
]
