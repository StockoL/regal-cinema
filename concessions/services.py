from datetime import timedelta

from django.db import transaction
from django.db.models import (BooleanField, Count, Exists, ExpressionWrapper,
                              F, IntegerField, Max, OuterRef, Prefetch, Q,
                              Subquery, Sum)
from django.db.models.functions import Coalesce
from django.utils import timezone

from bookings.models import Booking, Refund, SeatBooking, SeatHold
from screenings.models import Seat
from staff.audit import log_action
from staff.models import AuditLogEntry
from venue.models import get_settings

from .models import OrderItem, Product, StockMovement

# The most of one item a booking can take.
MAX_EACH = 10


def refunded():
    """Whether a food line has been refunded on its own (4.32). The
    refund is what cancels it: it's off the service list, and unless it
    was delivered, back on the shelf."""
    return Exists(Refund.objects.filter(order_item=OuterRef('pk')))


def still_taken():
    """Food lines that still have a claim on the shelf: not refunded,
    or refunded after they were delivered and eaten."""
    return ~refunded() | Q(status=OrderItem.Status.DELIVERED)


class FoodOrderError(Exception):
    """A food order that can't be taken. The message is for the
    customer, and the reason a short code, so the till can word it for
    staff without repeating the rule (4.14). A broken limit also
    carries the limit, and an item that has gone carries the product."""

    def __init__(self, message, reason, limit=None, product=None):
        super().__init__(message)
        self.reason = reason
        self.limit = limit
        self.product = product


class OrderStatusRefused(Exception):
    """An item that can't be moved to the status asked for."""


class StockMovementRefused(Exception):
    """A movement that would record nothing, or for no known reason."""


class StartedFoodNeedsNote(Exception):
    """Food the venue has started on can't be cancelled without a
    note from someone allowed to (4.3)."""


def total(queryset):
    """The sum of `quantity` over a queryset of one product's rows, as a
    subquery, or 0 when there are none."""
    summed = (queryset.order_by().values('product')
              .annotate(total=Sum('quantity')).values('total'))
    return Coalesce(Subquery(summed, output_field=IntegerField()), 0)


def with_stock(products, basket=None):
    """Each product with `tracked`, whether it has any stock movements,
    and `available`: the movements added up, less food in paid bookings
    that aren't cancelled, less food in pending bookings whose holds
    haven't expired (4.3), other than `basket`, whose own food is still
    there for it. Worked out in the same query, never stored."""
    mine = {'product': OuterRef('pk')}
    live_hold = SeatHold.objects.filter(booking=OuterRef('booking'),
                                        expires_at__gt=timezone.now())
    return products.annotate(
        tracked=Exists(StockMovement.objects.filter(**mine)),
        available=(
            total(StockMovement.objects.filter(**mine))
            - total(OrderItem.objects.filter(still_taken(),
                                             booking__status__in=SERVED,
                                             **mine))
            - total(OrderItem.objects.filter(
                Exists(live_hold), booking__status=Booking.Status.PENDING,
                **mine,
            ).exclude(booking=basket))
        ),
    )


def stock_levels():
    """Every product still sold, with its stock (see with_stock),
    `on_sale`, whether it's on the online menu, and `low`: tracked,
    and at or below its low-stock threshold (4.3)."""
    return with_stock(Product.objects.filter(is_active=True)).annotate(
        on_sale=ExpressionWrapper(
            Q(is_available=True) & (Q(tracked=False) | Q(available__gt=0)),
            output_field=BooleanField(),
        ),
        low=ExpressionWrapper(
            Q(tracked=True, available__lte=F('low_stock_threshold')),
            output_field=BooleanField(),
        ),
    )


def menu(basket=None):
    """What can be ordered online now: products still sold and not
    sold out today, drinks first, then by name (4.3). A product with
    stock movements is sold out when none are left, counting what's in
    `basket`, the pending booking it's shown for, as still there."""
    return with_stock(
        Product.objects.filter(is_active=True, is_available=True), basket
    ).filter(Q(tracked=False) | Q(available__gt=0))


def set_sold_out(product, sold_out):
    """Take an item off the online menu for today, or put it back
    (4.3). Food already paid for is still served, and a basket with it
    in loses it when Pay is pressed."""
    product.is_available = not sold_out
    product.save(update_fields=['is_available'])
    return product


def food_orders_closed(screening, venue):
    """Orders close the venue's cutoff before the listed start, 90
    minutes by default, so the bar has time to plan (4.3, 4.23)."""
    cutoff = screening.date_time - timedelta(
        minutes=venue.food_order_cutoff_minutes
    )
    return timezone.now() >= cutoff


def fulfilment_choices(screening):
    """How food can be handed over for this screening: brought to the
    seats unless seat delivery is off for it, or collected from the
    bar (4.3)."""
    if screening.seat_delivery_on_under(get_settings()):
        return [Booking.FoodFulfilment.SEAT, Booking.FoodFulfilment.BAR]
    return [Booking.FoodFulfilment.BAR]


def set_food_order(booking, quantities, fulfilment):
    """Replace the booking's food with these quantities, keyed by
    product id, handed over as chosen once for the whole booking. Each
    line copies the price and VAT rate of the moment, so a later change
    never alters it (4.3). A zero leaves it out."""
    wanted = {pk: quantity for pk, quantity in quantities.items()
              if quantity}
    venue = get_settings()
    if wanted and food_orders_closed(booking.screening, venue):
        raise FoodOrderError(
            f'Food and drink orders close '
            f'{venue.food_order_cutoff_minutes} minutes before the start, '
            f"so they've closed for this screening.",
            'closed', limit=venue.food_order_cutoff_minutes,
        )
    offered = fulfilment_choices(booking.screening)
    if wanted and fulfilment not in offered:
        if fulfilment == Booking.FoodFulfilment.SEAT:
            raise FoodOrderError("Food can't be brought to the seats for "
                                 "this screening, so please collect it "
                                 "from the bar.", 'no_seat_delivery')
        raise FoodOrderError('Choose whether to have it brought to your '
                             'seats or collect it from the bar.',
                             'no_fulfilment')
    if any(not 0 < quantity <= MAX_EACH for quantity in wanted.values()):
        raise FoodOrderError(f'You can order up to {MAX_EACH} of each item.',
                             'too_many_each', limit=MAX_EACH)
    with transaction.atomic():
        # Locked in id order before the stock is counted, so a second
        # basket after the last one waits and then sees it gone.
        list(Product.objects.select_for_update().filter(pk__in=wanted)
             .order_by('pk').values_list('pk'))
        products = menu(booking).in_bulk(wanted)
        for pk, quantity in wanted.items():
            if pk not in products:
                gone = Product.objects.filter(pk=pk).first()
                raise FoodOrderError(
                    f"Sorry, {gone or 'that item'} isn't available now.",
                    'unavailable',
                )
            if products[pk].tracked and quantity > products[pk].available:
                raise FoodOrderError(f'Only {products[pk].available} '
                                     f'{products[pk]} left.', 'low_stock',
                                     limit=products[pk].available)
        booking.order_items.all().delete()
        OrderItem.objects.bulk_create(
            OrderItem(booking=booking, product=products[pk],
                      quantity=quantity,
                      unit_price_pence=products[pk].price_pence,
                      vat_rate_percent=products[pk].vat_rate_percent)
            for pk, quantity in wanted.items()
        )
        booking.food_fulfilment = fulfilment if wanted else ''
        booking.save(update_fields=['food_fulfilment'])


def drop_unavailable_food(booking):
    """Take off a pending booking's food that can no longer be had:
    all of it once orders have closed, or any item sold out or retired
    since it was added (4.3). Nothing has been paid for it. Returns
    what was taken off, as FoodOrderErrors that aren't raised."""
    items = list(booking.order_items.select_related('product'))
    if not items:
        return []
    venue = get_settings()
    if food_orders_closed(booking.screening, venue):
        gone = items
        reasons = [FoodOrderError(
            f'Food and drink orders close '
            f'{venue.food_order_cutoff_minutes} minutes before the start, '
            f"so we've taken the food off your order.",
            'closed_since', limit=venue.food_order_cutoff_minutes,
        )]
    else:
        on_menu = set(menu(booking).values_list('pk', flat=True))
        gone = [item for item in items if item.product_id not in on_menu]
        reasons = [FoodOrderError(f"Sorry, {item.product} has sold out, so "
                                  f"we've taken it off your order.",
                                  'sold_out', product=item.product)
                   for item in gone]
    if gone:
        with transaction.atomic():
            OrderItem.objects.filter(pk__in=[i.pk for i in gone]).delete()
            if len(gone) == len(items):
                booking.food_fulfilment = ''
                booking.save(update_fields=['food_fulfilment'])
    return reasons


# The bookings whose food is served: a request to cancel still stands
# until staff decide (4.22), as on the guest list.
SERVED = [Booking.Status.PAID, Booking.Status.CANCELLATION_REQUESTED]


def walking_position(booking):
    """Where staff reach a party: by its first seat, the stalls front
    to back and then the circle. A party with no seat left goes last."""
    return min(
        ((0 if sold.seat.area == Seat.Area.STALLS else 1,
          sold.seat.row_index, sold.seat.column_index)
         for sold in booking.seats.all()),
        default=(2, 0, 0),
    )


def service_list(screening):
    """A screening's food for staff to serve (4.3): seat deliveries in
    the order staff walk the room, and bar collections by booking
    reference. Returns the two lists of bookings."""
    bookings = list(
        screening.bookings.filter(status__in=SERVED,
                                  order_items__isnull=False,
                                  order_items__refunds__isnull=True)
        .distinct()
        .prefetch_related(
            Prefetch('order_items',
                     queryset=OrderItem.objects.filter(~refunded())
                     .select_related('product')),
            Prefetch('seats',
                     queryset=SeatBooking.objects.live()
                     .select_related('seat')),
        )
    )
    seats = sorted(
        (b for b in bookings
         if b.food_fulfilment == Booking.FoodFulfilment.SEAT),
        key=walking_position,
    )
    bar = sorted(
        (b for b in bookings
         if b.food_fulfilment == Booking.FoodFulfilment.BAR),
        key=lambda booking: booking.reference,
    )
    return seats, bar


def service_list_version(screening_id):
    """A short string that changes whenever a screening's service list
    would, for its ETag (4.3), from one query: how many items are on
    it, the sum of their ids, which moves whenever one joins or leaves,
    and the latest status change logged against them."""
    entries = 'booking__audit_entries'
    found = OrderItem.objects.filter(
        ~refunded(), booking__screening_id=screening_id,
        booking__status__in=SERVED,
    ).aggregate(
        count=Count('id', distinct=True),
        ids=Sum('id', distinct=True),
        latest=Max(f'{entries}__id', filter=Q(**{
            f'{entries}__action_type':
                AuditLogEntry.Action.ORDER_STATUS_CHANGED,
        })),
    )
    return f"{found['count']}-{found['ids'] or 0}-{found['latest'] or 0}"


def set_order_item_status(item, status, staff):
    """Move an item along the service list (4.3). Any status can be
    chosen, so a mistap can be put back, and each change is logged
    with the status reached as its reason (4.9). The same status again
    is no change, so a double tap logs nothing. The booking is locked
    before the item, the same order as approving a cancellation, so a
    change can't slip in while the booking is cancelled. A line that
    has been refunded is off the list and can't be moved (4.32)."""
    if status not in OrderItem.Status.values:
        raise OrderStatusRefused()
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(
            pk=item.booking_id
        )
        item = (OrderItem.objects.select_for_update(of=('self',))
                .select_related('product').get(pk=item.pk))
        item.booking = booking
        if booking.status not in SERVED or item.refunds.exists():
            raise OrderStatusRefused()
        if item.status == status:
            return item
        item.status = status
        item.save(update_fields=['status'])
        log_action(staff, AuditLogEntry.Action.ORDER_STATUS_CHANGED,
                   f'{item}: {item.get_status_display()}',
                   booking=item.booking)
    return item


# Food the venue has started on.
STARTED = [OrderItem.Status.PREPARING, OrderItem.Status.DELIVERED]


def cancel_started_food(booking, staff, note):
    """Before a booking's food is cancelled with its seats: items still
    at Ordered just go, but any the venue has started on, preparing or
    delivered, need cancel_started_food and a note, which is logged on
    its own, since the note to the customer is emailed (4.3, 4.22)."""
    started = list(booking.order_items.filter(status__in=STARTED)
                   .select_related('product'))
    if not started:
        return
    note = (note or '').strip()
    if not note or not staff.has_perm('concessions.cancel_started_food'):
        raise StartedFoodNeedsNote()
    items = '; '.join(f'{item}: {item.get_status_display()}'
                      for item in started)
    log_action(staff, AuditLogEntry.Action.ORDER_STATUS_CHANGED,
               f'Cancelled after it was started: {items}. {note}',
               booking=booking)


def expected_on_shelf(product):
    """What should be on the shelf: the movements added up, less food
    that has left it, delivered or for a screening that has finished,
    in bookings that aren't cancelled. Paid food not yet served is
    still on the shelf, waiting, and so is food refunded before it was
    delivered (4.32)."""
    handed_over = OrderItem.objects.filter(
        Q(status=OrderItem.Status.DELIVERED)
        | (Q(booking__screening__ends_at__lte=timezone.now())
           & ~refunded()),
        product=product, booking__status__in=SERVED,
    )
    return (
        (product.stock_movements.aggregate(total=Sum('quantity'))['total']
         or 0)
        - (handed_over.aggregate(total=Sum('quantity'))['total'] or 0)
    )


def record_movement(product, reason, quantity, staff):
    """Record a restock or waste of `quantity`, or a count of what's on
    the shelf, which records the difference from what was expected
    (4.3). Every movement is logged (4.9). A count that matches records
    nothing and returns None, since a movement is never zero."""
    Reason = StockMovement.Reason
    # A shelf can be counted empty; a restock or waste needs at least one.
    least = 0 if reason == Reason.COUNT else 1
    if reason not in Reason.values or quantity < least:
        raise StockMovementRefused()
    with transaction.atomic():
        product = Product.objects.select_for_update().get(pk=product.pk)
        detail = ''
        if reason == Reason.COUNT:
            expected = expected_on_shelf(product)
            detail = f': {quantity} on the shelf, {expected} expected'
            quantity -= expected
            if not quantity:
                return None
        elif reason == Reason.WASTE:
            quantity = -quantity
        movement = StockMovement.objects.create(
            product=product, quantity=quantity, reason=reason,
            created_by=staff,
        )
        log_action(staff, AuditLogEntry.Action.STOCK_MOVED,
                   f'{movement}{detail}')
    return movement
