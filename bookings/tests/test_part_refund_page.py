from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking, OutboundEmail, Refund
from bookings.tests.test_part_refunds import PartRefundCase
from bookings.tests.test_views import text_of


class PartRefundPageTests(PartRefundCase):
    """A Manager refunds single tickets or food lines from the guest
    list, with a reason (journey 15, "Part refund"; architecture 4.32)."""

    def setUp(self):
        super().setUp()
        self.cola = self.add_food()
        self.client.force_login(self.staff)
        self.url = reverse('bookings_staff:part_refund',
                           args=[self.booking.reference])
        self.guests = reverse('bookings_staff:guest_list',
                              args=[self.screening.pk])

    def page(self):
        return text_of(self.client.get(self.url).content.decode())

    def post(self, tickets=(), food=(), reason='Seat was broken'):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.url, {
                'tickets': [t.pk for t in tickets],
                'food': [i.pk for i in food], 'reason': reason,
            })

    def test_the_guest_list_links_to_it(self):
        self.assertContains(self.client.get(self.guests),
                            f'href="{self.url}"')

    def test_the_address(self):
        self.assertEqual(self.url,
                         f'/staff/bookings/refund/{self.booking.reference}/')

    def test_the_link_takes_the_link_colour(self):
        """LooseLeaf colours a link with no class, so the class that keeps
        it off a printed list goes on its wrapper."""
        self.assertContains(self.client.get(self.guests),
                            f'<a href="{self.url}" aria-label="Refund part '
                            f'of {self.booking.reference}">Refund part</a>')

    def test_front_of_house_cant_refund(self):
        staff = get_user_model().objects.create_user(
            'foh@example.com', 'a-long-pw-1', is_staff=True)
        staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(staff)
        self.assertNotContains(self.client.get(self.guests),
                               f'href="{self.url}"')
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.post([self.tickets[0]])
        self.assertFalse(Refund.objects.exists())

    def test_it_offers_each_line_at_what_it_sold_for(self):
        text = self.page()
        self.assertIn(f'{self.tickets[0].seat.label}, Adult, £9.50', text)
        self.assertIn('2 × Cola 2, £6.00', text)
        self.assertIn('£25.00 is left to refund', text)

    def test_refunding_a_ticket(self):
        response = self.post([self.tickets[0]])
        self.assertRedirects(response, self.guests,
                             fetch_redirect_response=False)
        refund = Refund.objects.get()
        self.assertEqual((refund.seat_booking, refund.amount_pence,
                          refund.status),
                         (self.tickets[0], 950, Refund.Status.SUCCEEDED))
        self.assertEqual(OutboundEmail.objects.get().kind,
                         OutboundEmail.Kind.REFUND_ISSUED)
        self.assertIn(f'Part of {self.booking.reference} has been refunded.',
                      text_of(self.client.get(self.guests).content.decode()))

    def test_refunding_a_food_line(self):
        self.post(food=[self.cola])
        self.assertEqual(Refund.objects.get().order_item, self.cola)

    def test_a_reason_is_needed(self):
        response = self.post([self.tickets[0]], reason=' ')
        self.assertContains(response, 'Say why, so the log explains it '
                                      'later.')
        self.assertFalse(Refund.objects.exists())

    def test_something_must_be_chosen(self):
        response = self.post()
        self.assertContains(response, 'Choose a ticket or food line to '
                                      'refund.')
        self.assertFalse(Refund.objects.exists())

    def test_a_refunded_line_isnt_offered_again(self):
        self.post([self.tickets[0]])
        response = self.client.get(self.url)
        self.assertNotContains(response, f'value="{self.tickets[0].pk}"')
        self.assertContains(response, f'value="{self.tickets[1].pk}"')
        self.assertIn('£15.50 is left to refund', self.page())

    def test_a_line_refunded_in_another_tab_is_refused(self):
        """The form was open twice; the second send names a ticket that
        has gone, and nothing is refunded."""
        self.post([self.tickets[0]])
        response = self.post([self.tickets[0], self.tickets[1]])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Refund.objects.count(), 1)

    def test_after_the_screening_it_is_goodwill(self):
        self.screening.date_time = timezone.now() - timedelta(hours=3)
        self.screening.save()
        self.assertIn('The screening has happened, so a ticket refunded '
                      'here is goodwill and its seat stays sold.',
                      self.page())
        self.post([self.tickets[0]])
        self.assertEqual(Refund.objects.get().amount_pence, 950)

    def test_a_box_office_booking_is_sent_to_the_terminal(self):
        self.booking.payment_method = Booking.PaymentMethod.CARD_IN_PERSON
        self.booking.stripe_payment_intent_id = ''
        self.booking.save()
        self.assertNotContains(self.client.get(self.guests),
                               f'href="{self.url}"')
        self.assertIn('This booking was paid at the box office, so refund '
                      'it at the card terminal.', self.page())
        self.assertNotContains(self.client.get(self.url), 'name="reason"')
        self.post([self.tickets[0]])
        self.assertFalse(Refund.objects.exists())

    def test_with_nothing_left_it_says_so(self):
        self.post(self.tickets, food=[self.cola])
        self.assertIn('Everything on this booking has been refunded.',
                      self.page())
        self.assertNotContains(self.client.get(self.url), 'name="reason"')
