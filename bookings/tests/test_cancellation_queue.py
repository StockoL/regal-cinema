from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking, Cancellation, Refund
from bookings.services import request_cancellation
from bookings.tests.test_holds import make_screening
from concessions.models import OrderItem, Product
from membership.models import Voucher

User = get_user_model()


class CancellationQueueTests(TestCase):
    """Staff deciding customers' cancellation requests (journey 7;
    architecture 4.22; wireframe 21)."""

    url = reverse('bookings_staff:cancellation_list')

    def setUp(self):
        screening, _ = make_screening()
        screening.date_time = timezone.now() + timedelta(days=3)
        screening.save()
        customer = User.objects.create_user('customer@example.com',
                                            'a-long-pw-1')
        self.booking = Booking.objects.create(
            screening=screening, user=customer, status=Booking.Status.PAID,
            amount_charged_pence=1850,
        )
        self.request = request_cancellation(self.booking, "I'm ill")
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(self.staff)
        self.decline_url = reverse('bookings_staff:cancellation_decline',
                                   args=[self.request.pk])

    def test_the_address_is_under_staff_bookings(self):
        self.assertEqual(self.url, '/staff/bookings/cancellations/')

    def test_a_waiting_request_shows_what_staff_need_to_decide(self):
        response = self.client.get(self.url)
        for words in (self.booking.reference, 'customer@example.com',
                      'Nosferatu', 'ill', 'voucher for £18.50',
                      'Note to customer (needed either way)', 'Decline',
                      'Approve, issue voucher',
                      'class="textarea"'):
            with self.subTest(words=words):
                self.assertContains(response, words)

    def test_declining_returns_the_booking_and_says_so(self):
        response = self.client.post(self.decline_url,
                                    {'note': 'Nearly sold out'}, follow=True)
        self.assertRedirects(response, self.url)
        self.assertContains(response, 'Declined')
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PAID)

    def test_approving_issues_the_voucher_and_says_so(self):
        approve_url = reverse('bookings_staff:cancellation_approve',
                              args=[self.request.pk])
        response = self.client.post(approve_url,
                                    {'note': 'Plenty of time to resell'},
                                    follow=True)
        self.assertRedirects(response, self.url)
        voucher = Voucher.objects.get()
        self.assertContains(response, voucher.code)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.CANCELLED)

    def test_approving_without_a_note_changes_nothing(self):
        approve_url = reverse('bookings_staff:cancellation_approve',
                              args=[self.request.pk])
        response = self.client.post(approve_url, {'note': ''}, follow=True)
        self.assertContains(response, 'Write a note to the customer')
        self.assertFalse(Voucher.objects.exists())

    def test_started_food_without_a_manager_says_who_can_approve(self):
        OrderItem.objects.create(
            booking=self.booking, quantity=1, unit_price_pence=300,
            vat_rate_percent=20, status=OrderItem.Status.PREPARING,
            product=Product.objects.create(name='Cola', price_pence=300,
                                           category='drink'),
        )
        approve_url = reverse('bookings_staff:cancellation_approve',
                              args=[self.request.pk])
        response = self.client.post(approve_url,
                                    {'note': 'Plenty of time to resell'},
                                    follow=True)
        self.assertContains(
            response, 'food already being prepared or delivered, so it '
                      'needs a Manager to approve it with a note about '
                      'the food.')
        self.assertFalse(Voucher.objects.exists())

    def test_a_decided_request_moves_to_recent_decisions(self):
        self.client.post(self.decline_url, {'note': 'Nearly sold out'})
        response = self.client.get(self.url)
        self.assertContains(response, 'Nothing is waiting')
        self.assertContains(response, 'Cancellation declined')
        self.assertContains(response, 'staff@example.com')

    def test_a_reference_stays_on_one_line(self):
        """Waiting or decided, it never breaks at its hyphen."""
        whole = f'<span class="nowrap">{self.booking.reference}</span>'
        with self.subTest('waiting'):
            self.assertContains(self.client.get(self.url), whole)
        self.client.post(self.decline_url, {'note': 'Nearly sold out'})
        with self.subTest('decided'):
            self.assertContains(self.client.get(self.url), whole)

    def test_declining_without_a_note_changes_nothing(self):
        response = self.client.post(self.decline_url, {'note': ''},
                                    follow=True)
        self.assertContains(response, 'Write a note to the customer')
        self.request.refresh_from_db()
        self.assertEqual(self.request.status, Cancellation.Status.REQUESTED)

    def test_staff_without_the_permission_are_refused(self):
        """A permission, never a role (4.9)."""
        self.staff.groups.clear()
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(
            self.client.post(self.decline_url, {'note': 'No'}).status_code,
            403,
        )

    def test_a_visitor_is_sent_to_the_staff_login(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.assertRedirects(response,
                             f"{reverse('staff:login')}?next={self.url}")

    def test_the_staff_home_offers_the_queue(self):
        self.assertContains(self.client.get(reverse('staff:home')),
                            self.url)

    def test_more_requests_make_no_more_queries(self):
        """Twelve: the session, the user, their own and their group's
        permissions, the waiting requests, their seats, their food, their
        refunds and cancellations for what is left to refund, the venue
        settings, the recent decisions and the menu's count of things
        needing attention."""
        self.client.get(self.url)
        with self.assertNumQueries(12):
            self.client.get(self.url)
        other = Booking.objects.create(
            screening=self.booking.screening, user=self.booking.user,
            status=Booking.Status.PAID,
        )
        request_cancellation(other)
        with self.assertNumQueries(12):
            self.client.get(self.url)

    def add_food(self, status):
        OrderItem.objects.create(
            booking=self.booking, quantity=2, unit_price_pence=300,
            vat_rate_percent=20, status=status,
            product=Product.objects.create(name='Cola', price_pence=300,
                                           category='drink'),
        )

    def test_a_requests_food_is_shown_with_its_status(self):
        self.add_food(OrderItem.Status.ORDERED)
        response = self.client.get(self.url)
        self.assertContains(response, '2 × Cola: Ordered')
        self.assertContains(response, 'Approve, issue voucher')
        self.assertNotContains(response, 'name="food_note"')

    def test_started_food_tells_front_of_house_a_manager_is_needed(self):
        self.add_food(OrderItem.Status.PREPARING)
        response = self.client.get(self.url)
        self.assertContains(response, '2 × Cola: Preparing')
        self.assertContains(response, 'The venue has started on the food, '
                                      'so only a Manager can approve this.')
        self.assertNotContains(response, 'Approve, issue voucher')
        self.assertContains(response, 'Decline')

    def test_started_food_gives_a_manager_the_food_note(self):
        self.staff.groups.set([Group.objects.get(name='Manager')])
        self.add_food(OrderItem.Status.DELIVERED)
        response = self.client.get(self.url)
        self.assertContains(response, 'Note about the food (for staff '
                                      'only, needed to approve)')
        self.assertContains(response, 'name="food_note"')
        approve_url = reverse('bookings_staff:cancellation_approve',
                              args=[self.request.pk])
        self.client.post(approve_url, {'note': 'Plenty of time to resell',
                                       'food_note': 'Drunk already'})
        self.assertTrue(Voucher.objects.exists())


class RefundFromQueueTests(TestCase):
    """A Manager refunding a request to the card from the queue, the
    exception in 4.22 (journey 15, "Card refund"; wireframe 21)."""

    url = CancellationQueueTests.url

    def setUp(self):
        CancellationQueueTests.setUp(self)
        Booking.objects.filter(pk=self.booking.pk).update(
            stripe_payment_intent_id='pi_card',
        )
        self.staff.groups.set([Group.objects.get(name='Manager')])
        self.refund_url = reverse('bookings_staff:cancellation_refund',
                                  args=[self.request.pk])

    def refund(self, note='Moving away'):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.refund_url, {'note': note},
                                    follow=True)

    def test_a_manager_is_offered_a_refund_to_the_card(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'Refund £18.50 to card')
        self.assertContains(response, f'formaction="{self.refund_url}"')

    def test_front_of_house_isnt_offered_it(self):
        self.staff.groups.set([Group.objects.get(name='FrontOfHouse')])
        response = self.client.get(self.url)
        self.assertNotContains(response, 'to card')
        self.assertNotContains(response, 'If refunded')

    def test_the_manager_sees_where_the_money_would_go(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'If refunded: £18.50 back to the '
                                      'card, with no fee,')

    def test_a_voucher_share_is_shown_going_back_on_the_voucher(self):
        """Without it, the button's card amount reads as everything
        the customer gets back."""
        Booking.objects.filter(pk=self.booking.pk).update(
            amount_charged_pence=1000, voucher_applied_pence=850,
        )
        response = self.client.get(self.url)
        self.assertContains(response, 'If refunded: £10.00 back to the '
                                      'card and £8.50 back on their '
                                      'voucher, with no fee,')

    def test_refunding_says_what_went_back(self):
        response = self.refund()
        self.assertRedirects(response, self.url)
        self.assertContains(
            response, f'Refunded <span class="nowrap">'
                      f'{self.booking.reference}</span>: £18.50 goes back '
                      f'to the card.')
        self.assertEqual(Refund.objects.get().amount_pence, 1850)

    def test_refunding_without_a_reason_changes_nothing(self):
        response = self.refund(note='')
        self.assertContains(response, 'Write a note to the customer')
        self.assertFalse(Refund.objects.exists())

    def test_a_payment_the_site_cant_refund_says_so(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            payment_method=Booking.PaymentMethod.CARD_IN_PERSON,
        )
        response = self.refund()
        self.assertContains(
            response, "wasn&#x27;t paid by card online, so refund it at "
                      "the venue&#x27;s card terminal or issue a voucher.")
        self.request.refresh_from_db()
        self.assertEqual(self.request.status, Cancellation.Status.REQUESTED)

    def test_front_of_house_cant_refund(self):
        """A permission, never a role (4.9)."""
        self.staff.groups.set([Group.objects.get(name='FrontOfHouse')])
        self.assertEqual(
            self.client.post(self.refund_url, {'note': 'No'}).status_code,
            403,
        )
        self.assertFalse(Refund.objects.exists())
