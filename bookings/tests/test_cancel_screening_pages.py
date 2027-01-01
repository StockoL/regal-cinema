from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking, Cancellation, OutboundEmail
from bookings.screening_cancellation import choose_refund, choose_voucher
from bookings.tests.test_cancel_screening import ScreeningWithBookings
from bookings.tests.test_views import text_of


class CancelScreeningPageTests(ScreeningWithBookings):
    """A Manager cancels a screening from its guest list, with a reason
    (journey 16; architecture 4.11)."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)
        self.url = reverse('bookings_staff:cancel_screening',
                           args=[self.screening.pk])
        self.guests = reverse('bookings_staff:guest_list',
                              args=[self.screening.pk])

    def test_the_guest_list_links_to_it(self):
        self.assertContains(self.client.get(self.guests),
                            f'href="{self.url}"')

    def test_front_of_house_cant_cancel_a_screening(self):
        staff = get_user_model().objects.create_user(
            'foh@example.com', 'a-long-pw-1', is_staff=True)
        staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(staff)
        self.assertNotContains(self.client.get(self.guests),
                               f'href="{self.url}"')
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.post(self.url, {'reason': 'Fault'})
        self.screening.refresh_from_db()
        self.assertFalse(self.screening.is_cancelled)

    def test_it_says_what_will_happen_before_anything_does(self):
        self.paid(self.seats[0], 'a@example.com')
        self.paid(self.seats[1], 'b@example.com',
                  payment_method=Booking.PaymentMethod.CARD_IN_PERSON,
                  stripe_payment_intent_id='')
        text = text_of(self.client.get(self.url).content.decode())
        self.assertIn('2 bookings will be cancelled', text)
        self.assertIn('1 was paid at the box office', text)
        self.assertContains(self.client.get(self.url), 'name="reason"')
        self.screening.refresh_from_db()
        self.assertFalse(self.screening.is_cancelled)

    def test_cancelling_it_cancels_the_bookings(self):
        booking = self.paid(self.seats[0], 'a@example.com')
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url,
                                        {'reason': 'Projector fault'})
        self.screening.refresh_from_db()
        self.assertTrue(self.screening.is_cancelled)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertRedirects(response, reverse(
            'bookings_staff:screening_cancelled', args=[self.screening.pk]))

    def test_the_email_links_back_to_this_site(self):
        booking = self.paid(self.seats[0], 'a@example.com')
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url, {'reason': 'Projector fault'})
        link = 'http://testserver' + reverse(
            'bookings:screening_cancelled_choice', args=[booking.reference])
        self.assertIn(link, OutboundEmail.objects.get().text_body)

    def test_a_reason_is_needed(self):
        response = self.client.post(self.url, {'reason': ' '})
        self.assertContains(response, 'Say why, so the log explains it '
                                      'later.')
        self.assertContains(response, 'aria-invalid="true"')
        self.screening.refresh_from_db()
        self.assertFalse(self.screening.is_cancelled)

    def test_a_screening_that_has_started_cant_be_cancelled(self):
        self.screening.date_time = timezone.now() - timedelta(minutes=5)
        self.screening.save()
        self.assertNotContains(self.client.get(self.guests),
                               f'href="{self.url}"')
        response = self.client.get(self.url)
        self.assertContains(response, 'has started')
        self.assertNotContains(response, 'name="reason"')
        self.client.post(self.url, {'reason': 'Fault'})
        self.screening.refresh_from_db()
        self.assertFalse(self.screening.is_cancelled)


class CancelledScreeningSummaryTests(ScreeningWithBookings):
    """After a screening is cancelled, staff see what happened to each
    booking and what is left for them to do (journey 16; 4.11)."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff)
        self.url = reverse('bookings_staff:screening_cancelled',
                           args=[self.screening.pk])

    def choice(self, booking):
        return Cancellation.objects.get(booking=booking)

    def page(self):
        return text_of(self.client.get(self.url).content.decode())

    def test_the_guest_list_links_to_it_once_cancelled(self):
        self.cancel()
        guests = self.client.get(reverse('bookings_staff:guest_list',
                                         args=[self.screening.pk]))
        self.assertContains(guests, f'href="{self.url}"')
        self.assertNotContains(guests, reverse(
            'bookings_staff:cancel_screening', args=[self.screening.pk]))

    def test_a_screening_still_on_has_no_summary(self):
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_front_of_house_cant_see_it(self):
        self.cancel()
        staff = get_user_model().objects.create_user(
            'foh@example.com', 'a-long-pw-1', is_staff=True)
        staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_a_booking_waiting_for_a_choice_shows_the_refund_date(self):
        booking = self.paid(self.seats[0], 'a@example.com')
        self.cancel()
        deadline = timezone.localtime(
            self.choice(booking).decided_at + timedelta(days=7))
        text = self.page()
        self.assertIn(booking.reference, text)
        self.assertIn('a@example.com', text)
        self.assertIn('Waiting for the customer to choose. Refunded to '
                      f'the card on {deadline.day} {deadline:%B} if they '
                      "don't.", text)

    def test_a_refund_shows_how_it_is_going(self):
        booking = self.paid(self.seats[0], 'a@example.com')
        self.cancel()
        choose_refund(self.choice(booking))
        self.assertIn('£9.50 back to the card (Pending)', self.page())

    def test_a_voucher_shows_its_code(self):
        booking = self.paid(self.seats[0], 'a@example.com')
        self.cancel()
        choose_voucher(self.choice(booking))
        voucher = booking.vouchers_issued.get()
        self.assertIn(f'Voucher {voucher.code} for £9.50', self.page())

    def test_a_box_office_booking_is_left_for_the_terminal(self):
        self.paid(self.seats[0], 'a@example.com',
                  payment_method=Booking.PaymentMethod.CARD_IN_PERSON,
                  stripe_payment_intent_id='')
        self.cancel()
        self.assertIn('Refund £9.50 at the card terminal, unless they '
                      'choose a voucher', self.page())

    def test_a_free_booking_needs_nothing(self):
        self.paid(self.seats[0], 'a@example.com', amount_charged_pence=0)
        self.cancel()
        self.assertIn('Nothing was paid', self.page())

    def test_a_booking_that_failed_can_be_tried_again(self):
        booking = self.paid(self.seats[0], 'a@example.com')
        self.cancel()
        booking.status = Booking.Status.PAID
        booking.save()
        text = self.page()
        self.assertIn("1 booking couldn't be cancelled", text)
        retry = reverse('bookings_staff:cancel_screening',
                        args=[self.screening.pk])
        self.assertContains(self.client.get(self.url), f'href="{retry}"')
        self.screening.refresh_from_db()
        self.screening.date_time = timezone.now() - timedelta(minutes=5)
        self.screening.save()
        self.assertContains(self.client.get(retry), 'name="reason"')

    def test_the_cancel_page_sends_a_finished_screening_here(self):
        self.cancel()
        self.assertRedirects(
            self.client.get(reverse('bookings_staff:cancel_screening',
                                    args=[self.screening.pk])),
            self.url)
