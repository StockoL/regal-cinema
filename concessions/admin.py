from django.contrib import admin

from .models import Product


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    """A Manager adds, edits and retires products here (4.3). Whether
    an item is sold out today is switched on the staff page, so it's
    read only here."""

    list_display = ('name', 'category', 'price_pence', 'min_age',
                    'is_available', 'is_active')
    list_filter = ('category', 'is_active')
    readonly_fields = ('is_available',)
