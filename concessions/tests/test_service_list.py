from django.test import TestCase

from bookings.models import Booking, SeatBooking
from bookings.tests.test_holds import make_screening
from concessions.models import OrderItem, Product
from concessions.services import service_list
from screenings.models import Seat, TicketType


class ServiceListTests(TestCase):
    """What staff work from at one screening (journey 3, "Service list";
    architecture 4.3): seat deliveries in the order staff walk the room,
    and bar collections by booking reference."""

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
