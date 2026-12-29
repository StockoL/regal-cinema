from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from payments.base import PaymentUnavailable

from .models import MembershipTier
from .services import MembershipRefused, start_membership_checkout


def tiers(request):
    """The Friends tiers on sale, each with its fee and what it gives,
    and the visitor's own membership while it lasts (4.4, 4.18)."""
    current = None
    expires_at = None
    if request.user.is_authenticated:
        profile = request.user.profile
        current = profile.current_tier()
        expires_at = profile.membership_expires_at if current else None
    return render(request, 'membership/tiers.html', {
        'tiers': MembershipTier.objects.filter(is_active=True),
        'current_tier': current,
        'expires_at': expires_at,
        # Coming back from Stripe says nothing about payment: only the
        # webhook does (4.13).
        'payment': request.GET.get('payment'),
    })


@require_POST
def join(request, pk):
    """The customer chose a tier. Buying needs an account (4.16), so a
    visitor logs in first and comes back to the page. Then they're sent
    to Stripe's page."""
    page = reverse('membership:tiers')
    if not request.user.is_authenticated:
        return redirect_to_login(page)
    tier = get_object_or_404(MembershipTier, pk=pk)
    try:
        session = start_membership_checkout(
            request.user, tier,
            success_url=request.build_absolute_uri(
                f'{page}?payment=checking'),
            cancel_url=request.build_absolute_uri(
                f'{page}?payment=not-completed'),
        )
    except MembershipRefused as refused:
        messages.error(request, str(refused))
        return redirect(page)
    except PaymentUnavailable:
        messages.error(request, "We couldn't reach the payment provider. "
                                'Nothing has been charged, so please try '
                                'again.')
        return redirect(page)
    # 303, so the browser fetches Stripe's page rather than posting again.
    response = redirect(session.url)
    response.status_code = 303
    return response
