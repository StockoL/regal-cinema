from django.urls import path

from . import staff_views

app_name = 'membership_staff'

# Mounted under /staff/membership/ (4.25).
urlpatterns = [
    path('promo-codes/', staff_views.promo_codes, name='promo_codes'),
    path('promo-codes/add/', staff_views.promo_code_add,
         name='promo_code_add'),
    path('promo-codes/<int:pk>/', staff_views.promo_code_change,
         name='promo_code_change'),
]
