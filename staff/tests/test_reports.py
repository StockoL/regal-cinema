import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from html import unescape
from io import BytesIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.db.models import Sum
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from accounts.models import get_system_user
from bookings.models import Booking, Refund, SeatBooking
from bookings.tests.test_holds import make_screening
from concessions.models import OrderItem, Product
from bookings.tests.test_views import text_of
from screenings.models import (
    Film, Screening, ScreeningClosedArea, Seat, TicketType,
)
from membership.models import MembershipPurchase, MembershipTier, PromoCode
from staff.reports import (
    attendance, attendance_by, discounts, food_sales, memberships, occupancy,
    occupancy_by, payment_cost, reconciliation, refunds_and_disputes,
    ticket_mix, takings,
    totals,
)


class ReportsTestCase(TestCase):
    """A member of staff logged in, joined to a group by each test."""

    def setUp(self):
        self.staff = get_user_model().objects.create_user(
            'staff@example.com', 'a-long-pw-1', is_staff=True)
        self.client.force_login(self.staff)
        self.url = reverse('staff:reports')

    def join(self, group):
        self.staff.groups.add(Group.objects.get(name=group))

    def page(self, **params):
        return self.client.get(self.url, params)


class ReportsPageTests(ReportsTestCase):
    """The reports, for a date range, behind view_sales_dashboard (4.28,
    journey 17)."""

    def test_front_of_house_cant_see_the_reports(self):
        self.join('FrontOfHouse')
        self.assertEqual(self.page().status_code, 403)
        menu = text_of(self.client.get(
            reverse('staff:home')).content.decode())
        self.assertNotIn('Reports', menu)

    def test_a_manager_sees_the_last_30_days_by_default(self):
        self.join('Manager')
        response = self.page()
        today = timezone.localdate()
        self.assertEqual(
            (response.context['start'], response.context['end']),
            (today - timedelta(days=29), today))
        self.assertContains(response, f'value="{today.isoformat()}"')
        self.assertIn('Reports', text_of(self.client.get(
            reverse('staff:home')).content.decode()))

    def test_a_range_can_be_chosen(self):
        self.join('Manager')
        response = self.page(start='2026-12-01', end='2026-12-24')
        self.assertEqual(
            (response.context['start'], response.context['end']),
            (date(2026, 12, 1), date(2026, 12, 24)))
        self.assertIn('1 December 2026 to 24 December 2026',
                      text_of(response.content.decode()))

    def test_an_end_before_the_start_is_explained(self):
        self.join('Manager')
        response = self.page(start='2026-12-24', end='2026-12-01')
        self.assertEqual(response.status_code, 200)
        self.assertIn('The end has to be on or after the start.',
                      unescape(text_of(response.content.decode())))
        self.assertIsNone(response.context['start'])

    def test_a_date_that_isnt_one_is_explained(self):
        self.join('Manager')
        response = self.page(start='yesterday', end='2026-12-01')
        self.assertIn('Enter a date, such as 1 December 2026.',
                      text_of(response.content.decode()))


def paid(screening, when, card, voucher=0, status=Booking.Status.PAID):
    """A booking paid at a local time, for the money reports."""
    return Booking.objects.create(
        screening=screening, status=status, amount_charged_pence=card,
        voucher_applied_pence=voucher,
        paid_at=timezone.make_aware(datetime(*when)))


class PaymentsInDecember(ReportsTestCase):
    """Four bookings paid in December, one before it and one unpaid."""

    def setUp(self):
        super().setUp()
        screening, _ = make_screening()
        paid(screening, (2026, 12, 1, 10, 0), 1550)
        paid(screening, (2026, 12, 1, 23, 30), 900, voucher=650)
        # Refunded later, but the money was taken on the 2nd.
        paid(screening, (2026, 12, 2, 12, 0), 1000,
             status=Booking.Status.REFUNDED)
        # Paid wholly by voucher, so the card took nothing.
        paid(screening, (2026, 12, 8, 9, 0), None, voucher=1200)
        paid(screening, (2026, 11, 30, 23, 59), 5000)  # Before the range.
        Booking.objects.create(screening=screening)  # Never paid.


class TakingsTests(PaymentsInDecember):
    """Takings by the day, week and month they were paid, from what each
    booking stored when it was paid (journey 17, "Live revenue")."""

    def test_each_day_with_takings_has_a_row(self):
        rows = takings(date(2026, 12, 1), date(2026, 12, 31), 'day')
        self.assertEqual(
            [(row['period'], row['bookings'], row['card'], row['voucher'],
              row['total']) for row in rows],
            [(date(2026, 12, 1), 2, 2450, 650, 3100),
             (date(2026, 12, 2), 1, 1000, 0, 1000),
             (date(2026, 12, 8), 1, 0, 1200, 1200)])

    def test_weeks_start_on_monday_and_months_on_the_first(self):
        weeks = takings(date(2026, 12, 1), date(2026, 12, 31), 'week')
        self.assertEqual([(row['period'], row['total']) for row in weeks],
                         [(date(2026, 11, 30), 4100),
                          (date(2026, 12, 7), 1200)])
        months = takings(date(2026, 11, 1), date(2026, 12, 31), 'month')
        self.assertEqual([(row['period'], row['total']) for row in months],
                         [(date(2026, 11, 1), 5000),
                          (date(2026, 12, 1), 5300)])

    def test_the_page_shows_each_period_and_the_totals(self):
        self.join('Manager')
        page = text_of(self.page(start='2026-12-01',
                                 end='2026-12-31').content.decode())
        for text in ('Takings', 'Tue 1 Dec 2026', 'Week of 7 Dec 2026',
                     'December 2026', '£31.00', '£53.00', '£34.50',
                     '£18.50'):
            with self.subTest(text):
                self.assertIn(text, page)


class TicketMixTests(ReportsTestCase):
    """Tickets sold by type on paid bookings, leaving out seats released
    since, and infants on a lap (journey 17, "Ticket mix", "Paid
    only")."""

    def setUp(self):
        super().setUp()
        self.screening, self.seats = make_screening()
        self.seats += [Seat.objects.create(
            screen=self.seats[0].screen, layout=self.seats[0].layout,
            area=Seat.Area.STALLS, number=n, row_index=1, column_index=n)
            for n in (3, 4, 5)]
        adult = TicketType.objects.get_or_create(name='Adult')[0]
        child = TicketType.objects.get_or_create(name='Child')[0]
        first = paid(self.screening, (2026, 12, 1, 10, 0), 2450)
        first.infant_count = 1
        first.save()
        self.sell(first, self.seats[0], adult, 900)
        self.sell(first, self.seats[1], child, 650)
        self.sell(first, self.seats[2], child, 900)  # A dearer showing.
        gone = paid(self.screening, (2026, 12, 2, 10, 0), 900,
                    status=Booking.Status.REFUNDED)
        gone.infant_count = 1
        gone.save()
        self.sell(gone, self.seats[3], adult, 900,
                  released_at=timezone.now())
        unpaid = Booking.objects.create(screening=self.screening)
        self.sell(unpaid, self.seats[4], adult, 900)

    def sell(self, booking, seat, kind, price, released_at=None):
        SeatBooking.objects.create(
            booking=booking, screening=self.screening, seat=seat,
            ticket_type=kind, price_pence=price, vat_rate_percent=20,
            released_at=released_at)

    def test_each_type_sold_is_counted_with_its_value(self):
        rows, infants = ticket_mix(date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(
            [(row['ticket_type__name'], row['tickets'], row['value'])
             for row in rows],
            [('Child', 2, 1550), ('Adult', 1, 900)])
        self.assertEqual(infants, 1)

    def test_the_page_shows_the_mix(self):
        self.join('Manager')
        page = text_of(self.page(start='2026-12-01',
                                 end='2026-12-31').content.decode())
        for text in ('Tickets by type', 'Child', '£15.50',
                     'Under 2, on a lap'):
            with self.subTest(text):
                self.assertIn(text, page)


class FoodSalesTests(ReportsTestCase):
    """Food and drink sold on bookings still sold, most sold first, at
    what was charged after any member's discount (journey 17, "Paid
    only")."""

    def setUp(self):
        super().setUp()
        screening, _ = make_screening()
        popcorn = Product.objects.create(name='Popcorn', price_pence=350,
                                         category='snack')
        wine = Product.objects.create(name='Red wine', price_pence=650,
                                      category='drink')
        member = paid(screening, (2026, 12, 1, 10, 0), 0)
        member.food_drink_discount_percent = 10
        member.save()
        self.order(member, popcorn, 2)
        other = paid(screening, (2026, 12, 3, 10, 0), 0,
                     status=Booking.Status.CANCELLATION_REQUESTED)
        self.order(other, popcorn, 1)
        self.order(other, wine, 1)
        gone = paid(screening, (2026, 12, 4, 10, 0), 0,
                    status=Booking.Status.CANCELLED)
        self.order(gone, wine, 5)
        self.order(Booking.objects.create(screening=screening), wine, 5)

    def order(self, booking, product, quantity):
        OrderItem.objects.create(
            booking=booking, product=product, quantity=quantity,
            unit_price_pence=product.price_pence, vat_rate_percent=20)

    def test_each_product_with_its_quantity_and_takings(self):
        rows = food_sales(date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(
            [(row['product'], row['quantity'], row['value'])
             for row in rows],
            [('Popcorn', 3, 980), ('Red wine', 1, 650)])

    def test_the_page_shows_the_food_and_drink(self):
        self.join('Manager')
        page = text_of(self.page(start='2026-12-01',
                                 end='2026-12-31').content.decode())
        for text in ('Food and drink', 'Popcorn', '£9.80', '£16.30'):
            with self.subTest(text):
                self.assertIn(text, page)


class DiscountsTests(ReportsTestCase):
    """What discounts took off and vouchers paid, from the figures each
    booking stored, on the same bookings as the takings (journey 17,
    "Discounts")."""

    def setUp(self):
        super().setUp()
        screening, _ = make_screening()
        popcorn = Product.objects.create(name='Popcorn', price_pence=350,
                                         category='snack')
        member = paid(screening, (2026, 12, 1, 10, 0), 1000)
        member.ticket_discount_percent = 10
        member.food_drink_discount_percent = 10
        member.free_ticket_used = True
        member.save()
        OrderItem.objects.create(booking=member, product=popcorn,
                                 quantity=3, unit_price_pence=350,
                                 vat_rate_percent=20)
        promo = paid(screening, (2026, 12, 2, 10, 0), 1162, voucher=500)
        promo.promo_code = PromoCode.objects.create(code='SPRING',
                                                    amount=25)
        promo.promo_discount_pence = 388
        promo.save()
        paid(screening, (2026, 11, 30, 10, 0), 0, voucher=900)

    def test_each_figure_comes_from_what_was_stored(self):
        self.assertEqual(discounts(date(2026, 12, 1), date(2026, 12, 31)), {
            'promo_bookings': 1, 'promo_pence': 388,
            'member_bookings': 1, 'free_tickets': 1,
            'member_food_bookings': 1, 'member_food_pence': 105,
            'voucher_bookings': 1, 'voucher_pence': 500,
        })

    def test_the_page_shows_the_discounts(self):
        self.join('Manager')
        page = text_of(self.page(start='2026-12-01',
                                 end='2026-12-31').content.decode())
        for text in ('Discounts and vouchers', 'Promo codes', '£3.88',
                     "Members' food and drink discount", '£1.05',
                     'Free tickets for members', 'Paid by voucher',
                     '£5.00'):
            with self.subTest(text):
                self.assertIn(text, page)


def another_showing(screening, when, **fields):
    """The same film on the same screen at another local time."""
    return Screening.objects.create(
        film=fields.pop('film', screening.film), screen=screening.screen,
        layout=screening.layout, ticket_class=screening.ticket_class,
        date_time=timezone.make_aware(datetime(*when)), **fields)


class ScreeningsInRange(ReportsTestCase):
    """Nosferatu at 19:00 and Metropolis at 22:00 on 5 December, an
    empty Nosferatu on the 6th, and two showings that don't count."""

    def setUp(self):
        super().setUp()
        self.screening, seats = make_screening()  # Sat 5 Dec, 19:00.
        seats += [Seat.objects.create(
            screen=seats[0].screen, layout=seats[0].layout,
            area=Seat.Area.STALLS, number=n, row_index=1, column_index=n)
            for n in (3, 4)]
        adult = TicketType.objects.get_or_create(name='Adult')[0]
        here = paid(self.screening, (2026, 12, 1, 10, 0), 1800)
        here.checked_in_at = timezone.now()
        here.save()
        away = paid(self.screening, (2026, 12, 1, 11, 0), 900)
        gone = paid(self.screening, (2026, 12, 1, 12, 0), 900,
                    status=Booking.Status.REFUNDED)
        for booking, seat, released in ((here, seats[0], None),
                                        (here, seats[1], None),
                                        (away, seats[2], None),
                                        (gone, seats[3], timezone.now())):
            SeatBooking.objects.create(
                booking=booking, screening=self.screening, seat=seat,
                ticket_type=adult, price_pence=900, vat_rate_percent=20,
                released_at=released)
        self.empty = another_showing(self.screening, (2026, 12, 6, 19, 0))
        another_showing(self.screening, (2026, 12, 7, 19, 0),
                        cancelled_at=timezone.now())
        another_showing(self.screening, (2027, 1, 1, 19, 0))
        late = another_showing(
            self.screening, (2026, 12, 5, 22, 0),
            film=Film.objects.create(title='Metropolis',
                                     duration_minutes=150))
        night = paid(late, (2026, 12, 2, 10, 0), 900)
        night.checked_in_at = timezone.now()
        night.save()
        SeatBooking.objects.create(
            booking=night, screening=late, seat=seats[0], ticket_type=adult,
            price_pence=900, vat_rate_percent=20)


class AttendanceTests(ScreeningsInRange):
    """Tickets checked in against tickets sold for each screening in the
    range, with the no-show rate (4.28, journey 17, "Attendance")."""

    def test_each_screening_in_the_range_has_a_row(self):
        rows = attendance(date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(
            [(row['screening'], row['sold'], row['checked_in'],
              row['no_show_percent']) for row in rows],
            [(self.screening, 3, 2, 33),
             (Screening.objects.get(film__title='Metropolis'), 1, 1, 0),
             (self.empty, 0, 0, None)])

    def test_films_and_days_add_up_their_screenings(self):
        rows = attendance(date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(
            [(row['label'], row['sold'], row['checked_in'],
              row['no_show_percent'])
             for row in attendance_by(rows, 'film')],
            [('Metropolis', 1, 1, 0), ('Nosferatu', 3, 2, 33)])
        self.assertEqual(
            [(row['label'], row['sold'], row['checked_in'],
              row['no_show_percent'])
             for row in attendance_by(rows, 'day')],
            [(date(2026, 12, 5), 4, 3, 25), (date(2026, 12, 6), 0, 0, None)])
        self.assertEqual(
            [(row['sold'], row['checked_in'], row['no_show_percent'])
             for row in attendance_by(rows, 'all')],
            [(4, 3, 25)])

    def test_the_page_shows_attendance(self):
        self.join('Manager')
        page = text_of(self.page(start='2026-12-01',
                                 end='2026-12-31').content.decode())
        for text in ('Attendance', 'Nosferatu, Sat 5 Dec, 19:00', '33%',
                     'None sold', 'Attendance by film', 'Attendance by day',
                     'Sat 5 Dec 2026',
                     '25%'):
            with self.subTest(text):
                self.assertIn(text, page)


class OccupancyTests(ScreeningsInRange):
    """Seats sold against bookable seats: the screen's seats in use for
    the screening's layout, less any area closed for it (4.28, journey
    17, "Occupancy"). Built on the attendance tests' screenings, each
    with four seats, and the empty showing's stalls closed."""

    def setUp(self):
        super().setUp()
        cache.clear()
        ScreeningClosedArea.objects.create(screening=self.empty,
                                           area=Seat.Area.STALLS)
        self.range = (date(2026, 12, 1), date(2026, 12, 31))

    def test_each_screening_against_its_bookable_seats(self):
        rows = occupancy(attendance(*self.range))
        self.assertEqual(
            [(row['screening'].film.title, row['sold'], row['bookable'],
              row['percent']) for row in rows],
            [('Nosferatu', 3, 4, 75), ('Metropolis', 1, 4, 25),
             ('Nosferatu', 0, 0, None)])

    def test_films_days_and_the_range_add_up(self):
        rows = occupancy(attendance(*self.range))
        self.assertEqual(
            [(row['label'], row['sold'], row['bookable'], row['percent'])
             for row in occupancy_by(rows, 'film')],
            [('Metropolis', 1, 4, 25), ('Nosferatu', 3, 4, 75)])
        self.assertEqual(
            [(row['label'], row['sold'], row['bookable'], row['percent'])
             for row in occupancy_by(rows, 'day')],
            [(date(2026, 12, 5), 4, 8, 50), (date(2026, 12, 6), 0, 0, None)])
        self.assertEqual(
            [(row['sold'], row['bookable'], row['percent'])
             for row in occupancy_by(rows, 'all')], [(4, 8, 50)])

    def test_more_screenings_on_a_layout_make_no_more_queries(self):
        """One query for the screenings, one for their closed areas and
        one for each layout's seats, however many screenings use it."""
        with self.assertNumQueries(3):
            occupancy(attendance(*self.range))

    def test_the_page_shows_occupancy(self):
        self.join('Manager')
        page = text_of(self.page(start='2026-12-01',
                                 end='2026-12-31').content.decode())
        for text in ('Occupancy', '75%', 'No seats on sale', '50%'):
            with self.subTest(text):
                self.assertIn(text, page)


class ReconciliationTests(ReportsTestCase):
    """Takings, fees and net by payment day, whose totals equal the sums
    over the bookings they cover (4.28, journey 17, "Reconciliation")."""

    def setUp(self):
        super().setUp()
        screening, _ = make_screening()
        self.fee(paid(screening, (2026, 12, 1, 10, 0), 1550), 48)
        self.fee(paid(screening, (2026, 12, 1, 20, 0), 900, voucher=650),
                 34)
        # Stripe hadn't said what it kept when this was paid.
        paid(screening, (2026, 12, 3, 10, 0), 2000)
        paid(screening, (2026, 12, 3, 11, 0), None, voucher=1200)
        self.fee(paid(screening, (2026, 11, 30, 10, 0), 5000), 95)

    def fee(self, booking, pence):
        booking.stripe_fee_pence = pence
        booking.stripe_net_pence = booking.amount_charged_pence - pence
        booking.save()

    def test_each_payment_day_with_its_fees_and_net(self):
        rows = reconciliation(date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(
            [(row['period'], row['bookings'], row['card'], row['voucher'],
              row['fee'], row['net'], row['fee_unknown']) for row in rows],
            [(date(2026, 12, 1), 2, 2450, 650, 82, 2368, 0),
             (date(2026, 12, 3), 2, 2000, 1200, 0, 0, 1)])

    def test_the_totals_equal_the_sums_over_the_bookings(self):
        start, end = date(2026, 12, 1), date(2026, 12, 31)
        rows = reconciliation(start, end)
        covered = Booking.objects.filter(
            paid_at__date__gte=start, paid_at__date__lte=end)
        sums = covered.aggregate(card=Sum('amount_charged_pence'),
                                 voucher=Sum('voucher_applied_pence'),
                                 fee=Sum('stripe_fee_pence'),
                                 net=Sum('stripe_net_pence'))
        self.assertEqual(
            totals(rows, 'bookings', 'card', 'voucher', 'fee', 'net'),
            {'bookings': covered.count(), **sums})

    def test_the_page_shows_the_reconciliation(self):
        self.join('Manager')
        page = text_of(self.page(start='2026-12-01',
                                 end='2026-12-31').content.decode())
        for text in ('Reconciliation', 'Stripe fees', '£0.82', '£23.68',
                     '1 payment still waiting for its fee'):
            with self.subTest(text):
                self.assertIn(text, page)


class RefundsAndDisputesTests(ReportsTestCase):
    """Refunds by the date they were made and disputes by the date they
    were opened, with second payments' refunds kept apart as that money
    was never counted as taken (4.28)."""

    def setUp(self):
        super().setUp()
        screening, _ = make_screening()
        self.booking = paid(screening, (2026, 12, 1, 10, 0), 2000)
        self.refund(1000, (2026, 12, 2, 10, 0))
        self.refund(1500, (2026, 12, 3, 10, 0),
                    reason=Refund.DUPLICATE_PAYMENT)
        self.refund(500, (2026, 12, 4, 10, 0), status=Refund.Status.FAILED)
        self.refund(700, (2026, 11, 30, 10, 0))  # Before the range.
        disputed = paid(screening, (2026, 11, 20, 10, 0), 1800)
        disputed.disputed_at = timezone.make_aware(
            datetime(2026, 12, 5, 10, 0))
        disputed.dispute_closed_at = timezone.make_aware(
            datetime(2026, 12, 20, 10, 0))
        disputed.save()
        still = paid(screening, (2026, 12, 6, 10, 0), 900)
        still.disputed_at = timezone.make_aware(datetime(2026, 12, 9, 9, 0))
        still.save()

    def refund(self, pence, when, reason='Cancelled at the customer\'s '
               'request', status=Refund.Status.SUCCEEDED):
        refund = Refund.objects.create(
            booking=self.booking, amount_pence=pence, reason=reason,
            stripe_payment_intent_id='pi_1', status=status,
            created_by=get_system_user())
        Refund.objects.filter(pk=refund.pk).update(
            created_at=timezone.make_aware(datetime(*when)))

    def test_refunds_and_disputes_in_the_range(self):
        self.assertEqual(
            refunds_and_disputes(date(2026, 12, 1), date(2026, 12, 31)), {
                'refunds': 1, 'refunded_pence': 1000,
                'second_refunds': 1, 'second_refunded_pence': 1500,
                'unsettled_refunds': 1,
                'disputes': 2, 'disputed_pence': 2700,
                'disputes_closed': 1,
                'card_less_refunds_pence': 1900,
            })

    def test_the_page_shows_refunds_and_disputes(self):
        self.join('Manager')
        page = text_of(self.page(start='2026-12-01',
                                 end='2026-12-31').content.decode())
        for text in ('Refunds to customers', '£10.00',
                     'Refunds of second payments', '£15.00',
                     'Disputes opened', '£27.00', '1 closed',
                     'Card takings less refunds', '£19.00',
                     '1 refund not made yet'):
            with self.subTest(text):
                self.assertIn(text, page)


class MembershipTakingsTests(ReportsTestCase):
    """Memberships paid for by card in the range and their refunds, kept
    apart from the bookings so the card total can be matched to Stripe
    (4.28)."""

    def setUp(self):
        super().setUp()
        tier = MembershipTier.objects.create(name='Friend',
                                             annual_fee_pence=3000)
        customer = get_user_model().objects.create_user(
            'jo@example.com', 'a-long-pw-1')

        def bought(when, status=MembershipPurchase.Status.PAID):
            at = when and timezone.make_aware(datetime(*when))
            return MembershipPurchase.objects.create(
                user=customer, tier=tier, amount_paid_pence=3000,
                status=status, stripe_payment_intent_id='pi_m',
                purchased_at=at, expires_at=at and at + timedelta(days=365))

        bought((2026, 12, 2, 10, 0))
        withdrawn = bought((2026, 12, 3, 10, 0),
                           MembershipPurchase.Status.REFUNDED)
        bought((2026, 11, 2, 10, 0))
        bought(None, MembershipPurchase.Status.PENDING)  # Never paid.
        refund = Refund.objects.create(
            membership_purchase=withdrawn, amount_pence=3000,
            reason='Withdrawn within 14 days', stripe_payment_intent_id='pi_m',
            status=Refund.Status.SUCCEEDED, created_by=get_system_user())
        Refund.objects.filter(pk=refund.pk).update(
            created_at=timezone.make_aware(datetime(2026, 12, 10, 10, 0)))

    def test_memberships_paid_and_refunded_in_the_range(self):
        self.assertEqual(
            memberships(date(2026, 12, 1), date(2026, 12, 31)),
            {'memberships': 2, 'membership_pence': 6000,
             'membership_refunds': 1, 'membership_refunded_pence': 3000})

    def test_booking_refunds_leave_out_membership_ones(self):
        figures = refunds_and_disputes(date(2026, 12, 1),
                                       date(2026, 12, 31))
        self.assertEqual(figures['refunds'], 0)

    def test_the_page_shows_memberships(self):
        self.join('Manager')
        page = text_of(self.page(start='2026-12-01',
                                 end='2026-12-31').content.decode())
        for text in ('Memberships paid for', '£60.00',
                     'Membership refunds', '£30.00'):
            with self.subTest(text):
                self.assertIn(text, page)


class PaymentCostTests(ReportsTestCase):
    """What Stripe kept as a share of the card takings, by month, order
    size and payment method, on payments whose fee is known (4.28)."""

    def setUp(self):
        super().setUp()
        screening, _ = make_screening()

        def card(when, pence, fee=None, **fields):
            booking = paid(screening, when, pence)
            booking.stripe_fee_pence = fee
            booking.stripe_net_pence = fee and pence - fee
            for name, value in fields.items():
                setattr(booking, name, value)
            booking.save()

        card((2026, 11, 20, 10, 0), 2000, 50)
        card((2026, 12, 1, 10, 0), 800, 32)
        card((2026, 12, 2, 10, 0), 1550, 43)
        card((2026, 12, 3, 10, 0), 4500, 88)
        card((2026, 12, 4, 10, 0), 1200)  # Its fee isn't known yet.
        card((2026, 12, 5, 10, 0), 3000,
             payment_method=Booking.PaymentMethod.CARD_IN_PERSON)
        self.figures = payment_cost(date(2026, 11, 1), date(2026, 12, 31))

    def rates(self, group):
        return [(row['label'], row['card'], row['fee'], row['rate'])
                for row in self.figures[group]]

    def test_the_rate_by_month(self):
        self.assertEqual(self.rates('month'), [
            (date(2026, 11, 1), 2000, 50, 2.5),
            (date(2026, 12, 1), 6850, 163, 2.4)])

    def test_the_rate_by_order_size(self):
        self.assertEqual(self.rates('size'), [
            ('Under £10', 800, 32, 4.0),
            ('£10 to £19.99', 1550, 43, 2.8),
            ('£20 to £39.99', 2000, 50, 2.5),
            ('£40 or more', 4500, 88, 2.0)])

    def test_the_rate_by_payment_method(self):
        self.assertEqual(self.rates('method'), [
            ('Card online', 8850, 213, 2.4),
            ('Card in person', 3000, None, None)])
        self.assertEqual(self.figures['waiting'], 1)

    def test_the_page_shows_the_payment_cost(self):
        self.join('Manager')
        page = text_of(self.page(start='2026-11-01',
                                 end='2026-12-31').content.decode())
        for text in ('Payment cost', 'November 2026', '2.5%',
                     '£40 or more', 'Card in person', 'No Stripe fee',
                     '1 card payment still waiting'):
            with self.subTest(text):
                self.assertIn(text, page)


class ExcelTests(PaymentsInDecember):
    """The reports as one Excel workbook for the same range, a sheet per
    report holding the same rows as the page (4.28, journey 17, "Excel
    export"). Built on the takings tests' payments."""

    def download(self, **params):
        return self.client.get(reverse('staff:reports_excel'), params)

    def sheet_rows(self, response, title):
        book = load_workbook(BytesIO(response.content))
        return [list(row) for row in book[title].iter_rows(values_only=True)]

    def test_front_of_house_cant_download_the_reports(self):
        self.join('FrontOfHouse')
        self.assertEqual(self.download().status_code, 403)

    def test_the_workbook_is_named_for_its_range(self):
        self.join('Manager')
        response = self.download(start='2026-12-01', end='2026-12-31')
        self.assertEqual(
            response['Content-Type'], 'application/vnd.openxmlformats-'
            'officedocument.spreadsheetml.sheet')
        self.assertEqual(
            response['Content-Disposition'], 'attachment; filename='
            '"regal-reports-2026-12-01-to-2026-12-31.xlsx"')

    def test_the_takings_sheet_holds_the_pages_rows(self):
        self.join('Manager')
        rows = self.sheet_rows(
            self.download(start='2026-12-01', end='2026-12-31'), 'Takings')
        self.assertEqual(rows[:5], [
            ['By day', None, None, None, None],
            ['Day', 'Bookings', 'Card', 'Voucher', 'Total'],
            [datetime(2026, 12, 1), 2, Decimal('24.5'), Decimal('6.5'),
             Decimal('31')],
            [datetime(2026, 12, 2), 1, Decimal('10'), Decimal('0'),
             Decimal('10')],
            [datetime(2026, 12, 8), 1, Decimal('0'), Decimal('12'),
             Decimal('12')],
        ])
        self.assertIn(['Total', 4, Decimal('34.5'), Decimal('18.5'),
                       Decimal('53')], rows)
        self.assertIn(['By week', None, None, None, None], rows)
        self.assertIn(['By month', None, None, None, None], rows)

    def test_a_bad_range_goes_back_to_the_page(self):
        self.join('Manager')
        response = self.download(start='2026-12-31', end='2026-12-01')
        self.assertRedirects(
            response, reverse('staff:reports')
            + '?start=2026-12-31&end=2026-12-01')

    def test_the_page_links_to_the_download(self):
        self.join('Manager')
        self.assertContains(
            self.page(start='2026-12-01', end='2026-12-31'),
            'href="/staff/reports/excel/?start=2026-12-01&amp;end=2026-12-31"')


class ExcelSalesTests(ReportsTestCase):
    """The Tickets, Food and drink and Discounts sheets hold the same
    rows as their sections of the page (4.28)."""

    def setUp(self):
        super().setUp()
        self.join('Manager')
        screening, seats = make_screening()
        adult = TicketType.objects.get_or_create(name='Adult')[0]
        booking = paid(screening, (2026, 12, 1, 10, 0), 1662, voucher=500)
        booking.infant_count = 1
        booking.promo_code = PromoCode.objects.create(code='SPRING',
                                                      amount=25)
        booking.promo_discount_pence = 450
        booking.save()
        for seat in seats:
            SeatBooking.objects.create(
                booking=booking, screening=screening, seat=seat,
                ticket_type=adult, price_pence=675, vat_rate_percent=20)
        OrderItem.objects.create(
            booking=booking, quantity=2, unit_price_pence=350,
            vat_rate_percent=20, product=Product.objects.create(
                name='Popcorn', price_pence=350, category='snack'))
        response = self.client.get(reverse('staff:reports_excel'),
                                   {'start': '2026-12-01',
                                    'end': '2026-12-31'})
        self.book = load_workbook(BytesIO(response.content))

    def rows(self, title):
        return [list(row) for row in
                self.book[title].iter_rows(values_only=True)]

    def test_the_tickets_sheet(self):
        self.assertEqual(self.rows('Tickets'), [
            ['Tickets by type', None, None],
            ['Ticket', 'Sold', 'Value'],
            ['Adult', 2, Decimal('13.5')],
            ['Under 2, on a lap', 1, Decimal('0')],
            ['Total with seats', 2, Decimal('13.5')],
        ])

    def test_the_food_and_drink_sheet(self):
        self.assertEqual(self.rows('Food and drink'), [
            ['Food and drink', None, None],
            ['Item', 'Sold', 'Value'],
            ['Popcorn', 2, Decimal('7')],
            ['Total', 2, Decimal('7')],
        ])

    def test_the_discounts_sheet(self):
        self.assertEqual(self.rows('Discounts'), [
            ['Discounts and vouchers', None, None],
            ['What', 'Bookings', 'Amount'],
            ['Promo codes', 1, Decimal('4.5')],
            ["Members' ticket discount", 0, 'Not stored'],
            ['Free tickets for members', 0, 'One ticket each'],
            ["Members' food and drink discount", 0, Decimal('0')],
            ['Paid by voucher', 1, Decimal('5')],
        ])


class ExcelMoneyTests(ReportsTestCase):
    """The Reconciliation and Payment cost sheets hold the same rows as
    their sections of the page (4.28)."""

    def setUp(self):
        super().setUp()
        self.join('Manager')
        screening, _ = make_screening()
        booking = paid(screening, (2026, 12, 1, 10, 0), 1550)
        booking.stripe_fee_pence = 48
        booking.stripe_net_pence = 1502
        booking.save()
        paid(screening, (2026, 12, 2, 10, 0), 2000)  # Fee not known yet.
        refund = Refund.objects.create(
            booking=booking, amount_pence=500, reason='Goodwill',
            stripe_payment_intent_id='pi_1', status=Refund.Status.SUCCEEDED,
            created_by=get_system_user())
        Refund.objects.filter(pk=refund.pk).update(
            created_at=timezone.make_aware(datetime(2026, 12, 3, 10, 0)))
        response = self.client.get(reverse('staff:reports_excel'),
                                   {'start': '2026-12-01',
                                    'end': '2026-12-31'})
        self.book = load_workbook(BytesIO(response.content))

    def rows(self, title):
        return [list(row) for row in
                self.book[title].iter_rows(values_only=True)]

    def test_the_reconciliation_sheet(self):
        rows = self.rows('Reconciliation')
        self.assertEqual(rows[:5], [
            ['By payment day'] + [None] * 6,
            ['Day', 'Bookings', 'Card', 'Voucher', 'Stripe fees', 'Net',
             'Waiting for a fee'],
            [datetime(2026, 12, 1), 1, 15.5, 0,
             0.48, 15.02, 0],
            [datetime(2026, 12, 2), 1, 20, 0,
             0, 0, 1],
            ['Total', 2, 35.5, 0, 0.48,
             15.02, 1],
        ])
        self.assertIn(['Refunds to customers', 1, 5] + [None] * 4,
                      rows)
        self.assertIn(['Card takings less refunds', None, 30.5]
                      + [None] * 4, rows)
        self.assertIn(['Memberships paid for', 0, 0] + [None] * 4,
                      rows)

    def test_the_payment_cost_sheet(self):
        rows = self.rows('Payment cost')
        self.assertEqual(rows[:3], [
            ['By month', None, None, None],
            ['Month', 'Card', 'Stripe fees', 'Rate'],
            [datetime(2026, 12, 1), 15.5, 0.48,
             0.031],
        ])
        self.assertIn(['£10 to £19.99', 15.5, 0.48,
                       0.031], rows)
        self.assertIn(['Card online', 15.5, 0.48,
                       0.031], rows)
        self.assertIn(['Payments waiting for a fee', 1, None, None], rows)


class ExcelScreeningTests(ScreeningsInRange):
    """The Attendance and Occupancy sheets hold the same rows as their
    sections of the page (4.28). Each showing has four seats."""

    def setUp(self):
        super().setUp()
        self.join('Manager')
        response = self.client.get(reverse('staff:reports_excel'),
                                   {'start': '2026-12-01',
                                    'end': '2026-12-31'})
        self.book = load_workbook(BytesIO(response.content))

    def rows(self, title):
        return [list(row) for row in
                self.book[title].iter_rows(values_only=True)]

    def test_the_attendance_sheet(self):
        rows = self.rows('Attendance')
        self.assertEqual(rows[:6], [
            ['By screening'] + [None] * 4,
            ['Film', 'Starts', 'Sold', 'Checked in', 'No-shows'],
            ['Nosferatu', datetime(2026, 12, 5, 19, 0), 3, 2, 0.33],
            ['Metropolis', datetime(2026, 12, 5, 22, 0), 1, 1, 0],
            ['Nosferatu', datetime(2026, 12, 6, 19, 0), 0, 0, 'None sold'],
            ['Total', None, 4, 3, 0.25],
        ])
        self.assertIn(['Metropolis', 1, 1, 0, None], rows)
        self.assertIn([datetime(2026, 12, 6), 0, 0, 'None sold', None],
                      rows)

    def test_the_occupancy_sheet(self):
        rows = self.rows('Occupancy')
        self.assertEqual(rows[:6], [
            ['By screening'] + [None] * 4,
            ['Film', 'Starts', 'Sold', 'Seats', 'Full'],
            ['Nosferatu', datetime(2026, 12, 5, 19, 0), 3, 4, 0.75],
            ['Metropolis', datetime(2026, 12, 5, 22, 0), 1, 4, 0.25],
            ['Nosferatu', datetime(2026, 12, 6, 19, 0), 0, 4, 0],
            ['Total', None, 4, 12, 0.33],
        ])
        self.assertIn(['Nosferatu', 3, 8, 0.38, None], rows)
        self.assertIn([datetime(2026, 12, 5), 4, 8, 0.5, None], rows)


class LandmarkNameTests(ScreeningsInRange):
    """Every table region on the page has a name of its own, so a screen
    reader's list of landmarks can tell them apart (README 4.17)."""

    def test_no_two_regions_share_a_name(self):
        self.join('Manager')
        html = self.page(start='2026-12-01',
                         end='2026-12-31').content.decode()
        self.assertNotRegex(html, r'<section[^>]*aria-labelledby')
        names = []
        for label in re.findall(
                r'role="region" aria-labelledby="([a-z-]+)"', html):
            element = re.search(
                rf'<(\w+)[^>]* id="{label}"[^>]*>(.*?)</\1>', html, re.S)
            names.append(text_of(element.group(2)))
        self.assertGreater(len(names), 10)
        self.assertEqual(len(names), len(set(names)), names)
