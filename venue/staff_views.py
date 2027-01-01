from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render

from membership.promos import in_words
from staff.views import staff_permission_required

from .forms import VenueSettingsForm
from .models import get_settings
from .services import SETTINGS, change_venue_settings, set_online_sales_paused


@staff_permission_required('venue.pause_online_sales')
def online_sales(request):
    """Pause or resume online sales, saying why (4.23). The form says
    which it asks for, so a second click finds it done and changes
    nothing."""
    error = None
    if request.method == 'POST':
        paused = request.POST.get('paused') == '1'
        reason = request.POST.get('reason', '').strip()
        if not reason:
            error = 'Say why, so the log explains it later.'
        else:
            state = 'paused' if paused else 'on'
            if set_online_sales_paused(paused, request.user, reason):
                messages.success(request, f'Online sales are now {state}.')
            else:
                messages.info(request, f'Online sales were already {state}.')
            return redirect('venue_staff:online_sales')
    return render(request, 'venue/staff/online_sales.html', {
        'venue': get_settings(), 'error': error,
    })


@staff_permission_required('venue.manage_venue_settings')
def venue_settings(request):
    """The venue settings, changed with a reason and logged with each
    old and new value (4.23; wireframe 17)."""
    venue = get_settings()
    form = VenueSettingsForm(request.POST or None, instance=venue)
    if request.method == 'POST' and form.is_valid():
        try:
            changed = change_venue_settings(form.changes(), request.user,
                                            form.cleaned_data['reason'])
        except ValidationError as refused:
            # Someone else saved first and the two together break a rule.
            form.add_error(None, refused.messages)
        else:
            if changed:
                names = [SETTINGS[field][0] for field in changed]
                names = [name[0].lower() + name[1:] for name in names]
                messages.success(request, f'Saved: {in_words(names)}.')
            else:
                messages.info(request, 'Nothing was changed.')
            return redirect('venue_staff:settings')
    return render(request, 'venue/staff/settings.html', {
        'form': form, 'venue': venue,
    })
