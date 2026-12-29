from django.urls import path

from . import views

app_name = 'membership'

urlpatterns = [
    path('', views.tiers, name='tiers'),
    path('<int:pk>/join/', views.join, name='join'),
]
