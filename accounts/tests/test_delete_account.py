from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking, OutboundEmail, SeatHold
from bookings.tests.test_holds import make_screening
from screenings.models import TicketType

User = get_user_model()


class DeleteAccountTests(TestCase):
    """A customer deletes their account. It can't log in again, and the
    bookings stay for the venue's records with no customer attached
    (journey 7, "Delete my account"; architecture 4.21, 4.30)."""

    url = '/account/delete/'

    def setUp(self):
        screening, (seat, _) = make_screening()
        self.customer = User.objects.create_user('jo@example.com',
                                                 'a-long-pw-1')
        self.booking = Booking.objects.create(
            screening=screening, user=self.customer,
            status=Booking.Status.PAID, amount_charged_pence=950,
        )
        SeatHold.objects.create(
            screening=screening, seat=seat, user=self.customer,
            ticket_type=TicketType.objects.get(name='Adult'),
            expires_at=timezone.now() + timezone.timedelta(minutes=5),
        )
        for recipient in ('jo@example.com', 'sam@example.com'):
            OutboundEmail.objects.create(
                kind=OutboundEmail.Kind.REMINDER, recipient=recipient,
                subject='Tomorrow', text_body='See you there',
            )
        self.client.force_login(self.customer)

    def delete(self, password='a-long-pw-1'):
        return self.client.post(self.url, {'password': password},
                                follow=True)

    def test_the_address(self):
        self.assertEqual(reverse('accounts:delete_account'), self.url)

    def test_it_needs_a_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_the_page_says_what_happens_first(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'Your bookings stay')
        self.assertContains(response, 'Delete my account</button>')

    def test_the_wrong_password_deletes_nothing(self):
        response = self.delete(password='not-it')
        self.assertContains(response, 'That password is wrong.')
        self.assertTrue(User.objects.filter(pk=self.customer.pk).exists())

    def test_deleting_removes_the_account_and_signs_out(self):
        response = self.delete()
        self.assertRedirects(response, reverse('screenings:screening_list'))
        self.assertContains(response, 'Your account is deleted.')
        self.assertFalse(User.objects.filter(email='jo@example.com').exists())
        self.assertFalse(response.wsgi_request.user.is_authenticated)
        self.assertFalse(self.client.login(username='jo@example.com',
                                           password='a-long-pw-1'))

    def test_the_bookings_stay_with_no_customer(self):
        self.delete()
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.user)
        self.assertEqual(self.booking.amount_charged_pence, 950)

    def test_held_seats_and_the_emails_sent_to_it_go_too(self):
        self.delete()
        self.assertFalse(SeatHold.objects.exists())
        self.assertEqual(
            list(OutboundEmail.objects.values_list('recipient', flat=True)),
            ['sam@example.com'],
        )

    def test_a_staff_account_is_refused(self):
        staff = User.objects.create_user('staff@example.com', 'a-long-pw-1',
                                         is_staff=True)
        self.client.force_login(staff)
        response = self.client.post(self.url, {'password': 'a-long-pw-1'})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(User.objects.filter(pk=staff.pk).exists())
        self.assertEqual(self.client.get(reverse('staff:home')).status_code,
                         200)
