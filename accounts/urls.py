from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from regal.ratelimit import rate_limit

from . import views
from .forms import LoginForm, NewPasswordForm

app_name = 'accounts'

urlpatterns = [
    path('register/', views.register, name='register'),
    path('verify/send-again/', views.resend_verification,
         name='resend_verification'),
    path('verify/<str:token>/', views.verify_email, name='verify_email'),
    # Rate limited, sharing one count with the staff login (4.29).
    path('login/', rate_limit('login', limit=10, window=15 * 60)(
        auth_views.LoginView.as_view(
            template_name='accounts/login.html',
            authentication_form=LoginForm,
            redirect_authenticated_user=True,
        )
    ), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('my-data/', views.my_data, name='my_data'),
    path('delete/', views.delete_account, name='delete_account'),
    # Password reset, on Django's signed tokens (4.16).
    path('password-reset/', rate_limit('password-reset', limit=5,
                                       window=60 * 60)(
        auth_views.PasswordResetView.as_view(
            template_name='accounts/password_reset_form.html',
            email_template_name='accounts/password_reset_email.txt',
            subject_template_name='accounts/password_reset_subject.txt',
            success_url=reverse_lazy('accounts:password_reset_done'),
        )
    ), name='password_reset'),
    path('password-reset/sent/', auth_views.PasswordResetDoneView.as_view(
        template_name='accounts/password_reset_done.html',
    ), name='password_reset_done'),
    path(
        'password-reset/<uidb64>/<token>/',
        auth_views.PasswordResetConfirmView.as_view(
            template_name='accounts/password_reset_confirm.html',
            form_class=NewPasswordForm,
            success_url=reverse_lazy('accounts:password_reset_complete'),
        ),
        name='password_reset_confirm',
    ),
    path('password-reset/done/', auth_views.PasswordResetCompleteView.as_view(
        template_name='accounts/password_reset_complete.html',
    ), name='password_reset_complete'),
]
