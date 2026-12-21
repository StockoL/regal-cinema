from datetime import timedelta
from html import unescape

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection
from django.db.models import ProtectedError
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking, SeatHold
from bookings.tests.test_holds import make_screening
from bookings.tests.test_views import text_of
from concessions.models import OrderItem, Product, StockMovement
from concessions.services import (FoodOrderError, StockMovementRefused,
                                  drop_unavailable_food, menu,
                                  record_movement, set_food_order,
                                  set_sold_out, with_stock)
from screenings.models import Screening, TicketType
from staff.models import AuditLogEntry

User = get_user_model()


class StockMovementTests(TestCase):
    """Stock is a ledger of movements, never a counter (architecture
    4.3)."""

    def setUp(self):
        self.beer = Product.objects.create(name='Craft beer',
                                           price_pence=550, category='drink')
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)

    def move(self, quantity, reason=StockMovement.Reason.RESTOCK):
        return StockMovement.objects.create(
            product=self.beer, quantity=quantity, reason=reason,
            created_by=self.staff,
        )

    def test_a_movement_records_who_what_and_when(self):
        movement = self.move(24)
        self.assertEqual(
            (movement.product, movement.quantity, movement.reason,
             movement.created_by),
            (self.beer, 24, 'restock', self.staff),
        )
        self.assertIsNotNone(movement.created_at)

    def test_waste_is_a_negative_movement(self):
        self.assertEqual(self.move(-2, StockMovement.Reason.WASTE).quantity,
                         -2)

    def test_the_reasons_are_restock_waste_and_count(self):
        self.assertEqual(StockMovement.Reason.values,
                         ['restock', 'waste', 'count'])

    def test_a_product_with_movements_cant_be_deleted(self):
        """Its history has value: retire it with is_active (4.21)."""
        self.move(24)
        with self.assertRaises(ProtectedError):
            self.beer.delete()

    def test_a_staff_account_with_movements_cant_be_deleted(self):
        """Staff are deactivated, never deleted, so the ledger always
        names a real person (4.21)."""
        self.move(24)
        with self.assertRaises(ProtectedError):
            self.staff.delete()

    def test_it_reads_as_the_change(self):
        self.assertEqual(str(self.move(24)), 'Craft beer +24, restock')
        self.assertEqual(str(self.move(-2, StockMovement.Reason.WASTE)),
                         'Craft beer -2, waste')


class AvailableStockTests(TestCase):
    """What's available is worked out each time: the movements added up,
    less food in paid bookings that aren't cancelled, less food in
    pending bookings that haven't expired (journey 3, "Stock ledger";
    4.3)."""

    def setUp(self):
        self.beer = Product.objects.create(name='Craft beer',
                                           price_pence=550, category='drink')
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.screening, self.seats = make_screening()

    def restock(self, quantity):
        StockMovement.objects.create(product=self.beer, quantity=quantity,
                                     reason='restock', created_by=self.staff)

    def order(self, quantity, status=Booking.Status.PAID, hold=None):
        """A booking with the beer on it, and for a pending one a seat
        hold ending in `hold` minutes."""
        booking = Booking.objects.create(screening=self.screening,
                                         status=status)
        OrderItem.objects.create(booking=booking, product=self.beer,
                                 quantity=quantity, unit_price_pence=550,
                                 vat_rate_percent=20)
        if hold is not None:
            SeatHold.objects.create(
                screening=self.screening, seat=self.seats[booking.pk % 2],
                ticket_type=TicketType.objects.get(name='Adult'),
                session_key=f'session-{booking.pk}', booking=booking,
                expires_at=timezone.now() + timedelta(minutes=hold),
            )
        return booking

    def available(self):
        return with_stock(Product.objects.filter(pk=self.beer.pk)).get()

    def test_a_product_with_no_movements_isnt_tracked(self):
        """It keeps the manual sold-out switch."""
        self.order(3)
        beer = self.available()
        self.assertFalse(beer.tracked)
        self.assertIn(self.beer, menu())

    def test_paid_food_comes_off_the_movements(self):
        self.restock(24)
        StockMovement.objects.create(product=self.beer, quantity=-4,
                                     reason='waste', created_by=self.staff)
        self.order(3)
        self.order(2, status=Booking.Status.CANCELLATION_REQUESTED)
        beer = self.available()
        self.assertTrue(beer.tracked)
        self.assertEqual(beer.available, 15)

    def test_cancelled_and_refunded_food_is_back_in_stock(self):
        self.restock(10)
        self.order(3, status=Booking.Status.CANCELLED)
        self.order(2, status=Booking.Status.REFUNDED)
        self.assertEqual(self.available().available, 10)

    def test_a_basket_counts_only_while_its_hold_lasts(self):
        self.restock(10)
        self.order(3, status=Booking.Status.PENDING, hold=10)
        self.order(2, status=Booking.Status.PENDING, hold=-1)
        self.order(4, status=Booking.Status.PENDING)
        self.assertEqual(self.available().available, 7)

    def test_none_left_takes_it_off_the_menu(self):
        self.restock(3)
        self.order(3)
        self.assertEqual(self.available().available, 0)
        self.assertNotIn(self.beer, menu())

    def test_some_left_keeps_it_on_the_menu(self):
        self.restock(3)
        self.order(2)
        self.assertIn(self.beer, menu())

    def test_the_menu_takes_one_query(self):
        """However many products and orders."""
        self.restock(3)
        self.order(1)
        Product.objects.create(name='Cola', price_pence=300,
                               category='drink')
        with self.assertNumQueries(1):
            list(menu())

    def test_a_basket_keeps_its_own_food_on_its_menu(self):
        """The last one, in this customer's basket, is still theirs to
        keep, so their food page and checkout don't take it away."""
        self.screening.date_time = timezone.now() + timedelta(days=7)
        self.screening.save()
        self.restock(3)
        basket = self.order(3, status=Booking.Status.PENDING, hold=10)
        self.assertNotIn(self.beer, menu())
        self.assertIn(self.beer, menu(basket))
        self.assertEqual(drop_unavailable_food(basket), [])
        set_food_order(basket, {self.beer.pk: 2}, 'bar')
        self.assertEqual(basket.order_items.get().quantity, 2)


class LastOneTests(TestCase):
    """Two customers can't both buy the last one: the products are
    locked while a basket takes them, and a quantity above what's left
    is refused (journey 3, "Stock ledger"; 4.3)."""

    def setUp(self):
        self.beer = Product.objects.create(name='Craft beer',
                                           price_pence=550, category='drink')
        staff = User.objects.create_user('staff@example.com', 'a-long-pw-1',
                                         is_staff=True)
        StockMovement.objects.create(product=self.beer, quantity=3,
                                     reason='restock', created_by=staff)
        screening, _ = make_screening()
        screening.date_time = timezone.now() + timedelta(days=7)
        screening.save()
        self.basket = Booking.objects.create(screening=screening,
                                             status=Booking.Status.PENDING)

    def test_more_than_is_left_is_refused(self):
        with self.assertRaisesMessage(FoodOrderError,
                                      'Only 3 Craft beer left.'):
            set_food_order(self.basket, {self.beer.pk: 4}, 'bar')
        self.assertFalse(self.basket.order_items.exists())

    def test_all_that_is_left_can_be_had(self):
        set_food_order(self.basket, {self.beer.pk: 3}, 'bar')
        self.assertEqual(self.basket.order_items.get().quantity, 3)

    def test_an_untracked_product_takes_any_quantity(self):
        cola = Product.objects.create(name='Cola', price_pence=300,
                                      category='drink')
        set_food_order(self.basket, {cola.pk: 10}, 'bar')
        self.assertEqual(self.basket.order_items.get().quantity, 10)

    def test_the_products_are_locked_before_stock_is_counted(self):
        with CaptureQueriesContext(connection) as queries:
            set_food_order(self.basket, {self.beer.pk: 1}, 'bar')
        sql = [query['sql'] for query in queries.captured_queries]
        lock = next(i for i, q in enumerate(sql)
                    if 'FOR UPDATE' in q and 'FROM "concessions_product"' in q)
        counted = next(i for i, q in enumerate(sql)
                       if 'concessions_stockmovement' in q)
        self.assertLess(lock, counted)


class RecordMovementTests(TestCase):
    """Staff record restocks, waste and counts, each with an audit
    entry (journey 3, "Stock ledger"; 4.3, 4.9)."""

    def setUp(self):
        self.beer = Product.objects.create(name='Craft beer',
                                           price_pence=550, category='drink')
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.screening, _ = make_screening()

    def movements(self):
        return list(self.beer.stock_movements.order_by('id')
                    .values_list('quantity', 'reason'))

    def serve(self, quantity, status=OrderItem.Status.ORDERED,
              booking_status=Booking.Status.PAID):
        booking = Booking.objects.create(screening=self.screening,
                                         status=booking_status)
        OrderItem.objects.create(booking=booking, product=self.beer,
                                 quantity=quantity, unit_price_pence=550,
                                 vat_rate_percent=20, status=status)

    def test_a_restock_adds_and_is_logged(self):
        record_movement(self.beer, 'restock', 24, self.staff)
        self.assertEqual(self.movements(), [(24, 'restock')])
        entry = AuditLogEntry.objects.get()
        self.assertEqual(entry.action_type, AuditLogEntry.Action.STOCK_MOVED)
        self.assertEqual(entry.actor, self.staff)
        self.assertEqual(entry.reason, 'Craft beer +24, restock')

    def test_waste_takes_away(self):
        record_movement(self.beer, 'waste', 2, self.staff)
        self.assertEqual(self.movements(), [(-2, 'waste')])

    def test_nothing_or_less_is_refused(self):
        for reason, quantity in [('restock', 0), ('waste', 0),
                                 ('restock', -3), ('count', -1)]:
            with self.assertRaises(StockMovementRefused):
                record_movement(self.beer, reason, quantity, self.staff)
        self.assertEqual(self.movements(), [])
        self.assertFalse(AuditLogEntry.objects.exists())

    def test_an_unknown_reason_is_refused(self):
        with self.assertRaises(StockMovementRefused):
            record_movement(self.beer, 'theft', 2, self.staff)

    def test_a_count_records_the_difference_from_the_shelf(self):
        """24 in, 3 delivered and 2 for a finished screening have left
        the shelf; 4 paid but not yet served are still on it, and a
        cancelled order never left. 19 expected, 17 counted."""
        record_movement(self.beer, 'restock', 24, self.staff)
        self.screening.date_time = timezone.now() - timedelta(hours=3)
        self.screening.save()
        self.serve(2)
        finished = self.screening
        self.screening = Screening.objects.create(
            film=finished.film, screen=finished.screen,
            layout=finished.layout, ticket_class=finished.ticket_class,
            date_time=timezone.now() + timedelta(days=1),
        )
        self.serve(3, status=OrderItem.Status.DELIVERED)
        self.serve(4)
        self.serve(5, status=OrderItem.Status.DELIVERED,
                   booking_status=Booking.Status.CANCELLED)
        record_movement(self.beer, 'count', 17, self.staff)
        self.assertEqual(self.movements(), [(24, 'restock'), (-2, 'count')])
        self.assertEqual(AuditLogEntry.objects.first().reason,
                         'Craft beer -2, count: 17 on the shelf, '
                         '19 expected')

    def test_a_count_that_matches_records_nothing(self):
        record_movement(self.beer, 'restock', 6, self.staff)
        self.assertIsNone(record_movement(self.beer, 'count', 6, self.staff))
        self.assertEqual(self.movements(), [(6, 'restock')])
        self.assertEqual(AuditLogEntry.objects.count(), 1)

    def test_the_product_is_locked_before_the_shelf_is_worked_out(self):
        """So two counts at once can't both correct the same gap."""
        with CaptureQueriesContext(connection) as queries:
            record_movement(self.beer, 'count', 5, self.staff)
        sql = [query['sql'] for query in queries.captured_queries]
        lock = next(i for i, q in enumerate(sql)
                    if 'FOR UPDATE' in q and 'FROM "concessions_product"' in q)
        shelf = next(i for i, q in enumerate(sql)
                     if 'concessions_stockmovement' in q)
        self.assertLess(lock, shelf)


class StockColumnTests(TestCase):
    """The Food and drink page shows what's left of each tracked
    product, flags it when it runs low, and its count takes over from
    the sold-out switch (journey 3, "Stock ledger"; 4.3)."""

    def setUp(self):
        self.beer = Product.objects.create(name='Craft beer',
                                           price_pence=550, category='drink',
                                           low_stock_threshold=5)
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(self.staff)
        self.url = reverse('concessions_staff:products')

    def row(self, product):
        """The text of a product's row on the page."""
        html = self.client.get(self.url).content.decode()
        start = html.index(f'id="product-{product.pk}"')
        return unescape(text_of(html[start:html.index('</tr>', start)]))

    def restock(self, quantity):
        record_movement(self.beer, 'restock', quantity, self.staff)

    def test_an_untracked_product_isnt_counted(self):
        row = self.row(self.beer)
        self.assertIn('Not counted', row)
        self.assertIn('Mark sold out', row)

    def test_a_tracked_product_shows_whats_left(self):
        self.restock(12)
        row = self.row(self.beer)
        self.assertIn('12 left', row)
        self.assertNotIn('running low', row)
        self.assertIn('Sold out at 0', row)
        self.assertNotIn('Mark sold out', row)

    def test_at_or_below_the_threshold_is_flagged_in_words(self):
        self.restock(5)
        self.assertIn('5 left, running low', self.row(self.beer))

    def test_none_left_is_sold_out(self):
        self.restock(1)
        record_movement(self.beer, 'waste', 1, self.staff)
        row = self.row(self.beer)
        self.assertIn('0 left, running low', row)
        self.assertIn('Sold out', row)

    def test_a_tracked_product_marked_sold_out_can_go_back_on(self):
        """The switch it had before its first count still undoes."""
        self.restock(12)
        set_sold_out(self.beer, True)
        self.assertIn('Put back on sale', self.row(self.beer))

    def test_the_page_takes_a_fixed_number_of_queries(self):
        """One for the products with their stock, whatever their
        number; the rest are the session, the user, permissions, the
        menu's needs-attention count and the venue settings."""
        self.restock(12)
        for name in ('Cola', 'Popcorn', 'Crisps'):
            product = Product.objects.create(name=name, price_pence=300,
                                             category='snack')
            record_movement(product, 'restock', 4, self.staff)
        with self.assertNumQueries(7):
            self.client.get(self.url)


class StockFormTests(TestCase):
    """Staff record a delivery, waste or a count from the Food and
    drink page (journey 3, "Stock ledger"; 4.3)."""

    def setUp(self):
        self.beer = Product.objects.create(name='Craft beer',
                                           price_pence=550, category='drink')
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(self.staff)
        self.url = reverse('concessions_staff:products')

    def record(self, reason, quantity, product=None):
        return self.client.post(self.url, {
            'product': (product or self.beer).pk, 'reason': reason,
            'quantity': quantity,
        })

    def page_text(self, response):
        return unescape(text_of(response.content.decode()))

    def test_the_page_offers_the_form(self):
        Product.objects.create(name='Old crisps', price_pence=100,
                               category='snack', is_active=False)
        response = self.client.get(self.url)
        for words in ('Record stock', 'Item', 'What happened',
                      'A delivery', 'Waste', 'A count of the shelf',
                      'How many', 'Record'):
            with self.subTest(words=words):
                self.assertContains(response, words)
        self.assertNotContains(response, 'Old crisps')

    def test_a_delivery_is_recorded_and_returns_to_the_item(self):
        response = self.record('restock', 24)
        self.assertRedirects(response, f'{self.url}#product-{self.beer.pk}',
                             fetch_redirect_response=False)
        self.assertEqual(self.beer.stock_movements.get().quantity, 24)
        page = self.page_text(self.client.get(self.url))
        self.assertIn('Craft beer: 24 delivered. 24 left to sell.', page)

    def test_waste_is_recorded(self):
        self.record('restock', 24)
        self.record('waste', 2)
        page = self.page_text(self.client.get(self.url))
        self.assertIn('Craft beer: 2 wasted. 22 left to sell.', page)

    def test_a_count_says_how_far_out_the_shelf_was(self):
        self.record('restock', 24)
        self.record('count', 21)
        page = self.page_text(self.client.get(self.url))
        self.assertIn('Craft beer: counted 21, 3 fewer than expected. 21 '
                      'left to sell.', page)
        self.record('count', 22)
        page = self.page_text(self.client.get(self.url))
        self.assertIn('Craft beer: counted 22, 1 more than expected.', page)

    def test_a_count_that_matches_changes_nothing(self):
        self.record('restock', 6)
        self.record('count', 6)
        self.assertEqual(self.beer.stock_movements.count(), 1)
        page = self.page_text(self.client.get(self.url))
        self.assertIn('Craft beer: counted 6, as expected, so nothing has '
                      'changed.', page)

    def test_anything_missing_or_wrong_is_explained_in_text(self):
        retired = Product.objects.create(name='Old crisps', price_pence=100,
                                         category='snack', is_active=False)
        cases = [
            ({'reason': 'restock', 'quantity': 3},
             'Choose an item.'),
            ({'product': retired.pk, 'reason': 'restock', 'quantity': 3},
             'Choose an item.'),
            ({'product': self.beer.pk, 'quantity': 3},
             'Choose what happened.'),
            ({'product': self.beer.pk, 'reason': 'restock', 'quantity': 0},
             'Enter how many, 1 or more.'),
            ({'product': self.beer.pk, 'reason': 'count', 'quantity': -1},
             'Enter how many are on the shelf, 0 or more.'),
            ({'product': self.beer.pk, 'reason': 'waste', 'quantity': 'two'},
             'Enter how many as a whole number.'),
        ]
        for data, error in cases:
            with self.subTest(error=error, data=data):
                response = self.client.post(self.url, data)
                self.assertEqual(response.status_code, 200)
                self.assertIn(error, self.page_text(response))
        self.assertFalse(StockMovement.objects.exists())

    def test_a_refused_entry_keeps_what_was_typed(self):
        response = self.record('restock', 0)
        self.assertContains(response, 'value="0"')
        self.assertContains(response, f'value="{self.beer.pk}" selected')
        self.assertContains(response, 'value="restock" checked')
        self.assertContains(response, 'aria-invalid="true"')
