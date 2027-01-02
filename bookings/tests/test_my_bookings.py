from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking, Refund
from bookings.services import confirm_booking, start_booking
from bookings.tests.test_views import make_future_screening, text_of
from concessions.models import OrderItem, Product
from membership.models import Voucher
from screenings.models import Screening, ScreeningPrice, Seat, TicketType


class MyBookingsTests(TestCase):
    """Every booking a customer has made, with its status (journey 7,
    "List" and "Detail")."""

    url = reverse('bookings:booking_list')

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            'customer@example.com', 'a-long-pw-1'
        )
        self.client.force_login(self.user)
        self.adult = TicketType.objects.get(name='Adult')
        self.upcoming = make_future_screening()
        self.past = Screening.objects.create(
            film=self.upcoming.film, screen=self.upcoming.screen,
            layout=self.upcoming.layout,
            ticket_class=self.upcoming.ticket_class,
            date_time=timezone.now() - timedelta(days=7),
        )

    def test_it_links_to_the_data_download_and_deleting_the_account(self):
        """With or without a booking (journey 7, "Download my data" and
        "Delete my account")."""
        response = self.client.get(self.url)
        for name in ('accounts:my_data', 'accounts:delete_account'):
            with self.subTest(name=name):
                self.assertContains(response, f'href="{reverse(name)}"')

    def test_staff_arent_offered_deletion(self):
        """It refuses a staff account (4.30)."""
        self.user.is_staff = True
        self.user.save()
        response = self.client.get(self.url)
        self.assertContains(response, reverse('accounts:my_data'))
        self.assertNotContains(response, reverse('accounts:delete_account'))

    def book(self, screening, number=1, user=None, paid=True):
        seat = Seat.objects.create(
            screen=screening.screen, layout=screening.layout,
            area=Seat.Area.STALLS, number=number, row_index=0,
            column_index=number,
        )
        ScreeningPrice.objects.get_or_create(
            screening=screening, ticket_type=self.adult,
            defaults={'price_pence': 950},
        )
        booking = start_booking(screening, [(seat, self.adult)], 0, 'a',
                                user=user or self.user)
        if paid:
            booking.amount_charged_pence = 950
            booking.save()
            confirm_booking(booking)
        return booking

    def words(self):
        """What the page says, without its tags."""
        html = self.client.get(self.url).content.decode()
        return ' '.join(text_of(html).split())

    def test_the_address_is_under_account(self):
        self.assertEqual(self.url, '/account/bookings/')

    def test_a_visitor_is_asked_to_log_in(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.assertRedirects(response, f"{reverse('accounts:login')}"
                                       f"?next={self.url}")

    def test_each_booking_shows_what_was_bought_and_paid(self):
        booking = self.book(self.upcoming)
        for words in ('Nosferatu', 'Screen 1', 'Stalls, seat 1, Adult £9.50',
                      f'Reference {booking.reference}', 'Total paid £9.50',
                      'Confirmed'):
            with self.subTest(words=words):
                self.assertIn(words, self.words())

    def test_only_a_booking_still_to_come_stands_out(self):
        self.book(self.upcoming, number=1)
        self.assertNotContains(self.client.get(self.url), 'data-quiet')
        self.book(self.past, number=2)
        self.assertContains(self.client.get(self.url), 'data-quiet', count=1)
        Booking.objects.update(status=Booking.Status.CANCELLED)
        self.assertContains(self.client.get(self.url), 'data-quiet', count=2)

    def test_upcoming_and_past_are_shown_apart(self):
        soon = self.book(self.upcoming, number=1)
        before = self.book(self.past, number=2)
        html = self.client.get(self.url).content.decode()
        self.assertLess(html.index('>Upcoming<'), html.index(soon.reference))
        self.assertLess(html.index(soon.reference), html.index('>Past<'))
        self.assertLess(html.index('>Past<'), html.index(before.reference))

    def test_each_section_has_the_section_rule(self):
        """As the days on What's on do."""
        self.book(self.upcoming, number=1)
        self.book(self.past, number=2)
        response = self.client.get(self.url)
        for heading in ('Upcoming', 'Past', 'Your account'):
            with self.subTest(heading=heading):
                self.assertContains(
                    response,
                    '<div class="heading-rule" data-variant="section">'
                    f'<h2>{heading}</h2>'
                    '<span class="heading-rule__line" aria-hidden="true">'
                    '</span></div>',
                    html=True,
                )

    def test_a_cancelled_booking_still_shows_with_its_status(self):
        """Brief decision 6: shown as cancelled, not hidden."""
        booking = self.book(self.upcoming)
        booking.status = Booking.Status.CANCELLED
        booking.save()
        response = self.client.get(self.url)
        self.assertContains(response, booking.reference)
        self.assertContains(response, 'Cancelled')

    def test_a_refunded_booking_says_what_comes_back(self):
        booking = self.book(self.upcoming)
        booking.status = Booking.Status.REFUNDED
        booking.stripe_payment_intent_id = 'pi_paid'
        booking.save()
        Refund.objects.create(booking=booking, amount_pence=950,
                              stripe_payment_intent_id='pi_paid',
                              reason='Refunded', created_by=self.user)
        self.assertIn('Total refunded £9.50', self.words())
        self.assertNotIn('Total paid', self.words())

    def test_an_upcoming_booking_offers_a_cancellation(self):
        """Journey 7, wireframe 17."""
        booking = self.book(self.upcoming)
        self.assertContains(self.client.get(self.url), reverse(
            'bookings:cancellation_request', args=[booking.reference]
        ))

    def test_a_past_or_requested_booking_doesnt(self):
        """Journey 7, "Past or cancelled"."""
        past = self.book(self.past, number=1)
        asked = self.book(self.upcoming, number=2)
        asked.status = Booking.Status.CANCELLATION_REQUESTED
        asked.save()
        html = self.client.get(self.url).content.decode()
        self.assertNotIn('Request a cancellation', html)
        self.assertIn('Cancellation requested', html)
        self.assertNotIn(f'{past.reference}/cancel/', html)

    def test_a_cancelled_booking_shows_its_voucher(self):
        """Wireframe 19, "Cancellation approved"."""
        booking = self.book(self.upcoming)
        booking.status = Booking.Status.CANCELLED
        booking.save()
        voucher = Voucher.objects.create(
            initial_value_pence=950, remaining_value_pence=950,
            source=Voucher.Source.BOOKING_CANCELLED, source_booking=booking,
        )
        response = self.client.get(self.url)
        self.assertIn(f'Voucher {voucher.code}', self.words())
        self.assertContains(response, '£9.50')
        self.assertContains(response, 'valid until')

    def test_a_booking_shows_its_food_and_how_its_handed_over(self):
        booking = self.book(self.upcoming)
        cola = Product.objects.create(name='Cola', price_pence=300,
                                      category='drink')
        OrderItem.objects.create(booking=booking, product=cola, quantity=2,
                                 unit_price_pence=300, vat_rate_percent=20)
        Booking.objects.filter(pk=booking.pk).update(food_fulfilment='bar')
        words = self.words()
        self.assertIn('Food and drink, collect from the bar', words)
        self.assertIn('2 × Cola £6.00', words)

    def test_an_unpaid_booking_isnt_listed(self):
        booking = self.book(self.upcoming, paid=False)
        self.assertNotContains(self.client.get(self.url), booking.reference)

    def test_someone_elses_booking_isnt_listed(self):
        other = get_user_model().objects.create_user(
            'other@example.com', 'a-long-pw-1'
        )
        booking = self.book(self.upcoming, user=other)
        self.assertNotContains(self.client.get(self.url), booking.reference)

    def test_with_no_bookings_it_says_so(self):
        response = self.client.get(self.url)
        self.assertContains(response, "You haven't booked anything yet")

    def test_more_bookings_make_no_more_queries(self):
        """A fixed number of queries, however many bookings (4.33). The
        food and its products take one between them, the tickets'
        refunds one (the food's would be one more, with food on a
        booking), the bookings' refunds and cancellations one each, for
        the total refunded and a cancelled screening's choice, and the
        profile and its tier one more."""
        self.book(self.upcoming, number=1)
        self.client.get(self.url)
        with self.assertNumQueries(11):
            self.client.get(self.url)
        self.book(self.upcoming, number=2)
        self.book(self.past, number=3)
        with self.assertNumQueries(11):
            self.client.get(self.url)
