from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from bookings.models import Booking, SeatBooking
from bookings.tests.test_holds import make_screening
from concessions.models import OrderItem, Product
from concessions.services import (OrderStatusRefused, service_list,
                                  set_order_item_status)
from screenings.models import Seat, TicketType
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


class ServiceListPageTests(ServiceListSetUp):
    """The service list as staff see it, one screening at a time."""

    def setUp(self):
        super().setUp()
        self.url = reverse('concessions_staff:service_list',
                           args=[self.screening.pk])
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(self.staff)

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

    def test_an_empty_list_says_so(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'Nothing to take to the seats.')
        self.assertContains(response, 'Nothing to collect from the bar.')
