from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking
from bookings.services import (
    apply_membership, basket_lines, basket_total, confirm_booking,
)
from bookings.tests.test_holds import make_screening
from bookings.tests import test_views
from concessions.models import OrderItem, Product
from membership.models import MembershipTier
from payments.fake import FakeProvider
from screenings.models import ScreeningPrice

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
