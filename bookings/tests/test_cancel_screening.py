from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.utils import timezone

from bookings import screening_cancellation
from bookings.models import Booking, Cancellation, SeatBooking, SeatHold
from bookings.screening_cancellation import (
    ScreeningAlreadyStarted,
    cancel_screening,
)
from bookings.services import request_cancellation
from bookings.tests.test_holds import make_screening
from screenings.models import TicketType
from staff.models import AuditLogEntry


class CancelScreeningTests(TestCase):
    """Cancelling a whole screening: every booking cancelled, its seats
    released and one log entry each (journey 16, "Batch" and "One log
    entry each"; architecture 4.11)."""

    def setUp(self):
        self.screening, self.seats = make_screening()
        self.screening.date_time = timezone.now() + timedelta(days=3)
        self.screening.save()
        self.staff = get_user_model().objects.create_user(
            'manager@example.com', 'a-long-pw-1', is_staff=True,
        )
        self.staff.groups.add(Group.objects.get(name='Manager'))
        self.adult = TicketType.objects.get(name='Adult')

    def paid(self, seat, email, **fields):
        customer = get_user_model().objects.create_user(email, 'a-long-pw-1')
        fields = {'status': Booking.Status.PAID, **fields}
        booking = Booking.objects.create(
            screening=self.screening, user=customer,
            amount_charged_pence=950,
            stripe_payment_intent_id=f'pi_{seat.pk}', **fields,
        )
        SeatBooking.objects.create(
            booking=booking, screening=self.screening, seat=seat,
            ticket_type=self.adult, price_pence=950, vat_rate_percent=20,
        )
        return booking

    def cancel(self, reason='Projector fault'):
        return cancel_screening(self.screening, self.staff, reason)

    def test_the_screening_is_marked_cancelled(self):
        self.cancel()
        self.screening.refresh_from_db()
        self.assertTrue(self.screening.is_cancelled)

    def test_every_booking_is_cancelled_with_its_seats_released(self):
        first = self.paid(self.seats[0], 'a@example.com')
        second = self.paid(self.seats[1], 'b@example.com')
        summary = self.cancel()
        self.assertEqual(sorted(b.pk for b in summary.cancelled),
                         sorted([first.pk, second.pk]))
        for booking in (first, second):
            booking.refresh_from_db()
            self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertFalse(SeatBooking.objects.live().exists())

    def test_each_booking_gets_a_cancellation_record(self):
        booking = self.paid(self.seats[0], 'a@example.com')
        self.cancel()
        cancellation = booking.cancellations.get()
        self.assertEqual(
            (cancellation.kind, cancellation.status, cancellation.outcome,
             cancellation.decided_by, cancellation.fee_pence,
             cancellation.reason),
            (Cancellation.Kind.SCREENING_CANCELLED,
             Cancellation.Status.APPROVED, '', self.staff, 0,
             'Projector fault'),
        )

    def test_one_log_entry_for_each_booking_and_one_for_the_screening(self):
        first = self.paid(self.seats[0], 'a@example.com')
        second = self.paid(self.seats[1], 'b@example.com')
        self.cancel()
        entries = AuditLogEntry.objects.filter(
            action_type=AuditLogEntry.Action.SCREENING_CANCELLED)
        self.assertEqual(
            sorted(e.related_booking_id for e in entries
                   if e.related_booking_id),
            sorted([first.pk, second.pk]),
        )
        self.assertEqual(entries.count(), 3)
        for entry in entries:
            self.assertEqual(entry.actor, self.staff)
            self.assertIn('Projector fault', entry.reason)

    def test_a_screening_with_no_bookings_simply_cancels(self):
        """Journey 16, "No bookings"."""
        summary = self.cancel()
        self.assertEqual(summary.cancelled, [])
        self.assertTrue(AuditLogEntry.objects.filter(
            action_type=AuditLogEntry.Action.SCREENING_CANCELLED,
            related_booking=None).exists())

    def test_seats_being_held_are_let_go(self):
        SeatHold.objects.create(
            screening=self.screening, seat=self.seats[0],
            ticket_type=self.adult, session_key='someone',
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        self.cancel()
        self.assertFalse(SeatHold.objects.exists())

    def test_a_waiting_request_is_closed_by_it(self):
        booking = self.paid(self.seats[0], 'a@example.com')
        request = request_cancellation(booking, 'Wrong night')
        self.cancel()
        request.refresh_from_db()
        self.assertEqual(
            (request.status, request.decided_by),
            (Cancellation.Status.APPROVED, self.staff),
        )
        self.assertIn('screening was cancelled', request.decision_note)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CANCELLED)

    def test_running_it_again_only_picks_up_what_is_left(self):
        first = self.paid(self.seats[0], 'a@example.com')
        self.cancel()
        second = self.paid(self.seats[1], 'b@example.com')
        summary = self.cancel()
        self.assertEqual([b.pk for b in summary.cancelled], [second.pk])
        self.assertEqual(first.cancellations.count(), 1)
        self.assertEqual(AuditLogEntry.objects.filter(
            related_booking=None).count(), 1)

    def test_bookings_already_cancelled_or_refunded_are_left_alone(self):
        self.paid(self.seats[0], 'a@example.com',
                  status=Booking.Status.REFUNDED)
        summary = self.cancel()
        self.assertEqual(summary.cancelled, [])
        self.assertFalse(Cancellation.objects.exists())

    def test_one_booking_failing_doesnt_stop_the_rest(self):
        """Each booking is its own transaction (4.11)."""
        first = self.paid(self.seats[0], 'a@example.com')
        second = self.paid(self.seats[1], 'b@example.com')
        original = screening_cancellation.cancel_one_booking

        def fails_for_the_first(booking, *args):
            if booking.pk == first.pk:
                raise RuntimeError('Database hiccup')
            return original(booking, *args)

        with mock.patch.object(screening_cancellation, 'cancel_one_booking',
                               fails_for_the_first):
            summary = self.cancel()
        self.assertEqual([b.pk for b in summary.cancelled], [second.pk])
        self.assertEqual([b.pk for b in summary.failed], [first.pk])
        first.refresh_from_db()
        self.assertEqual(first.status, Booking.Status.PAID)

    def test_a_reason_is_needed(self):
        with self.assertRaises(ValueError):
            self.cancel(reason='  ')
        self.screening.refresh_from_db()
        self.assertFalse(self.screening.is_cancelled)

    def test_a_screening_that_has_started_cant_be_cancelled(self):
        self.screening.date_time = timezone.now() - timedelta(minutes=5)
        self.screening.save()
        with self.assertRaises(ScreeningAlreadyStarted):
            self.cancel()
