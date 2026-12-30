from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.timezone import localtime

from bookings.models import Booking
from staff.views import staff_permission_required

from .forms import PromoCodeForm
from .models import PromoCode
from .promos import in_words
from .services import save_promo


def limits(promo):
    """What a code is limited to, in words, for the staff list."""
    found = []
    if promo.film:
        found.append(promo.film.title)
    if promo.screening:
        when = date_format(localtime(promo.screening.date_time),
                           'D j M, H:i')
        found.append(f'{promo.screening.film.title}, {when}')
    types = [kind.name for kind in promo.ticket_types.all()]
    if types:
        found.append(f'{in_words(types)} tickets')
    if promo.weekdays:
        found.append(in_words([PromoCode.Weekday(day).label
                               for day in sorted(promo.weekdays)]))
    if promo.members_only:
        found.append('Members only')
    if promo.max_uses_per_user:
        found.append(f'{promo.max_uses_per_user} per customer')
    return found


def status(promo, now):
    """Whether a code works now, in a word or two. A code switched on
    but outside its dates doesn't, so it isn't called on."""
    if not promo.is_active:
        return 'Switched off'
    if promo.valid_until and promo.valid_until <= now:
        return 'Ended'
    if promo.valid_from and promo.valid_from > now:
        return f"Starts {date_format(localtime(promo.valid_from), 'j M Y')}"
    return 'On'


@staff_permission_required('membership.view_promocode')
def promo_codes(request):
    """Every promo code, newest first, with how often each has been
    used: paid bookings, and those waiting on a cancellation request
    (4.2)."""
    promos = list(
        PromoCode.objects.annotate(used=Count('bookings', filter=Q(
            bookings__status__in=[Booking.Status.PAID,
                                  Booking.Status.CANCELLATION_REQUESTED])))
        .select_related('film', 'screening__film')
        .prefetch_related('ticket_types').order_by('-created_at')
    )
    now = timezone.now()
    for promo in promos:
        promo.limits = limits(promo)
        promo.status = status(promo, now)
    return render(request, 'membership/staff/promo_codes.html',
                  {'promos': promos})


@staff_permission_required('membership.add_promocode')
def promo_code_add(request):
    """Add a promo code, saying why, through save_promo so the audit
    log has it (4.2, 4.9)."""
    form = PromoCodeForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        promo = save_promo(form.save(commit=False), request.user,
                           form.cleaned_data['reason'],
                           ticket_types=form.cleaned_data['ticket_types'])
        messages.success(request, f'{promo.code} added.')
        return redirect('membership_staff:promo_codes')
    return render(request, 'membership/staff/promo_code_form.html',
                  {'form': form, 'heading': 'Add a promo code',
                   'button': 'Add the code'})


@staff_permission_required('membership.change_promocode')
def promo_code_change(request, pk):
    """Change a promo code or switch it off, saying why. Bookings that
    used it keep the discount stored when they were paid for (4.2)."""
    promo = get_object_or_404(PromoCode, pk=pk)
    form = PromoCodeForm(request.POST or None, instance=promo)
    if request.method == 'POST' and form.is_valid():
        promo = save_promo(form.save(commit=False), request.user,
                           form.cleaned_data['reason'],
                           ticket_types=form.cleaned_data['ticket_types'])
        messages.success(request, f'{promo.code} changed.')
        return redirect('membership_staff:promo_codes')
    return render(request, 'membership/staff/promo_code_form.html',
                  {'form': form, 'heading': f'Change {promo.code}',
                   'button': 'Save the changes'})
