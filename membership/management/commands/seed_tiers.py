from django.core.management.base import BaseCommand
from django.db import transaction

from membership.models import MembershipTier

# The two demo tiers (4.18), cheapest first. The fees and benefits are
# my own figures for a fictional venue.
TIERS = [
    {'name': 'Friend', 'annual_fee_pence': 3000,
     'priority_booking_hours': 48},
    {'name': 'Premium Friend', 'annual_fee_pence': 6000,
     'priority_booking_hours': 72, 'ticket_discount_percent': 10,
     'food_drink_discount_percent': 10, 'free_tickets_per_year': 2},
]


class Command(BaseCommand):
    help = (
        'Load the two demo membership tiers, Friend and Premium Friend. '
        'Demo data for a fictional venue, so it is run by hand and never '
        'by a migration. A tier that already exists is left as it is.'
    )

    @transaction.atomic
    def handle(self, *args, **options):
        for fields in TIERS:
            tier, made = MembershipTier.objects.get_or_create(
                name=fields['name'], defaults=fields)
            if made:
                self.stdout.write(f'Added {tier}.')
            else:
                self.stdout.write(f'{tier} is already there. Nothing '
                                  f'changed.')
