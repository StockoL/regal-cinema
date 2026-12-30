from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking
from bookings.services import (
    apply_membership, basket_lines, basket_total, confirm_booking,
    free_tickets_left, settle_payment, start_booking, start_payment,
)
from bookings.tests.test_holds import make_screening
from bookings.tests import test_views
from concessions.models import OrderItem, Product
from membership.models import (MEMBERSHIP_LENGTH, MembershipPurchase,
                               MembershipTier)
from payments.fake import FakeProvider
from screenings.models import ScreeningPrice, Seat

User = get_user_model()


class BookingSnapshotTests(TestCase):
    """A booking keeps the tier and discount rates it was bought with,
    so changing a tier later never changes an old booking (4.2)."""

    def setUp(self):
        self.screening, _ = make_screening()
        self.tier = MembershipTier.objects.create(
            name='Premium Friend', annual_fee_pence=6000,
            ticket_discount_percent=10, food_drink_discount_percent=10)

    def test_a_booking_starts_with_no_tier_and_no_discount(self):
        booking = Booking.objects.create(screening=self.screening)
        self.assertIsNone(booking.membership_tier_at_booking)
        self.assertEqual(booking.ticket_discount_percent, 0)
        self.assertEqual(booking.food_drink_discount_percent, 0)

    def test_a_booking_starts_without_a_free_ticket(self):
        booking = Booking.objects.create(screening=self.screening)
        self.assertFalse(booking.free_ticket_used)

    def test_the_rates_stay_when_the_tier_changes(self):
        booking = Booking.objects.create(
            screening=self.screening, membership_tier_at_booking=self.tier,
            ticket_discount_percent=10, food_drink_discount_percent=10)
        self.tier.ticket_discount_percent = 20
        self.tier.save()
        booking.refresh_from_db()
        self.assertEqual(booking.ticket_discount_percent, 10)

    def test_a_tier_deleted_leaves_the_rates(self):
        """SET_NULL (4.21): the rates already say what mattered."""
        booking = Booking.objects.create(
            screening=self.screening, membership_tier_at_booking=self.tier,
            ticket_discount_percent=10)
        self.tier.delete()
        booking.refresh_from_db()
        self.assertIsNone(booking.membership_tier_at_booking)
        self.assertEqual(booking.ticket_discount_percent, 10)

    def test_a_discount_cant_be_over_100_percent(self):
        for field in ('ticket_discount_percent',
                      'food_drink_discount_percent'):
            with self.subTest(field=field), self.assertRaises(IntegrityError):
                with transaction.atomic():
                    Booking.objects.create(screening=self.screening,
                                           **{field: 101})


class MemberPricingTests(TestCase):
    """A member's discount comes off each ticket and each food item on
    its own, rounded to the nearest penny with halves up, and the price
    charged is the price shown (architecture 4.10, 4.4)."""

    def setUp(self):
        FakeProvider.reset()
        page = test_views.TicketTypesTests('setUp')
        page.client = self.client
        page.setUp()
        # 905p at 10% is 90.5p off, which rounds up to 91p.
        ScreeningPrice.objects.filter(screening=page.screening).update(
            price_pence=905)
        page.submit(first='Adult', second='Adult')
        self.booking = Booking.objects.get()
        self.user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        self.booking.user = self.user
        self.booking.save()
        self.client.force_login(self.user)
        self.tier = MembershipTier.objects.create(
            name='Premium Friend', annual_fee_pence=6000,
            ticket_discount_percent=10, food_drink_discount_percent=20)
        profile = self.user.profile
        profile.membership_tier = self.tier
        profile.membership_expires_at = timezone.now() + timedelta(days=99)
        profile.save()
        self.cola = Product.objects.create(
            name='Cola', price_pence=325, category=Product.Category.DRINK)
        OrderItem.objects.create(
            booking=self.booking, product=self.cola, quantity=2,
            unit_price_pence=325, vat_rate_percent=20)
        self.checkout = reverse('bookings:booking_checkout',
                                args=[self.booking.reference])

    def holds(self):
        return list(self.booking.holds.select_related('ticket_type'))

    def test_the_booking_takes_the_current_tier_and_rates(self):
        apply_membership(self.booking)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.membership_tier_at_booking, self.tier)
        self.assertEqual(self.booking.ticket_discount_percent, 10)
        self.assertEqual(self.booking.food_drink_discount_percent, 20)

    def test_a_lapsed_member_pays_full_price(self):
        apply_membership(self.booking)
        profile = self.user.profile
        profile.membership_expires_at = timezone.now() - timedelta(days=1)
        profile.save()
        apply_membership(self.booking)
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.membership_tier_at_booking)
        self.assertEqual(self.booking.ticket_discount_percent, 0)
        self.assertEqual(basket_total(self.booking, self.holds()), 2460)

    def test_each_ticket_and_item_is_discounted_on_its_own(self):
        """Per ticket, 905p less 91p is 814p, so two are 1,628p, where
        10% of the 1,810p total would give 1,629p. Each 325p cola less
        65p is 260p."""
        apply_membership(self.booking)
        self.booking.refresh_from_db()
        self.assertEqual([price for _, price in
                          basket_lines(self.booking, self.holds())],
                         [814, 814])
        self.assertEqual(basket_total(self.booking, self.holds()),
                         1628 + 520)

    def test_check_your_order_shows_the_discounted_prices(self):
        page = self.client.get(self.checkout)
        self.assertContains(page, '£21.48')
        self.assertContains(page, '£8.14')
        self.assertContains(page, '£5.20')
        self.assertContains(page, 'your Premium Friend discount')

    def test_the_card_is_charged_the_discounted_total(self):
        self.client.post(reverse('bookings:booking_pay',
                                 args=[self.booking.reference]))
        asked, = FakeProvider.sessions.values()
        self.assertEqual(asked['session'].amount_pence, 2148)

    def test_sold_seats_keep_the_price_paid(self):
        apply_membership(self.booking)
        confirm_booking(self.booking)
        self.assertEqual(
            sorted(self.booking.seats.values_list('price_pence', flat=True)),
            [814, 814])


class FreeTicketTests(TestCase):
    """A tier's free tickets each membership year: one goes on the
    cheapest ticket that isn't a companion's, it counts once paid, and
    it comes back if the booking is cancelled (architecture 4.4)."""

    def setUp(self):
        FakeProvider.reset()
        self.page = test_views.TicketTypesTests('setUp')
        self.page.client = self.client
        self.page.setUp()
        self.screening = self.page.screening
        self.user = User.objects.create_user('jo@example.com', 'a-long-pw-1')
        self.client.force_login(self.user)
        self.tier = MembershipTier.objects.create(
            name='Premium Friend', annual_fee_pence=6000,
            ticket_discount_percent=10, free_tickets_per_year=2)
        now = timezone.now()
        self.year_start = now - timedelta(days=10)
        purchase = MembershipPurchase.objects.create(
            user=self.user, tier=self.tier, amount_paid_pence=6000,
            status=MembershipPurchase.Status.PAID,
            purchased_at=self.year_start,
            expires_at=self.year_start + MEMBERSHIP_LENGTH)
        profile = self.user.profile
        profile.membership_tier = self.tier
        profile.membership_expires_at = purchase.expires_at
        profile.save()

    def book(self, first='Adult', second='Child'):
        self.page.submit(first=first, second=second)
        booking = Booking.objects.filter(
            status=Booking.Status.PENDING).latest('pk')
        return apply_membership(booking)

    def used_one(self, status=Booking.Status.PAID, days_ago=1):
        Booking.objects.create(
            screening=self.screening, user=self.user, status=status,
            free_ticket_used=True,
            paid_at=timezone.now() - timedelta(days=days_ago))

    def book_in_another_tab(self):
        """The same member's second checkout, for an Adult and a Child
        on two other seats."""
        seat = self.page.seats[0]
        others = [Seat.objects.create(
            screen=seat.screen, layout=seat.layout, area=seat.area,
            number=number, row_index=seat.row_index, column_index=number,
        ) for number in (8, 9)]
        types = self.page.types
        return start_booking(
            self.screening,
            [(others[0], types['Adult']), (others[1], types['Child'])],
            0, 'another-tab', user=self.user)

    def prices(self, booking):
        holds = booking.holds.select_related('ticket_type').order_by(
            'seat__column_index')
        return [price for _, price in basket_lines(booking, holds)]

    def test_the_cheapest_ticket_is_free_and_the_rest_discounted(self):
        booking = self.book()
        self.assertTrue(booking.free_ticket_used)
        self.assertEqual(self.prices(booking), [810, 0])
        self.assertEqual(free_tickets_left(self.user), 2)

    def test_a_companion_ticket_isnt_the_one_made_free(self):
        booking = self.book(first='Adult', second='Companion')
        self.assertEqual(self.prices(booking), [0, 0])
        sold = confirm_booking(booking)
        self.assertEqual(sorted(sold.seats.values_list(
            'ticket_type__name', 'price_pence')),
            [('Adult', 0), ('Companion', 0)])

    def test_a_used_up_allowance_gives_no_free_ticket(self):
        self.used_one()
        self.used_one()
        booking = self.book()
        self.assertEqual(free_tickets_left(self.user), 0)
        self.assertFalse(booking.free_ticket_used)
        self.assertEqual(self.prices(booking), [810, 585])

    def test_a_cancelled_or_refunded_booking_gives_its_ticket_back(self):
        self.used_one(status=Booking.Status.CANCELLED)
        self.used_one(status=Booking.Status.REFUNDED)
        self.used_one()
        self.assertEqual(free_tickets_left(self.user), 1)

    def test_only_this_membership_year_counts(self):
        self.used_one(days_ago=11)
        self.used_one(days_ago=12)
        self.assertEqual(free_tickets_left(self.user), 2)

    def test_a_ticket_counts_once_the_booking_is_paid(self):
        booking = self.book()
        self.assertEqual(free_tickets_left(self.user), 2)
        confirm_booking(booking)
        self.assertEqual(free_tickets_left(self.user), 1)

    def test_two_checkouts_cant_both_have_the_last_free_ticket(self):
        """The first to press Pay holds it. The second is charged in
        full, and both confirm with only one free ticket used (4.4)."""
        self.used_one()
        first = self.book()
        second = apply_membership(self.book_in_another_tab())
        self.assertTrue(first.free_ticket_used)
        self.assertTrue(second.free_ticket_used)  # Shown, not yet held.
        sessions = [start_payment(booking, 'https://site/ok',
                                  'https://site/back')
                    for booking in (first, second)]
        self.assertEqual([s.amount_pence for s in sessions], [810, 1395])
        for n, (booking, session) in enumerate(zip((first, second),
                                                   sessions)):
            settle_payment(booking, f'pi_{n}', session.amount_pence,
                           session_id=session.id)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.status, second.status),
                         (Booking.Status.PAID, Booking.Status.PAID))
        self.assertFalse(second.free_ticket_used)
        self.assertEqual(free_tickets_left(self.user), 0)

    def test_a_held_free_ticket_comes_back_when_the_seats_go(self):
        self.used_one()
        first = self.book()
        start_payment(first, 'https://site/ok', 'https://site/back')
        self.assertEqual(free_tickets_left(self.user), 0)
        first.holds.update(expires_at=timezone.now())
        self.assertEqual(free_tickets_left(self.user), 1)

    def test_a_tier_without_free_tickets_gives_none(self):
        self.tier.free_tickets_per_year = 0
        self.tier.save()
        self.assertFalse(self.book().free_ticket_used)

    def test_the_page_and_the_charge_agree(self):
        booking = self.book()
        checkout = reverse('bookings:booking_checkout',
                           args=[booking.reference])
        page = self.client.get(checkout)
        self.assertContains(page, 'Includes 1 of your free tickets')
        self.assertContains(page, 'Pay £8.10')
        self.client.post(reverse('bookings:booking_pay',
                                 args=[booking.reference]))
        asked, = FakeProvider.sessions.values()
        self.assertEqual(asked['session'].amount_pence, 810)
