import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.utils import timezone

from bookings.models import REFERENCE_CHARACTERS

# Every voucher, bought or issued for a cancelled booking (4.4).
VOUCHER_LIFETIME = timedelta(days=365)
# A year of membership (4.18).
MEMBERSHIP_LENGTH = timedelta(days=365)


def new_voucher_code():
    """Twelve characters in three groups. The code alone spends the
    balance, like a gift card, so it has to be unguessable (4.26), and
    it uses the booking references' alphabet, which is easy to read
    out over the phone."""
    groups = [''.join(secrets.choice(REFERENCE_CHARACTERS) for _ in range(4))
              for _ in range(3)]
    return '-'.join(groups)


class MembershipTier(models.Model):
    """One level of the paid Friends scheme, with its annual fee and
    what it gives: how far ahead of the public a member can book, and
    any discounts and free tickets (4.4, 4.18)."""

    name = models.CharField(max_length=60, unique=True)
    annual_fee_pence = models.PositiveIntegerField()
    priority_booking_hours = models.PositiveSmallIntegerField(default=0)
    ticket_discount_percent = models.PositiveSmallIntegerField(default=0)
    # Blank for a tier without it: a higher tier's perk.
    food_drink_discount_percent = models.PositiveSmallIntegerField(
        null=True, blank=True,
    )
    free_tickets_per_year = models.PositiveSmallIntegerField(default=0)
    description = models.TextField(blank=True)
    # A tier that's been bought can't be deleted (4.21), so it's taken
    # off sale instead, and its members keep it until it ends.
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['annual_fee_pence', 'name']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ticket_discount_percent__lte=100),
                name='tier_ticket_discount_at_most_100',
            ),
            models.CheckConstraint(
                condition=models.Q(food_drink_discount_percent__lte=100),
                name='tier_food_discount_at_most_100',
            ),
        ]

    def __str__(self):
        return self.name


class MembershipPurchase(models.Model):
    """One membership bought: what was paid, through which Checkout
    Session, and the year it covers. The profile says what's current,
    and these say how it got there, including any refund (4.4)."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        PAID = 'paid', 'Paid'
        REFUNDED = 'refunded', 'Refunded'

    # SET_NULL, so deleting an account under UK GDPR keeps the sale
    # without naming whose it was (4.21).
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        related_name='membership_purchases', null=True, blank=True,
    )
    tier = models.ForeignKey(MembershipTier, on_delete=models.PROTECT,
                             related_name='purchases')
    amount_paid_pence = models.PositiveIntegerField()
    stripe_checkout_session_id = models.CharField(
        max_length=255, null=True, blank=True, unique=True,
    )
    stripe_payment_intent_id = models.CharField(max_length=255, null=True,
                                                blank=True)
    status = models.CharField(max_length=10, choices=Status.choices,
                              default=Status.PENDING)
    # Both set when Stripe confirms payment.
    purchased_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    # When it was started, so one never paid for can be cleared (4.30).
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(status='pending')
                           | models.Q(purchased_at__isnull=False,
                                      expires_at__isnull=False)),
                name='membership_paid_has_its_dates',
            ),
        ]
        # Refunding one in full is a sensitive staff action (4.9, 4.22).
        permissions = [
            ('refund_membership', 'Can refund a membership to the card'),
        ]

    def __str__(self):
        who = self.user or 'a deleted account'
        return f'{self.tier} for {who}, {self.get_status_display().lower()}'


class Voucher(models.Model):
    """A balance whoever holds the code can spend, drawn down across
    bookings until it reaches zero (4.4, 4.10)."""

    class Source(models.TextChoices):
        PURCHASED = 'purchased', 'Purchased'
        SCREENING_CANCELLED = 'screening_cancelled', 'Screening cancelled'
        BOOKING_CANCELLED = 'booking_cancelled', 'Booking cancelled'

    code = models.CharField(max_length=14, unique=True, editable=False)
    initial_value_pence = models.PositiveIntegerField()
    remaining_value_pence = models.PositiveIntegerField()
    expires_at = models.DateTimeField()
    source = models.CharField(max_length=25, choices=Source.choices)
    # Who bought it, for the record only: it isn't tied to them for
    # spending (4.4).
    purchased_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        related_name='vouchers_bought', null=True, blank=True,
    )
    stripe_checkout_session_id = models.CharField(
        max_length=255, unique=True, null=True, blank=True
    )
    stripe_payment_intent_id = models.CharField(max_length=255, null=True,
                                                blank=True)
    # The booking a voucher was issued in place of.
    source_booking = models.ForeignKey(
        'bookings.Booking', on_delete=models.SET_NULL,
        related_name='vouchers_issued', null=True, blank=True,
    )
    # A bought voucher starts inactive until Stripe confirms (4.26).
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    remaining_value_pence__lte=models.F('initial_value_pence')
                ),
                name='voucher_balance_within_its_value',
            ),
        ]

    def __str__(self):
        return self.code

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = new_voucher_code()
        if self.expires_at is None:
            self.expires_at = timezone.now() + VOUCHER_LIFETIME
        super().save(*args, **kwargs)

    @property
    def is_usable(self):
        return (self.is_active and self.remaining_value_pence > 0
                and self.expires_at > timezone.now())


class PromoCode(models.Model):
    """A code that takes money off each ticket, never food and drink,
    with the rules for when it applies (4.2, 4.10). How often it has
    been used is worked out from bookings, never stored."""

    class Kind(models.TextChoices):
        PERCENT = 'percent', 'Percentage off each ticket'
        FIXED = 'fixed', 'Amount off each ticket'

    class Weekday(models.IntegerChoices):
        MONDAY = 0, 'Monday'
        TUESDAY = 1, 'Tuesday'
        WEDNESDAY = 2, 'Wednesday'
        THURSDAY = 3, 'Thursday'
        FRIDAY = 4, 'Friday'
        SATURDAY = 5, 'Saturday'
        SUNDAY = 6, 'Sunday'

    code = models.CharField(max_length=30, unique=True)
    kind = models.CharField(max_length=10, choices=Kind.choices,
                            default=Kind.PERCENT)
    # A percentage, or pence off each ticket.
    amount = models.PositiveIntegerField()
    valid_from = models.DateTimeField(null=True, blank=True)
    valid_until = models.DateTimeField(null=True, blank=True)
    max_uses = models.PositiveIntegerField(null=True, blank=True)
    max_uses_per_user = models.PositiveIntegerField(null=True, blank=True)
    film = models.ForeignKey('screenings.Film', on_delete=models.PROTECT,
                             related_name='promo_codes', null=True,
                             blank=True)
    screening = models.ForeignKey(
        'screenings.Screening', on_delete=models.PROTECT,
        related_name='promo_codes', null=True, blank=True,
    )
    # Empty means every ticket type, or every day.
    ticket_types = models.ManyToManyField('screenings.TicketType',
                                          related_name='promo_codes',
                                          blank=True)
    weekdays = ArrayField(
        models.PositiveSmallIntegerField(choices=Weekday.choices),
        default=list, blank=True,
    )
    members_only = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gte=1) & (
                    ~models.Q(kind='percent') | models.Q(amount__lte=100)
                ),
                name='promo_code_takes_something_off',
            ),
            models.CheckConstraint(
                condition=models.Q(valid_from__isnull=True)
                | models.Q(valid_until__isnull=True)
                | models.Q(valid_until__gt=models.F('valid_from')),
                name='promo_code_ends_after_it_starts',
            ),
        ]

    def __str__(self):
        return self.code

    def save(self, *args, **kwargs):
        self.code = ''.join(self.code.split()).upper()
        super().save(*args, **kwargs)
