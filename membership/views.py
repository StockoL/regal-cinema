from django.shortcuts import render

from .models import MembershipTier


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
    })
