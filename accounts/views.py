from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST, require_safe
from django.shortcuts import redirect, render

from regal.ratelimit import rate_limit

from .forms import RegisterForm
from .personal_data import personal_data
from .services import delete_account as remove_account
from .services import is_customer_account
from .verification import send_verification_email, verify


@rate_limit('register', limit=5, window=60 * 60)
def register(request):
    """Create an account and log straight in. Verification never blocks
    a booking (4.16)."""
    if request.user.is_authenticated:
        return redirect('screenings:screening_list')
    form = RegisterForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        login(
            request, user,
            backend='django.contrib.auth.backends.ModelBackend',
        )
        send_verification_email(request, user)
        # Back to the booking for someone who registered to pay.
        next_url = request.GET.get('next', '')
        if url_has_allowed_host_and_scheme(
            next_url, allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return redirect(next_url)
        return redirect('screenings:screening_list')
    return render(request, 'accounts/register.html', {'form': form})


def verify_email(request, token):
    """The link in the verification email. It works whether or not the
    customer is logged in, since it may be opened on another device."""
    user = verify(token)
    return render(request, 'accounts/verify_email_result.html', {
        'verified': user is not None,
    })


@require_POST
@login_required
def resend_verification(request):
    """Send the verification link again, from the reminder banner."""
    send_verification_email(request, request.user)
    messages.success(
        request, f"We've sent a new link to {request.user.email}."
    )
    next_page = request.POST.get('next', '')
    if not url_has_allowed_host_and_scheme(
            next_page, allowed_hosts={request.get_host()}):
        next_page = 'screenings:screening_list'
    return redirect(next_page)


@require_safe
@login_required
def my_data(request):
    """Everything the site holds about the customer, as a JSON file to
    save (4.30)."""
    response = JsonResponse(personal_data(request.user),
                            json_dumps_params={'indent': 2})
    response['Content-Disposition'] = (
        'attachment; filename="regal-cinema-my-data.json"'
    )
    return response


@login_required
def delete_account(request):
    """A customer deletes their own account after typing their password
    again (4.30). They're signed out first, then the account goes."""
    account = request.user
    if not is_customer_account(account):
        raise PermissionDenied
    error = None
    if request.method == 'POST':
        if not account.check_password(request.POST.get('password', '')):
            error = 'That password is wrong.'
        else:
            logout(request)
            remove_account(account)
            messages.success(request, 'Your account is deleted. Your '
                                      'bookings stay with the venue, with '
                                      'nothing to say they were yours.')
            return redirect('screenings:screening_list')
    return render(request, 'accounts/delete_account.html', {'error': error})
