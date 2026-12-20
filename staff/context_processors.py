from django.utils.functional import SimpleLazyObject

from bookings.attention import attention_count


def staff_area(request):
    """How many things need attention, for the staff menu (4.32).
    Counted only when a template shows it, so customer pages and staff
    without the permission never ask."""
    return {'attention_count': SimpleLazyObject(attention_count)}
