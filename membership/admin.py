from django.contrib import admin

from .models import MembershipPurchase, MembershipTier


@admin.register(MembershipTier)
class MembershipTierAdmin(admin.ModelAdmin):
    """A Manager sets up the Friends tiers here (4.4). A tier that's
    been bought can't be deleted, so it's taken off sale instead."""

    list_display = ('name', 'annual_fee_pence', 'priority_booking_hours',
                    'ticket_discount_percent', 'food_drink_discount_percent',
                    'free_tickets_per_year', 'is_active')
    list_filter = ('is_active',)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MembershipPurchase)
class MembershipPurchaseAdmin(admin.ModelAdmin):
    """What's been bought, to read only. A purchase changes only when
    Stripe confirms payment or staff refund it (4.4, 4.13)."""

    list_display = ('tier', 'user', 'status', 'amount_paid_pence',
                    'purchased_at', 'expires_at')
    list_filter = ('status', 'tier')
    list_select_related = ('tier', 'user')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
