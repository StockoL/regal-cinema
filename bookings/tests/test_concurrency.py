import threading
import time
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import IntegrityError, connection, transaction
from django.db.models import Sum
from django.test import TransactionTestCase
from django.utils import timezone

from bookings.models import Booking, Refund, SeatBooking, SeatHold
from bookings.part_refunds import PartRefundNotAllowed, refund_part
from bookings.services import SeatsUnavailable, hold_seats
from bookings.tests.test_holds import make_screening
from payments.fake import FakeProvider
from screenings.models import TicketType


class ConcurrentHoldTests(TransactionTestCase):
    """The double-booking spike (build plan, before any seat code). Two
    customers try to hold the same seat at the same instant, each on its
    own database connection, so the only thing that can stop both
    succeeding is the database. This is why the project never runs on
    SQLite (development log, 24 October).

    A TransactionTestCase, because each thread must see the other's
    committed rows. serialized_rollback puts back the ticket types the
    migrations seeded, which the flush afterwards would otherwise wipe.
    """

    serialized_rollback = True

    def test_only_one_of_two_simultaneous_holds_succeeds(self):
        screening, (seat, _) = make_screening()
        adult = TicketType.objects.get(name='Adult')
        start = threading.Barrier(2)
        results = []

        def try_to_hold(session_key):
            try:
                start.wait()
                with transaction.atomic():
                    SeatHold.objects.create(
                        screening=screening, seat=seat, ticket_type=adult,
                        session_key=session_key,
                        expires_at=timezone.now() + timedelta(minutes=10),
                    )
                results.append('held')
            except IntegrityError:
                results.append('refused')
            finally:
                connection.close()

        threads = [
            threading.Thread(target=try_to_hold, args=(key,))
            for key in ('session-a', 'session-b')
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertCountEqual(results, ['held', 'refused'])
        self.assertEqual(SeatHold.objects.count(), 1)

    def test_hold_seats_names_a_seat_lost_after_its_check(self):
        """Forces the race inside hold_seats: the other customer's hold
        isn't committed when the check runs, so the check passes, and
        the insert then waits on the database and loses. The customer
        is told which seat went and nothing of theirs is held."""
        screening, (seat_1, seat_2) = make_screening()
        adult = TicketType.objects.get(name='Adult')
        inserted = threading.Event()
        outcome = {}

        def other_customer_holds_seat_2():
            try:
                with transaction.atomic():
                    SeatHold.objects.create(
                        screening=screening, seat=seat_2, ticket_type=adult,
                        session_key='session-b',
                        expires_at=timezone.now() + timedelta(minutes=10),
                    )
                    inserted.set()
                    # Still uncommitted while this customer checks.
                    time.sleep(1)
            finally:
                connection.close()

        def this_customer_holds_both():
            try:
                inserted.wait(timeout=10)
                hold_seats(screening, [(seat_1, adult), (seat_2, adult)],
                           'session-a')
                outcome['result'] = 'held'
            except SeatsUnavailable as error:
                outcome['result'] = error.seats
            finally:
                connection.close()

        threads = [threading.Thread(target=other_customer_holds_seat_2),
                   threading.Thread(target=this_customer_holds_both)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual(outcome['result'], [seat_2])
        self.assertEqual(
            list(SeatHold.objects.values_list('session_key', flat=True)),
            ['session-b'],
        )


class ConcurrentPartRefundTests(TransactionTestCase):
    """Two Managers refund from the same booking at the same instant,
    each on their own connection (4.32). The booking's row lock makes
    the second wait for the first and then see what it refunded."""

    serialized_rollback = True

    def setUp(self):
        FakeProvider.reset()
        screening, seats = make_screening()
        screening.date_time = timezone.now() + timedelta(days=3)
        screening.save()
        self.staff = get_user_model().objects.create_user(
            'manager@example.com', 'a-long-pw-1', is_staff=True)
        self.staff.groups.add(Group.objects.get(name='Manager'))
        self.booking = Booking.objects.create(
            screening=screening, status=Booking.Status.PAID,
            amount_charged_pence=1900, stripe_payment_intent_id='pi_paid')
        adult = TicketType.objects.get(name='Adult')
        self.tickets = [
            SeatBooking.objects.create(
                booking=self.booking, screening=screening, seat=seat,
                ticket_type=adult, price_pence=950, vat_rate_percent=20)
            for seat in seats
        ]

    def refund_at_once(self, *choices):
        start = threading.Barrier(len(choices))
        results = []

        def try_to_refund(tickets):
            try:
                start.wait()
                refund_part(self.booking, self.staff, 'Seat was broken',
                            tickets=tickets)
                results.append('refunded')
            except PartRefundNotAllowed:
                results.append('refused')
            finally:
                connection.close()

        threads = [threading.Thread(target=try_to_refund, args=(tickets,))
                   for tickets in choices]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        return results

    def test_the_same_ticket_is_refunded_once(self):
        ticket = self.tickets[0]
        results = self.refund_at_once([ticket], [ticket])
        self.assertCountEqual(results, ['refunded', 'refused'])
        self.assertEqual(Refund.objects.count(), 1)
        self.assertEqual(list(FakeProvider.refunds.values()), [
            {'payment_intent_id': 'pi_paid', 'amount_pence': 950}])

    def test_the_last_two_tickets_at_once_refund_the_booking(self):
        """Each sees the other's refund, so whichever goes second knows
        nothing is left and marks the booking refunded."""
        results = self.refund_at_once([self.tickets[0]], [self.tickets[1]])
        self.assertEqual(results, ['refunded', 'refunded'])
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.REFUNDED)
        self.assertEqual(Refund.objects.aggregate(Sum('amount_pence')),
                         {'amount_pence__sum': 1900})
