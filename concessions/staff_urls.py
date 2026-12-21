from django.urls import path

from . import staff_views

app_name = 'concessions_staff'

# Mounted under /staff/concessions/ (4.25).
urlpatterns = [
    path('screenings/<int:pk>/service/', staff_views.service_list_page,
         name='service_list'),
    path('screenings/<int:pk>/service/lists/', staff_views.service_lists,
         name='service_lists'),
    path('screenings/<int:pk>/service/items/<int:item_pk>/',
         staff_views.set_item_status, name='set_item_status'),
    path('products/', staff_views.products, name='products'),
    path('products/<int:pk>/sold-out/', staff_views.set_product_sold_out,
         name='set_sold_out'),
]
