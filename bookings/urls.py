from django.urls import path

from . import views, webhooks

app_name = 'bookings'

urlpatterns = [
    path('screenings/<int:pk>/', views.screening_seats,
         name='screening_seats'),
    path('screenings/<int:pk>/tickets/', views.screening_tickets,
         name='screening_tickets'),
    path('booking/<str:reference>/', views.booking_checkout,
         name='booking_checkout'),
    path('booking/<str:reference>/food/', views.booking_food,
         name='booking_food'),
    path('booking/<str:reference>/voucher/', views.booking_voucher,
         name='booking_voucher'),
    path('booking/<str:reference>/promo/', views.booking_promo,
         name='booking_promo'),
    path('booking/<str:reference>/cancel/', views.booking_cancel,
         name='booking_cancel'),
    path('booking/<str:reference>/pay/', views.booking_pay,
         name='booking_pay'),
    path('booking/<str:reference>/confirming/', views.booking_confirming,
         name='booking_confirming'),
    path('account/bookings/', views.booking_list, name='booking_list'),
    path('account/bookings/<str:reference>/cancel/',
         views.cancellation_request, name='cancellation_request'),
    path('account/bookings/<str:reference>/screening-cancelled/',
         views.screening_cancelled_choice,
         name='screening_cancelled_choice'),
    path('payments/webhook/', webhooks.stripe_webhook,
         name='stripe_webhook'),
]
