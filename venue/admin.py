from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import VenueSettings
from .services import SETTINGS


@admin.register(VenueSettings)
class VenueSettingsAdmin(admin.ModelAdmin):
    """The one row of venue settings, shown but never changed here
    (4.23). Changes go through the venue settings page, which asks why
    and logs each old and new value, and pausing online sales through
    its own page, so no change can skip the log."""

    fields = ['settings_page', *SETTINGS, 'online_sales']
    readonly_fields = ['settings_page', 'online_sales']

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return (request.user.has_perm('venue.manage_venue_settings')
                or super().has_view_permission(request, obj))

    @admin.display(description='Changing them')
    def settings_page(self, venue):
        return format_html(
            '<a href="{}">Change them on the venue settings page</a>, which '
            'asks why and logs each change.',
            reverse('venue_staff:settings'),
        )

    @admin.display(description='Online sales')
    def online_sales(self, venue):
        return format_html(
            '{}. <a href="{}">Pause or resume them on their own page</a>, '
            'which asks why and logs it.',
            'Paused' if venue.online_sales_paused else 'On',
            reverse('venue_staff:online_sales'),
        )
