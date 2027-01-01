from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking, OutboundEmail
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
        self.assertEqual(response.status_code, 302)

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
