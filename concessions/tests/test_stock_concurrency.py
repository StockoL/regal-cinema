import threading
import time
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.test import TransactionTestCase
from django.utils import timezone

from bookings.models import Booking, SeatHold
from bookings.tests.test_holds import make_screening
from concessions.models import OrderItem, Product, StockMovement
from concessions.services import FoodOrderError, set_food_order
from screenings.models import TicketType


class LastOneRaceTests(TransactionTestCase):
    """Two customers can't both buy the last one (journey 3, "Stock
    ledger"), each on their own database connection, as the seat race
    in bookings is tested."""

    serialized_rollback = True

    def test_a_second_basket_waits_and_finds_it_gone(self):
        beer = Product.objects.create(name='Craft beer', price_pence=550,
                                      category='drink')
        staff = get_user_model().objects.create_user(
            'staff@example.com', 'a-long-pw-1', is_staff=True)
        StockMovement.objects.create(product=beer, quantity=3,
                                     reason='restock', created_by=staff)
        screening, seats = make_screening()
        screening.date_time = timezone.now() + timedelta(days=7)
        screening.save()
        adult = TicketType.objects.get(name='Adult')
        baskets = []
        for seat in seats:
            basket = Booking.objects.create(screening=screening,
                                            status=Booking.Status.PENDING)
            SeatHold.objects.create(
                screening=screening, seat=seat, ticket_type=adult,
                session_key=f'session-{seat.pk}', booking=basket,
                expires_at=timezone.now() + timedelta(minutes=10),
            )
            baskets.append(basket)
        taken = threading.Event()
        outcome = {}

        def first_takes_the_last_three():
            try:
                with transaction.atomic():
                    set_food_order(baskets[0], {beer.pk: 3}, 'bar')
                    taken.set()
                    # Still uncommitted while the second one tries.
                    time.sleep(1)
            finally:
                connection.close()

        def second_wants_one():
            try:
                taken.wait(timeout=10)
                set_food_order(baskets[1], {beer.pk: 1}, 'bar')
                outcome['second'] = 'ordered'
            except FoodOrderError as refused:
                outcome['second'] = str(refused)
            finally:
                connection.close()

        threads = [threading.Thread(target=first_takes_the_last_three),
                   threading.Thread(target=second_wants_one)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual(outcome['second'],
                         "Sorry, Craft beer isn't available now.")
        self.assertEqual(
            list(OrderItem.objects.values_list('booking', 'quantity')),
            [(baskets[0].pk, 3)],
        )
