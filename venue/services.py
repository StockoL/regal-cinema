from django.db import transaction

from screenings.templatetags.screenings_extras import pounds
from staff.audit import log_action
from staff.models import AuditLogEntry

from .models import VenueSettings, get_settings


def quoted(text):
    """A text setting as the audit log shows it, on one line."""
    return f'"{" ".join(text.split())}"' if text.strip() else 'blank'


# Each setting the venue settings page changes, in the page's order,
# with its name and how a value reads in the audit log (4.23). Pausing
# online sales isn't here: it has its own page and permission.
SETTINGS = {
    'seat_hold_minutes': ('Seat hold length', '{} minutes'),
    'online_sales_close_minutes': ('Online sales close',
                                   '{} minutes before the start'),
    'trailer_minutes': ('Adverts and trailers', '{} minutes'),
    'turnaround_minutes': ('Cleaning between shows', '{} minutes'),
    'max_tickets_per_booking': ('Most tickets in one booking', '{}'),
    'cancellation_cutoff_hours': ('Cancellation cutoff',
                                  '{} hours before the start'),
    'cancellation_fee_pence': ('Cancellation fee', pounds),
    'withdrawal_days': ('Withdrawal period', '{} days'),
    'gift_voucher_min_pounds': ('Smallest gift voucher', '£{}'),
    'gift_voucher_max_pounds': ('Largest gift voucher', '£{}'),
    'food_order_cutoff_minutes': ('Food and drink orders close',
                                  '{} minutes before the start'),
    'bar_collection_minutes_before': ('Bar collection ready',
                                      '{} minutes before the start'),
    'table_service_default': ('Seat delivery by default',
                              lambda on: 'on' if on else 'off'),
    'phone': ('Box office phone', quoted),
    'address': ('Address', quoted),
    'opening_hours': ('Opening hours', quoted),
}


def reads_as(field, value):
    shown = SETTINGS[field][1]
    return shown(value) if callable(shown) else shown.format(value)


def change_venue_settings(changes, actor, reason):
    """Save the settings page's changes, a new value for each field
    name, with one audit entry giving each old and new value and the
    reason (4.9, 4.23). The row is locked, so two people saving at once
    are logged one after the other. A value that breaks a rule raises
    ValidationError and saves nothing. Returns the fields changed."""
    unknown = set(changes) - set(SETTINGS)
    if unknown:
        raise ValueError(f"Not changed here: {', '.join(sorted(unknown))}")
    if not reason.strip():
        raise ValueError('A change to the venue settings needs a reason.')
    get_settings()
    with transaction.atomic():
        venue = VenueSettings.objects.select_for_update().get(pk=1)
        changed = [field for field in SETTINGS if field in changes
                   and changes[field] != getattr(venue, field)]
        if not changed:
            return []
        lines = [f'{SETTINGS[field][0]}: '
                 f'{reads_as(field, getattr(venue, field))} to '
                 f'{reads_as(field, changes[field])}' for field in changed]
        for field in changed:
            setattr(venue, field, changes[field])
        venue.full_clean()
        venue.save(update_fields=changed)
        log_action(actor, AuditLogEntry.Action.SETTING_CHANGED,
                   f"{'; '.join(lines)}. Reason: {reason.strip()}")
    return changed


def set_online_sales_paused(paused, actor, reason):
    """Pause or resume online sales, logged with who and why (4.23).
    The row is locked, so a double click or two people at once change
    it once. Returns whether anything changed."""
    get_settings()
    with transaction.atomic():
        venue = VenueSettings.objects.select_for_update().get(pk=1)
        if venue.online_sales_paused == paused:
            return False
        venue.online_sales_paused = paused
        venue.save(update_fields=['online_sales_paused'])
        done = 'Paused' if paused else 'Resumed'
        log_action(actor, AuditLogEntry.Action.SETTING_CHANGED,
                   f'{done} online sales: {reason.strip()}')
    return True
