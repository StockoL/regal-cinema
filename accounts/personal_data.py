"""Everything the site holds about one customer, for them to download
(architecture 4.30). Only their own records, and no staff member is
named: a reply to a cancellation is theirs to see, who wrote it isn't."""

from django.db.models import Prefetch

from bookings.models import OutboundEmail, SeatBooking


def when(moment):
    return moment.isoformat() if moment else None


def personal_data(account):
    bookings = (
        account.bookings.select_related('screening__film', 'screening__screen')
        .prefetch_related(
            Prefetch('seats', queryset=SeatBooking.objects.select_related(
                'seat', 'ticket_type',
            )),
            'cancellations', 'refunds',
        )
        .order_by('created_at')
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
        'refunds': [
            {'amount_pence': refund.amount_pence, 'status': refund.status,
             'made': when(refund.created_at)}
            for refund in booking.refunds.all()
        ],
    }
