from django.core.management.base import BaseCommand

from bookings.reconcile import (
    clear_expired_sessions,
    delete_old_emails,
    forget_old_customers,
    forget_old_members,
    recheck_stuck_payments,
    retry_emails,
    retry_fees,
    retry_refunds,
    tidy_up,
)
from bookings.screening_cancellation import refund_unchosen


class Command(BaseCommand):
    help = (
        'Ask Stripe about pending bookings whose webhook never came, '
        'send failed refunds and emails again, refund a cancelled '
        "screening's bookings after a week unchosen, fill in missing fees, "
        'then clear away old holds, abandoned bookings and anything kept '
        'as long as the privacy page says (architecture 4.30, 4.32). Safe '
        'to run twice.'
    )

    def handle(self, *args, **options):
        counts = recheck_stuck_payments()
        payments = 'payment' if counts['checked'] == 1 else 'payments'
        self.stdout.write(
            f"Checked {counts['checked']} stuck {payments}: "
            f"{counts['paid']} paid, {counts['unreachable']} unreachable."
        )
        refunds = retry_refunds()
        noun = 'refund' if refunds['retried'] == 1 else 'refunds'
        self.stdout.write(
            f"Retried {refunds['retried']} {noun}: "
            f"{refunds['succeeded']} succeeded."
        )
        unchosen = refund_unchosen()
        noun = 'booking' if unchosen == 1 else 'bookings'
        self.stdout.write(f'Refunded {unchosen} cancelled screening {noun} '
                          f'nobody chose for.')
        emails = retry_emails()
        noun = 'email' if emails['retried'] == 1 else 'emails'
        self.stdout.write(
            f"Retried {emails['retried']} {noun}: {emails['sent']} sent."
        )
        fees = retry_fees()
        noun = 'fee' if fees['retried'] == 1 else 'fees'
        self.stdout.write(
            f"Looked up {fees['retried']} missing {noun}: "
            f"{fees['filled']} filled in."
        )
        removed = tidy_up()
        holds = 'hold' if removed['holds'] == 1 else 'holds'
        bookings = 'booking' if removed['bookings'] == 1 else 'bookings'
        self.stdout.write(
            f"Removed {removed['holds']} expired {holds} and "
            f"{removed['bookings']} abandoned {bookings}."
        )
        noun = ('membership' if removed['memberships'] == 1
                else 'memberships')
        self.stdout.write(f"Removed {removed['memberships']} {noun} never "
                          f"paid for.")
        forgotten = forget_old_customers()
        noun = 'booking' if forgotten == 1 else 'bookings'
        self.stdout.write(f'Removed the customer from {forgotten} {noun} '
                          f'over six years old.')
        forgotten = forget_old_members()
        noun = 'membership' if forgotten == 1 else 'memberships'
        self.stdout.write(f'Removed the customer from {forgotten} {noun} '
                          f'over six years old.')
        deleted = delete_old_emails()
        noun = 'email' if deleted == 1 else 'emails'
        self.stdout.write(f'Deleted {deleted} {noun} over 90 days old.')
        cleared = clear_expired_sessions()
        noun = 'session' if cleared == 1 else 'sessions'
        self.stdout.write(f'Cleared {cleared} expired {noun}.')
