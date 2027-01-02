from django.conf import settings
from django.core.validators import MaxValueValidator
from django.db import models

from bookings.pricing import apply_discount


class Product(models.Model):
    """Something sold at the bar that can be ordered with a booking
    (architecture 4.3). Prices include VAT, in pence."""

    class Category(models.TextChoices):
        DRINK = 'drink', 'Drink'
        SNACK = 'snack', 'Snack'

    name = models.CharField(max_length=100)
    price_pence = models.PositiveIntegerField()
    category = models.CharField(max_length=10, choices=Category.choices)
    # The rate is data, snapshotted on each order line.
    vat_rate_percent = models.PositiveSmallIntegerField(
        default=20, validators=[MaxValueValidator(100)]
    )
    # 18 for alcohol. ID is checked on delivery or collection.
    min_age = models.PositiveSmallIntegerField(null=True, blank=True)
    # Shown as written. Blank means nobody has supplied it yet, never
    # that the product has none.
    allergens = models.TextField(blank=True)
    # Off when it has sold out for today. Front of House switch it back.
    is_available = models.BooleanField(default=True)
    low_stock_threshold = models.PositiveIntegerField(null=True, blank=True)
    # Off once retired for good, which keeps its past orders intact.
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['category', 'name']
        permissions = [
            ('serve_orders',
             'Can work the service list and mark items sold out'),
        ]

    def __str__(self):
        return self.name

    @property
    def id_note(self):
        """Shown wherever an age-restricted item appears (4.3)."""
        if self.min_age:
            return f'{self.min_age}+, ID checked on delivery or collection'
        return ''


class OrderItem(models.Model):
    """A line of food or drink on a booking, paid in the same Checkout
    as the tickets (4.3). The price and VAT rate are copied from the
    product when it's ordered, so a later price change never alters it.
    Staff move it along the service list."""

    class Status(models.TextChoices):
        ORDERED = 'ordered', 'Ordered'
        PREPARING = 'preparing', 'Preparing'
        DELIVERED = 'delivered', 'Delivered'

    booking = models.ForeignKey(
        'bookings.Booking', on_delete=models.PROTECT,
        related_name='order_items',
    )
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name='order_items',
    )
    quantity = models.PositiveSmallIntegerField()
    unit_price_pence = models.PositiveIntegerField()
    vat_rate_percent = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(100)]
    )
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.ORDERED,
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1),
                name='order_item_has_a_quantity',
            ),
        ]
        # The order they were ordered in, which is the menu's, so a
        # list never jumps as items change (4.3).
        ordering = ['id']
        # Food the venue has started on, preparing or delivered, is
        # only cancelled with a note from someone holding this (4.3).
        permissions = [
            ('cancel_started_food',
             'Can cancel food already being prepared, with a note'),
        ]

    def __str__(self):
        return f'{self.quantity} × {self.product}'

    @property
    def is_refunded(self):
        """Whether this line was refunded on its own, which cancels it
        (4.32). A failed refund counts, since it's retried rather than
        made again. Reads prefetched refunds where a page has them."""
        return bool(self.refunds.all())

    @property
    def line_total_pence(self):
        return self.quantity * self.unit_price_pence

    @property
    def charged_pence(self):
        """What the line costs after the booking's food and drink
        discount, taken off each item and rounded half up (4.10). It
        reads the booking's snapshot, never the member's tier today."""
        return self.quantity * apply_discount(
            self.unit_price_pence, self.booking.food_drink_discount_percent)


class StockMovement(models.Model):
    """One change to a product's stock: a delivery, waste, or the
    difference a shelf count found (4.3). Stock is never stored: what's
    available is worked out from these, less the food ordered."""

    class Reason(models.TextChoices):
        RESTOCK = 'restock', 'Restock'
        WASTE = 'waste', 'Waste'
        COUNT = 'count', 'Count'

    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name='stock_movements',
    )
    # Positive for a delivery, negative for waste.
    quantity = models.IntegerField()
    reason = models.CharField(max_length=10, choices=Reason.choices)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='stock_movements',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.product} {self.quantity:+d}, {self.reason}'
