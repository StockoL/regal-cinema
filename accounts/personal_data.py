"""Everything the site holds about one customer, for them to download
(architecture 4.30). Only their own records, and no staff member is
named: a reply to a cancellation is theirs to see, who wrote it isn't."""

from django.db.models import Prefetch

from bookings.models import OutboundEmail, SeatBooking

from .models import Profile


def when(moment):
    return moment.isoformat() if moment else None


def personal_data(account):
    bookings = (
        account.bookings.select_related('screening__film', 'screening__screen',
                                        'membership_tier_at_booking',
                                        'voucher_used', 'promo_code')
        .prefetch_related(
            Prefetch('seats', queryset=SeatBooking.objects.select_related(
                'seat', 'ticket_type',
            )),
            'cancellations', 'refunds',
        )
        .order_by('created_at')
    )
    profile = Profile.objects.select_related('membership_tier').get(
        user=account)
    purchases = (
        account.membership_purchases.select_related('tier')
        .prefetch_related('refunds').order_by('pk')
    )
    emails = OutboundEmail.objects.filter(
        recipient__iexact=account.email,
    ).order_by('created_at')
    return {
        'account': {
            'email': account.email,
            'joined': when(account.date_joined),
            'last_logged_in': when(account.last_login),
            'email_confirmed': when(account.email_verified_at),
        },
        'membership': {
            'tier': (profile.membership_tier.name
                     if profile.membership_tier else None),
            'runs_until': when(profile.membership_expires_at),
        },
        'membership_purchases': [
            {'tier': purchase.tier.name,
             'amount_paid_pence': purchase.amount_paid_pence,
             'status': purchase.status,
             'bought': when(purchase.purchased_at),
             'runs_until': when(purchase.expires_at),
             'refunds': refunds_data(purchase.refunds.all())}
            for purchase in purchases
        ],
        'bookings': [booking_data(booking) for booking in bookings],
        'emails': [
            {'subject': email.subject, 'written': when(email.created_at),
             'sent': when(email.sent_at), 'status': email.status}
            for email in emails
        ],
    }


def booking_data(booking):
    return {
        'reference': booking.reference,
        'film': booking.screening.film.title,
        'screening': when(booking.screening.date_time),
        'screen': booking.screening.screen.name,
        'status': booking.status,
        'booked': when(booking.created_at),
        'paid': when(booking.paid_at),
        'amount_charged_pence': booking.amount_charged_pence,
        'infants': booking.infant_count,
        'membership_tier': (booking.membership_tier_at_booking.name
                            if booking.membership_tier_at_booking else None),
        'ticket_discount_percent': booking.ticket_discount_percent,
        'food_drink_discount_percent': booking.food_drink_discount_percent,
        'free_ticket_used': booking.free_ticket_used,
        'voucher_code': (booking.voucher_used.code
                         if booking.voucher_used else None),
        'voucher_applied_pence': booking.voucher_applied_pence,
        'promo_code': (booking.promo_code.code
                       if booking.promo_code else None),
        'promo_discount_pence': booking.promo_discount_pence,
        'seats': [
            {'seat': sold.seat.label, 'ticket_type': sold.ticket_type.name,
             'price_pence': sold.price_pence,
             'released': when(sold.released_at)}
            for sold in booking.seats.all()
        ],
        'cancellation_requests': [
            {'asked': when(cancellation.requested_at),
             'reason': cancellation.reason, 'status': cancellation.status,
             'reply': cancellation.decision_note,
             'decided': when(cancellation.decided_at)}
            for cancellation in booking.cancellations.all()
        ],
        'refunds': refunds_data(booking.refunds.all()),
    }


def refunds_data(refunds):
    return [
        {'amount_pence': refund.amount_pence, 'status': refund.status,
         'made': when(refund.created_at)}
        for refund in refunds
    ]
