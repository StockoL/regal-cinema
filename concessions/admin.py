from django.contrib import admin

from .models import Product, StockMovement


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    """A Manager adds, edits and retires products here (4.3). Whether
    an item is sold out today is switched on the staff page, so it's
    read only here."""

    list_display = ('name', 'category', 'price_pence', 'min_age',
                    'is_available', 'is_active')
    list_filter = ('category', 'is_active')
    readonly_fields = ('is_available',)


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    """The stock ledger, to read only. Every movement is recorded on
    the Food and drink page, which writes the audit entry (4.3, 4.9),
    and a movement is never edited or deleted: a mistake is put right
    by another one."""

    list_display = ('created_at', 'product', 'quantity', 'reason',
                    'created_by')
    list_filter = ('reason', 'product')
    list_select_related = ('product', 'created_by')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
