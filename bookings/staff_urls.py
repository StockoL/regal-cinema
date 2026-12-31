from django.urls import path

from . import staff_views, till_views

app_name = 'bookings_staff'

# Mounted under /staff/bookings/ (4.25).
urlpatterns = [
    path('cancellations/', staff_views.cancellation_list,
         name='cancellation_list'),
    path('cancellations/<int:pk>/approve/', staff_views.cancellation_approve,
         name='cancellation_approve'),
    path('cancellations/<int:pk>/decline/', staff_views.cancellation_decline,
         name='cancellation_decline'),
    path('cancellations/<int:pk>/refund/', staff_views.cancellation_refund,
         name='cancellation_refund'),
    path('check-in/', staff_views.check_in_search, name='check_in'),
    path('check-in/<str:reference>/', staff_views.check_in_booking,
         name='check_in_booking'),
    path('attention/', staff_views.attention, name='attention'),
    path('emails/<int:pk>/send-again/', staff_views.send_email_again,
         name='send_email_again'),
    path('refunds/<int:pk>/try-again/', staff_views.try_refund_again,
         name='try_refund_again'),
    path('check-with-stripe/<str:reference>/',
         staff_views.check_with_stripe, name='check_with_stripe'),
    path('screenings/<int:pk>/guests/', staff_views.guest_list,
         name='guest_list'),
    path('screenings/<int:pk>/guests/download/',
         staff_views.guest_list_download, name='guest_list_download'),
    path('screenings/', staff_views.screening_list, name='screening_list'),
    path('new/', till_views.till_screenings, name='till_screenings'),
    path('new/<int:pk>/seats/', till_views.till_seats, name='till_seats'),
    path('new/<int:pk>/tickets/', till_views.till_tickets,
         name='till_tickets'),
    path('new/booking/<str:reference>/', till_views.till_summary,
         name='till_summary'),
    path('new/booking/<str:reference>/pay/', till_views.till_pay,
         name='till_pay'),
    path('new/booking/<str:reference>/paid/', till_views.till_paid,
         name='till_paid'),
    path('new/booking/<str:reference>/cancel/', till_views.till_cancel,
         name='till_cancel'),
    path('new/booking/<str:reference>/customer/', till_views.till_customer,
         name='till_customer'),
    path('new/booking/<str:reference>/food/', till_views.till_food,
         name='till_food'),
]
