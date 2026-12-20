from django.core.validators import MaxValueValidator
from django.db import models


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

    def __str__(self):
        return self.name
