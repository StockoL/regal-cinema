from datetime import timedelta
from html import unescape

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from bookings.models import Booking, SeatBooking
from bookings.tests.test_holds import make_screening
from bookings.tests.test_views import text_of
from concessions.models import OrderItem, Product
from concessions.services import (OrderStatusRefused, service_list,
                                  service_list_version,
                                  set_order_item_status)
from screenings.models import Screening, Seat, TicketType
from staff.models import AuditLogEntry

User = get_user_model()


class ServiceListSetUp(TestCase):
    """A screening, a product and a way to book a seat with food."""

    def setUp(self):
        self.screening, _ = make_screening()
        self.adult = TicketType.objects.get(name='Adult')
        self.cola = Product.objects.create(name='Cola', price_pence=300,
                                           category='drink')

    def book(self, reference, area, row, fulfilment='seat',
             status=Booking.Status.PAID, food=True):
        booking = Booking.objects.create(
            screening=self.screening, reference=reference, status=status,
            food_fulfilment=fulfilment if food else '',
        )
        seat = Seat.objects.create(
            screen=self.screening.screen, layout=self.screening.layout,
            area=area, row_label=reference[-1], number=1, row_index=row,
            column_index=1,
        )
        SeatBooking.objects.create(
            booking=booking, screening=self.screening, seat=seat,
            ticket_type=self.adult, price_pence=950, vat_rate_percent=20,
        )
        if food:
            OrderItem.objects.create(booking=booking, product=self.cola,
                                     quantity=1, unit_price_pence=300,
                                     vat_rate_percent=20)
        return booking

    def references(self, bookings):
        return [booking.reference for booking in bookings]


class ServiceListTests(ServiceListSetUp):
    """What staff work from at one screening (journey 3, "Service list";
    architecture 4.3): seat deliveries in the order staff walk the room,
    and bar collections by booking reference."""

    def test_seat_deliveries_go_stalls_front_to_back_then_circle(self):
        self.book('RGL-AAAAC', Seat.Area.CIRCLE, row=0)
        self.book('RGL-AAAAB', Seat.Area.STALLS, row=3)
        self.book('RGL-AAAAA', Seat.Area.STALLS, row=0)
        seats, _ = service_list(self.screening)
        self.assertEqual(self.references(seats),
                         ['RGL-AAAAA', 'RGL-AAAAB', 'RGL-AAAAC'])

    def test_bar_collections_go_by_reference(self):
        self.book('RGL-BBBBB', Seat.Area.STALLS, row=0, fulfilment='bar')
        self.book('RGL-AAAAA', Seat.Area.CIRCLE, row=0, fulfilment='bar')
        seats, bar = service_list(self.screening)
        self.assertEqual(seats, [])
        self.assertEqual(self.references(bar), ['RGL-AAAAA', 'RGL-BBBBB'])

    def test_only_food_for_people_coming_is_listed(self):
        """A request to cancel still stands until staff decide (4.22)."""
        self.book('RGL-AAAAA', Seat.Area.STALLS, row=0)
        self.book('RGL-AAAAB', Seat.Area.STALLS, row=1,
                  status=Booking.Status.CANCELLATION_REQUESTED)
        self.book('RGL-AAAAC', Seat.Area.STALLS, row=2,
                  status=Booking.Status.CANCELLED)
        self.book('RGL-AAAAD', Seat.Area.STALLS, row=3,
                  status=Booking.Status.PENDING)
        self.book('RGL-AAAAE', Seat.Area.STALLS, row=4, food=False)
        seats, _ = service_list(self.screening)
        self.assertEqual(self.references(seats), ['RGL-AAAAA', 'RGL-AAAAB'])


class OrderItemStatusTests(ServiceListSetUp):
    """Moving an item along the service list (journey 3, "Service
    list"; 4.3), logged with who and when (4.9)."""

    def setUp(self):
        super().setUp()
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.booking = self.book('RGL-AAAAA', Seat.Area.STALLS, row=0)
        self.item = self.booking.order_items.get()

    def test_an_item_moves_on_and_is_logged(self):
        """The reason is the status reached, so staff type nothing
        mid-service (4.9)."""
        set_order_item_status(self.item, 'preparing', self.staff)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, OrderItem.Status.PREPARING)
        entry = AuditLogEntry.objects.get()
        self.assertEqual(
            (entry.actor, entry.action_type, entry.related_booking,
             entry.reason),
            (self.staff, AuditLogEntry.Action.ORDER_STATUS_CHANGED,
             self.booking, '1 × Cola: Preparing'),
        )

    def test_a_mistake_can_be_put_back(self):
        set_order_item_status(self.item, 'delivered', self.staff)
        set_order_item_status(self.item, 'ordered', self.staff)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, OrderItem.Status.ORDERED)
        self.assertEqual(AuditLogEntry.objects.count(), 2)

    def test_the_same_status_again_changes_and_logs_nothing(self):
        """A double tap on a tablet isn't a second change."""
        set_order_item_status(self.item, 'ordered', self.staff)
        self.assertFalse(AuditLogEntry.objects.exists())

    def test_an_unknown_status_is_refused(self):
        with self.assertRaises(OrderStatusRefused):
            set_order_item_status(self.item, 'eaten', self.staff)
        self.assertFalse(AuditLogEntry.objects.exists())

    def test_the_booking_is_locked_first(self):
        """So a status change can't slip in while the booking is being
        cancelled, which checks for started food under the same lock
        (4.3)."""
        with CaptureQueriesContext(connection) as queries:
            set_order_item_status(self.item, 'preparing', self.staff)
        locks = [q['sql'] for q in queries.captured_queries
                 if 'FOR UPDATE' in q['sql']]
        self.assertIn('FROM "bookings_booking"', locks[0])
        self.assertIn('FROM "concessions_orderitem"', locks[1])

    def test_items_keep_their_order_when_one_moves_on(self):
        """In the order they were ordered, which is the menu's, so a
        list never jumps under staff as items change (4.3). The database
        only promises an order when the query asks for one, so that's
        checked too: without it this order is luck."""
        self.assertTrue(self.booking.order_items.all().ordered)
        beer = Product.objects.create(name='Craft beer', price_pence=550,
                                      category='drink')
        OrderItem.objects.create(booking=self.booking, product=beer,
                                 quantity=1, unit_price_pence=550,
                                 vat_rate_percent=20)
        set_order_item_status(self.item, 'preparing', self.staff)
        names = ['Cola', 'Craft beer']
        self.assertEqual(
            [i.product.name for i in self.booking.order_items.all()], names
        )
        seats, _ = service_list(self.screening)
        self.assertEqual(
            [i.product.name for i in seats[0].order_items.all()], names
        )

    def test_food_on_a_booking_off_the_list_is_refused(self):
        """Only food on the service list can be served."""
        for status in (Booking.Status.PENDING, Booking.Status.CANCELLED,
                       Booking.Status.REFUNDED):
            with self.subTest(status=status):
                Booking.objects.filter(pk=self.booking.pk).update(
                    status=status
                )
                with self.assertRaises(OrderStatusRefused):
                    set_order_item_status(self.item, 'preparing',
                                          self.staff)
        self.assertFalse(AuditLogEntry.objects.exists())


class StaffSetUp(ServiceListSetUp):
    """The same, with a Front of House member logged in."""

    def setUp(self):
        super().setUp()
        self.url = reverse('concessions_staff:service_list',
                           args=[self.screening.pk])
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(self.staff)


class ServiceListPageTests(StaffSetUp):
    """The service list as staff see it, one screening at a time."""

    def test_the_address_is_under_staff_concessions(self):
        self.assertEqual(self.url, f'/staff/concessions/screenings/'
                                   f'{self.screening.pk}/service/')

    def test_it_needs_serve_orders(self):
        """Checked by permission, never by role (4.9)."""
        self.staff.groups.clear()
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_each_list_shows_who_gets_what(self):
        self.book('RGL-AAAAA', Seat.Area.STALLS, row=0)
        self.book('RGL-BBBBB', Seat.Area.CIRCLE, row=0, fulfilment='bar')
        response = self.client.get(self.url)
        for words in ('Nosferatu', 'Brought to the seats', 'Stalls, row A',
                      'RGL-AAAAA', 'Collect from the bar', 'RGL-BBBBB',
                      '1 × Cola', 'Ordered'):
            with self.subTest(words=words):
                self.assertContains(response, words)
        html = response.content.decode()
        self.assertLess(html.index('RGL-AAAAA'), html.index('RGL-BBBBB'))

    def test_more_bookings_make_no_more_queries(self):
        """The lists are asked for every 20 seconds during a screening,
        so they must not query once per booking (4.33). Both start with
        the session, the user, and their own and their group's
        permissions. The page then reads the screening, its bookings,
        their food with its products, their seats, the list's version
        for the script, the menu's needs-attention count and the venue
        settings for the footer: eleven. The lists alone read the
        version for the ETag, then the same four: nine. Unchanged, they
        stop after the version: five."""
        self.book('RGL-AAAAA', Seat.Area.STALLS, row=0)
        lists_url = reverse('concessions_staff:service_lists',
                            args=[self.screening.pk])
        self.client.get(self.url)
        etag = self.client.get(lists_url)['ETag']
        for more in (False, True):
            if more:
                self.book('RGL-AAAAB', Seat.Area.CIRCLE, row=0,
                          fulfilment='bar')
                self.book('RGL-AAAAC', Seat.Area.STALLS, row=1)
                etag = self.client.get(lists_url)['ETag']
            with self.subTest(more=more):
                with self.assertNumQueries(11):
                    self.client.get(self.url)
                with self.assertNumQueries(9):
                    self.client.get(lists_url)
                with self.assertNumQueries(5):
                    self.client.get(lists_url, HTTP_IF_NONE_MATCH=etag)

    def test_an_empty_list_says_so(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'Nothing to take to the seats.')
        self.assertContains(response, 'Nothing to collect from the bar.')


class ServiceListButtonsTests(StaffSetUp):
    """The Ordered, Preparing and Delivered buttons on each item."""

    def setUp(self):
        super().setUp()
        self.booking = self.book('RGL-AAAAA', Seat.Area.STALLS, row=0)
        self.item = self.booking.order_items.get()
        self.move_url = reverse('concessions_staff:set_item_status',
                                args=[self.screening.pk, self.item.pk])

    def words(self, response):
        """The page as read, since a reference sits in its own span."""
        return unescape(text_of(response.content.decode()))

    def test_each_item_offers_every_status_with_its_own_pressed(self):
        response = self.client.get(self.url)
        for status, pressed in (('ordered', 'true'), ('preparing', 'false'),
                                ('delivered', 'false')):
            with self.subTest(status=status):
                self.assertContains(
                    response, f'name="status" value="{status}" '
                              f'aria-pressed="{pressed}"')
        self.assertContains(response, self.move_url)

    def test_pressing_one_moves_the_item_and_returns_to_it(self):
        response = self.client.post(self.move_url, {'status': 'preparing'})
        self.assertRedirects(response, f'{self.url}#item-{self.item.pk}',
                             fetch_redirect_response=False)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, OrderItem.Status.PREPARING)
        self.assertEqual(AuditLogEntry.objects.get().actor, self.staff)
        page = self.client.get(response.url)
        self.assertIn('1 × Cola for RGL-AAAAA: Preparing.',
                      self.words(page))

    def test_a_refused_change_says_why(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            status=Booking.Status.CANCELLED
        )
        response = self.client.post(self.move_url, {'status': 'preparing'},
                                    follow=True)
        self.assertIn("RGL-AAAAA isn't on the service list any more, so "
                      "its food can't be moved on.", self.words(response))
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, OrderItem.Status.ORDERED)

    def test_it_only_takes_a_post(self):
        self.assertEqual(self.client.get(self.move_url).status_code, 405)

    def test_it_needs_serve_orders(self):
        self.staff.groups.clear()
        response = self.client.post(self.move_url, {'status': 'preparing'})
        self.assertEqual(response.status_code, 403)

    def test_an_item_from_another_screening_is_not_found(self):
        other = Screening.objects.create(
            film=self.screening.film, screen=self.screening.screen,
            layout=self.screening.layout,
            ticket_class=self.screening.ticket_class,
            date_time=self.screening.date_time + timedelta(hours=3),
        )
        url = reverse('concessions_staff:set_item_status',
                      args=[other.pk, self.item.pk])
        response = self.client.post(url, {'status': 'preparing'})
        self.assertEqual(response.status_code, 404)


class ServiceListVersionTests(ServiceListSetUp):
    """What the ETag is built from: one cheap query that changes
    whenever the list would (4.3)."""

    def setUp(self):
        super().setUp()
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.booking = self.book('RGL-AAAAA', Seat.Area.STALLS, row=0)

    def version(self):
        return service_list_version(self.screening.pk)

    def test_it_takes_one_query(self):
        with self.assertNumQueries(1):
            self.version()

    def test_it_stays_the_same_while_nothing_changes(self):
        self.assertEqual(self.version(), self.version())

    def test_a_status_change_changes_it(self):
        before = self.version()
        set_order_item_status(self.booking.order_items.get(), 'preparing',
                              self.staff)
        self.assertNotEqual(self.version(), before)

    def test_a_new_order_changes_it(self):
        before = self.version()
        self.book('RGL-AAAAB', Seat.Area.STALLS, row=1)
        self.assertNotEqual(self.version(), before)

    def test_one_order_arriving_as_another_leaves_changes_it(self):
        """The count alone would stay the same."""
        before = self.version()
        Booking.objects.filter(pk=self.booking.pk).update(
            status=Booking.Status.CANCELLED
        )
        self.book('RGL-AAAAB', Seat.Area.STALLS, row=1)
        self.assertNotEqual(self.version(), before)


class ServiceListRefreshTests(StaffSetUp):
    """The lists on their own, for the page to ask for again (4.3)."""

    def setUp(self):
        super().setUp()
        self.book('RGL-AAAAA', Seat.Area.STALLS, row=0)
        self.lists_url = reverse('concessions_staff:service_lists',
                                 args=[self.screening.pk])

    def test_it_holds_the_lists_without_the_page_around_them(self):
        response = self.client.get(self.lists_url)
        self.assertContains(response, 'Brought to the seats')
        self.assertContains(response, 'RGL-AAAAA')
        self.assertNotContains(response, '<html')
        self.assertNotContains(response, '<h1')

    def test_the_page_says_where_to_ask(self):
        response = self.client.get(self.url)
        self.assertContains(response, f'data-service-lists="'
                                      f'{self.lists_url}"')

    def test_the_page_starts_the_script_at_its_own_version(self):
        """So the first ask after loading is answered not modified."""
        response = self.client.get(self.url)
        version = service_list_version(self.screening.pk)
        self.assertContains(response, f'data-service-version="{version}"')
        self.assertContains(response, 'js/service-list.js')

    def test_without_javascript_the_list_can_be_refreshed_by_hand(self):
        """No timed reload, which WCAG 2.2.1 rules out (F41)."""
        response = self.client.get(self.url)
        self.assertContains(response, f'<a href="{self.url}">Refresh the '
                                      f'list</a>', html=True)
        self.assertNotContains(response, 'http-equiv="refresh"')

    def test_it_is_checked_every_time_and_never_shared(self):
        response = self.client.get(self.lists_url)
        self.assertIn('no-cache', response['Cache-Control'])
        self.assertIn('private', response['Cache-Control'])

    def test_nothing_changed_is_answered_not_modified(self):
        etag = self.client.get(self.lists_url)['ETag']
        response = self.client.get(self.lists_url, HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(response.status_code, 304)

    def test_a_change_sends_the_lists_again(self):
        etag = self.client.get(self.lists_url)['ETag']
        self.client.post(
            reverse('concessions_staff:set_item_status',
                    args=[self.screening.pk,
                          OrderItem.objects.get().pk]),
            {'status': 'delivered'},
        )
        response = self.client.get(self.lists_url, HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Delivered')

    def test_it_needs_serve_orders(self):
        self.staff.groups.clear()
        self.assertEqual(self.client.get(self.lists_url).status_code, 403)
