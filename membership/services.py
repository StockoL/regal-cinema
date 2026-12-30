"""Buying a membership (architecture 4.4, 4.18). Payment goes through
the payments module, and nothing is granted until Stripe confirms it."""

from datetime import timedelta

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from accounts.models import Profile
from bookings.emails import queue_email
from bookings.models import Booking, OutboundEmail, Refund
from bookings.services import CHECKOUT_SESSION_MINUTES, queue_refund
from payments import get_provider
from staff.audit import log_action
from staff.models import AuditLogEntry
from venue.models import get_settings

from .models import MEMBERSHIP_LENGTH, MembershipPurchase, MembershipTier


class MembershipRefused(Exception):
    """A tier this customer can't buy now, with the reason in words."""


def refusal(user, tier):
    """Why this customer can't buy this tier now, or None. A current
    member can only renew their own tier: changing tier waits until it
    ends, so there's no part-year to work out."""
    if not tier.is_active:
        return "That membership isn't on sale."
    profile = user.profile
    current = profile.current_tier()
    if current is not None and current != tier:
        until = timezone.localtime(profile.membership_expires_at)
        return (f"You're a {current} until {until.day} {until:%B %Y}. "
                f'You can change tier once it ends.')
    return None


def start_membership_checkout(user, tier, *, success_url, cancel_url):
    """Open Stripe's page for a year of this tier at its fee now, with a
    pending purchase holding what's being paid for. Trying again reuses
    the pending purchase and, while it's open, its session, so a double
    click can't take two payments. Raises MembershipRefused, or
    PaymentUnavailable with nothing saved."""
    reason = refusal(user, tier)
    if reason:
        raise MembershipRefused(reason)
    provider = get_provider()
    with transaction.atomic():
        # One start at a time for each customer.
        Profile.objects.select_for_update().get(user=user)
        purchase, _ = MembershipPurchase.objects.get_or_create(
            user=user, tier=tier, status=MembershipPurchase.Status.PENDING,
            defaults={'amount_paid_pence': tier.annual_fee_pence},
        )
        previous = purchase.stripe_checkout_session_id
        if previous and purchase.amount_paid_pence == tier.annual_fee_pence:
            session = provider.get_checkout_session(previous)
            if session.is_open:
                return session
        purchase.amount_paid_pence = tier.annual_fee_pence
        session = provider.create_checkout_session(
            reference=f'MEMBER-{purchase.pk}',
            amount_pence=purchase.amount_paid_pence,
            description=f'{tier} membership, one year',
            success_url=success_url, cancel_url=cancel_url,
            expires_at=timezone.now() + timedelta(
                minutes=CHECKOUT_SESSION_MINUTES),
            idempotency_key=(f'membership-{purchase.pk}-'
                             f'{purchase.amount_paid_pence}-'
                             f'{previous or "first"}'),
        )
        purchase.stripe_checkout_session_id = session.id
        purchase.save(update_fields=['amount_paid_pence',
                                     'stripe_checkout_session_id'])
    return session


def purchase_paid_by(session_id):
    """The membership purchase a Checkout Session paid for, if any."""
    return MembershipPurchase.objects.filter(
        stripe_checkout_session_id=session_id
    ).select_related('tier').first()


def confirm_membership(purchase, payment_intent_id, amount_pence):
    """Act on Stripe's word that a membership was paid (4.13): the
    purchase is marked paid and the profile gets its tier for a year,
    in one step. A renewal of a membership still running carries on
    from when it ends, so renewing early loses nothing. The purchase is
    locked first, so a payment reported twice adds one year.

    A second payment is refunded and changes nothing (4.32, "Paying
    twice"): one for a purchase already settled, or one for a different
    tier from a customer who became a member in another tab meanwhile.
    A payment for an account deleted meanwhile is refunded too.
    """
    with transaction.atomic():
        purchase = MembershipPurchase.objects.select_for_update().get(
            pk=purchase.pk)
        if purchase.status != MembershipPurchase.Status.PENDING:
            if payment_intent_id != purchase.stripe_payment_intent_id:
                queue_refund(None, payment_intent_id, amount_pence,
                             Refund.DUPLICATE_PAYMENT,
                             membership_purchase=purchase)
            return purchase
        if purchase.user_id is None:
            return _refund_purchase(purchase, payment_intent_id,
                                    amount_pence,
                                    'Paid after the account was deleted')
        profile = Profile.objects.select_for_update().get(
            user_id=purchase.user_id)
        now = timezone.now()
        current = profile.current_tier(now)
        if current is not None and current != purchase.tier:
            _refund_purchase(purchase, payment_intent_id, amount_pence,
                             Refund.DUPLICATE_PAYMENT)
            queue_email(
                OutboundEmail.Kind.REFUND_ISSUED, profile.user.email,
                'membership_second_tier_refund',
                {'purchase': purchase, 'profile': profile},
            )
            return purchase
        start = now
        if current == purchase.tier:
            start = profile.membership_expires_at
        purchase.status = MembershipPurchase.Status.PAID
        purchase.stripe_payment_intent_id = payment_intent_id
        purchase.amount_paid_pence = amount_pence
        purchase.purchased_at = now
        purchase.expires_at = start + MEMBERSHIP_LENGTH
        purchase.save(update_fields=[
            'status', 'stripe_payment_intent_id', 'amount_paid_pence',
            'purchased_at', 'expires_at',
        ])
        profile.membership_tier = purchase.tier
        profile.membership_expires_at = purchase.expires_at
        profile.save(update_fields=['membership_tier',
                                    'membership_expires_at'])
        queue_email(
            OutboundEmail.Kind.MEMBERSHIP_CONFIRMATION, profile.user.email,
            'membership_confirmation', {'purchase': purchase},
        )
    return purchase


def _refund_purchase(purchase, payment_intent_id, amount_pence, reason):
    """Settle a purchase that can't be granted as refunded. Its dates
    are both now, so it never counts as a year of membership."""
    now = timezone.now()
    purchase.status = MembershipPurchase.Status.REFUNDED
    purchase.stripe_payment_intent_id = payment_intent_id
    purchase.amount_paid_pence = amount_pence
    purchase.purchased_at = now
    purchase.expires_at = now
    purchase.save(update_fields=[
        'status', 'stripe_payment_intent_id', 'amount_paid_pence',
        'purchased_at', 'expires_at',
    ])
    queue_refund(None, payment_intent_id, amount_pence, reason,
                 membership_purchase=purchase)
    return purchase


def can_book(user, screening, now=None):
    """Whether this customer can book this screening now (4.18). The
    public can from public_onsale_at, and a current member that many of
    their tier's priority hours sooner, to the second. A screening with
    no on-sale time is for members only, for good."""
    now = now or timezone.now()
    tier = user.profile.current_tier(now) if user.is_authenticated else None
    opens = screening.public_onsale_at
    if opens is None:
        return tier is not None
    if tier is not None:
        opens -= timedelta(hours=tier.priority_booking_hours)
    return now >= opens


def shortest_priority():
    """The fewest priority hours any tier on sale gives, or None."""
    return (MembershipTier.objects.filter(is_active=True,
                                          priority_booking_hours__gt=0)
            .order_by('priority_booking_hours')
            .values_list('priority_booking_hours', flat=True).first())


def priority_hours(user, now=None):
    """The priority hours to tell this customer about: their own tier's
    if they're a member with some, so a Premium Friend isn't given the
    later Friend time, otherwise the shortest of any tier on sale."""
    if user.is_authenticated:
        tier = user.profile.current_tier(now or timezone.now())
        if tier is not None and tier.priority_booking_hours:
            return tier.priority_booking_hours
    return shortest_priority()


def friends_open_at(screening, hours=None):
    """When every current member can book a screening not yet on general
    sale: the on-sale time less the shortest priority any tier on sale
    gives. None when no tier gives priority, or it's Friends only."""
    hours = hours or shortest_priority()
    if screening.public_onsale_at is None or hours is None:
        return None
    return screening.public_onsale_at - timedelta(hours=hours)


def mark_not_yet_open(user, screenings, now=None):
    """Give each screening this customer can't book yet a not_yet_open
    for its listing label (4.18): Friends only, Friends from a time, or
    open to all from a time once Friends can book. None on the rest.
    The tiers are looked up once, however many screenings."""
    now = now or timezone.now()
    hours = priority_hours(user, now)
    for screening in screenings:
        screening.not_yet_open = None
        if can_book(user, screening, now):
            continue
        friends = friends_open_at(screening, hours) if hours else None
        if screening.public_onsale_at is None:
            screening.not_yet_open = {'kind': 'friends_only'}
        elif friends and now < friends:
            screening.not_yet_open = {'kind': 'friends_from', 'at': friends}
        else:
            screening.not_yet_open = {'kind': 'open_from',
                                      'at': screening.public_onsale_at}
    return screenings


class WithdrawalRefused(Exception):
    """A membership staff can't refund in full, with the reason."""


def booking_that_used(purchase):
    """A live booking that used this membership, if any: one paid in
    its year, since it was bought, that took its discount, a free
    ticket or a seat before general sale (4.22)."""
    starts = max(purchase.purchased_at,
                 purchase.expires_at - MEMBERSHIP_LENGTH)
    return Booking.objects.filter(
        Q(ticket_discount_percent__gt=0)
        | Q(food_drink_discount_percent__gt=0)
        | Q(free_ticket_used=True)
        | Q(screening__public_onsale_at__isnull=True)
        | Q(paid_at__lt=F('screening__public_onsale_at')),
        user=purchase.user_id, membership_tier_at_booking__isnull=False,
        status__in=[Booking.Status.PAID,
                    Booking.Status.CANCELLATION_REQUESTED],
        paid_at__gte=starts, paid_at__lt=purchase.expires_at,
    ).order_by('paid_at').first()


def withdraw_membership(purchase, staff, reason):
    """Refund a membership in full within the withdrawal period, if no
    booking has used it, and give the profile back the year before it,
    or none (4.22). It's a staff action with a required reason, logged.
    Raises WithdrawalRefused, saving nothing, when it can't be done."""
    if not reason or not reason.strip():
        raise ValueError('A refund needs a reason.')
    days = get_settings().withdrawal_days
    with transaction.atomic():
        purchase = MembershipPurchase.objects.select_for_update().get(
            pk=purchase.pk)
        if purchase.status != MembershipPurchase.Status.PAID:
            raise WithdrawalRefused('That membership was never paid for, '
                                    'or has been refunded already.')
        now = timezone.now()
        if purchase.purchased_at < now - timedelta(days=days):
            raise WithdrawalRefused(f'It was bought more than {days} days '
                                    f'ago, so it can no longer be '
                                    f'refunded in full.')
        profile = Profile.objects.select_for_update().get(
            user_id=purchase.user_id)
        if profile.membership_expires_at != purchase.expires_at:
            raise WithdrawalRefused('A renewal follows this year. Refund '
                                    'the renewal first.')
        used = booking_that_used(purchase)
        if used:
            raise WithdrawalRefused(f'Booking {used.reference} used it, so '
                                    f'it can no longer be refunded in '
                                    f'full.')
        purchase.status = MembershipPurchase.Status.REFUNDED
        purchase.save(update_fields=['status'])
        before = purchase.expires_at - MEMBERSHIP_LENGTH
        if before > now:
            profile.membership_expires_at = before
        else:
            profile.membership_tier = None
            profile.membership_expires_at = None
        profile.save(update_fields=['membership_tier',
                                    'membership_expires_at'])
        queue_refund(None, purchase.stripe_payment_intent_id,
                     purchase.amount_paid_pence, 'Withdrawn within '
                     f'{days} days', membership_purchase=purchase,
                     created_by=staff)
        log_action(staff, AuditLogEntry.Action.REFUND, reason,
                   user=purchase.user)
    return purchase


def save_promo(promo, actor, reason, ticket_types=None):
    """Add or change a promo code and log who did it and why. It's the
    only way staff change a code, so every change has an audit entry
    (4.2, 4.9). The entry names the code, as a code can be renamed."""
    if not reason or not reason.strip():
        raise ValueError('A promo code change needs a reason.')
    action = (AuditLogEntry.Action.PROMO_CODE_CHANGED if promo.pk
              else AuditLogEntry.Action.PROMO_CODE_ADDED)
    with transaction.atomic():
        promo.save()
        if ticket_types is not None:
            promo.ticket_types.set(ticket_types)
        log_action(actor, action, f'{promo.code}: {reason.strip()}')
    return promo
