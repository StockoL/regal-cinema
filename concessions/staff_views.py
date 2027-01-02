from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import cache_control
from django.views.decorators.http import condition, require_POST

from screenings.models import Screening
from staff.views import staff_permission_required

from .forms import StockMovementForm
from .models import OrderItem, Product, StockMovement
from .services import (SERVED, OrderStatusRefused, record_movement,
                       service_list, service_list_version,
                       set_order_item_status, set_sold_out, stock_levels,
                       with_stock)


def lists_context(pk):
    screening = get_object_or_404(
        Screening.objects.select_related('film', 'screen'), pk=pk
    )
    seats, bar = service_list(screening)
    return {
        'screening': screening,
        'seat_deliveries': seats,
        'bar_collections': bar,
        'statuses': OrderItem.Status.choices,
    }


@staff_permission_required('concessions.serve_orders')
def service_list_page(request, pk):
    """What the bar works from at one screening: food to take to the
    seats in walking order, and food to hand over at the bar (journey
    3, "Service list"; 4.3)."""
    return render(request, 'concessions/staff/service_list.html', {
        **lists_context(pk), 'version': service_list_version(pk),
    })


@staff_permission_required('concessions.serve_orders')
@cache_control(private=True, no_cache=True)
@condition(etag_func=lambda request, pk: service_list_version(pk))
def service_lists(request, pk):
    """The two lists alone, which the page asks for again to keep
    itself current. Nothing changed is answered "not modified" (4.3)."""
    return render(request, 'concessions/staff/_service_lists.html',
                  lists_context(pk))


@require_POST
@staff_permission_required('concessions.serve_orders')
def set_item_status(request, pk, item_pk):
    """Move one item on, then come back to it on the list (4.3)."""
    item = get_object_or_404(
        OrderItem.objects.select_related('booking', 'product'),
        pk=item_pk, booking__screening_id=pk,
    )
    reference = item.booking.reference
    try:
        item = set_order_item_status(item, request.POST.get('status'),
                                     request.user)
    except OrderStatusRefused:
        if item.booking.status not in SERVED:
            messages.error(request, f"{reference} isn't on the service "
                                    f"list any more, so its food can't "
                                    f"be moved on.")
        elif item.refunds.exists():
            messages.error(request, f'{item} on {reference} has been '
                                    'refunded, so it is off the list.')
        else:
            messages.error(request, 'Choose Ordered, Preparing or '
                                    'Delivered.')
    else:
        messages.success(request, f'{item} for {reference}: '
                                  f'{item.get_status_display()}.')
    url = reverse('concessions_staff:service_list', args=[pk])
    return redirect(f'{url}#item-{item.pk}')


def stock_message(product, reason, quantity, movement):
    """What a recorded delivery, waste or count did, in words."""
    left = with_stock(Product.objects.filter(pk=product.pk)).get().available
    if reason == StockMovement.Reason.RESTOCK:
        done = f'{quantity} delivered'
    elif reason == StockMovement.Reason.WASTE:
        done = f'{quantity} wasted'
    elif movement is None:
        return (f'{product}: counted {quantity}, as expected, so nothing '
                f'has changed.')
    else:
        way = 'more' if movement.quantity > 0 else 'fewer'
        done = (f'counted {quantity}, {abs(movement.quantity)} {way} than '
                f'expected')
    return f'{product}: {done}. {left} left to sell.'


@staff_permission_required('concessions.serve_orders')
def products(request):
    """What's sold at the bar, each with a switch to mark it sold out
    for today and put it back on sale, or for a product whose stock is
    counted, what's left, with a form to record a delivery, waste or a
    count (4.3)."""
    form = StockMovementForm(request.POST or None)
    if form.is_valid():
        product, reason, quantity = (form.cleaned_data[name] for name in
                                     ('product', 'reason', 'quantity'))
        movement = record_movement(product, reason, quantity, request.user)
        messages.success(request,
                         stock_message(product, reason, quantity, movement))
        url = reverse('concessions_staff:products')
        return redirect(f'{url}#product-{product.pk}')
    return render(request, 'concessions/staff/products.html', {
        'products': stock_levels(),
        'form': form,
    })


@require_POST
@staff_permission_required('concessions.serve_orders')
def set_product_sold_out(request, pk):
    """The form says which way to switch, so a double tap does no
    harm."""
    product = get_object_or_404(Product, pk=pk, is_active=True)
    sold_out = request.POST.get('sold_out') == 'yes'
    set_sold_out(product, sold_out)
    if sold_out:
        messages.success(request, f"{product} is sold out. It's off the "
                                  f"online menu until you put it back on "
                                  f"sale.")
    else:
        messages.success(request, f'{product} is back on the online menu.')
    url = reverse('concessions_staff:products')
    return redirect(f'{url}#product-{product.pk}')
