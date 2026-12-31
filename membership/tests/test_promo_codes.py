from datetime import datetime, timedelta
from html import unescape
from importlib import import_module

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import caches
from django.db import IntegrityError, connection, transaction
from django.db.migrations.loader import MigrationLoader
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.personal_data import personal_data
from bookings.models import Booking, OutboundEmail, SeatHold
from bookings.services import (
    PromoChanged, apply_membership, basket_lines, confirm_booking,
    promo_discount, start_booking, start_payment,
)
from bookings.tests import test_views
from bookings.tests.test_holds import make_screening
from bookings.tests.test_views import text_of
from payments.fake import FakeProvider
from membership.models import MembershipTier, PromoCode
from membership.promos import PromoRefused, find_promo
from membership.services import save_promo
from membership.tests.test_redemption import settle
from screenings.models import Film, Screening, Seat, TicketType
from staff.models import AuditLogEntry


class PromoCodeModelTests(TestCase):
    """A code that takes money off tickets, with the rules for when it
    applies (architecture 4.2, 4.10)."""

    def test_a_code_is_kept_in_capitals_without_spaces(self):
        """So it matches whatever case the customer types."""
        code = PromoCode.objects.create(code=' spring 25 ', amount=25)
        self.assertEqual(code.code, 'SPRING25')

    def test_two_codes_cant_share_a_name_in_any_case(self):
        PromoCode.objects.create(code='SPRING', amount=25)
        with self.assertRaises(IntegrityError):
            PromoCode.objects.create(code='spring', amount=10)

    def assert_refused(self, **fields):
        fields.setdefault('code', 'BAD')
        with self.assertRaises(IntegrityError), transaction.atomic():
            PromoCode.objects.create(**fields)

    def test_a_percentage_is_never_over_100(self):
        self.assert_refused(amount=101)

    def test_a_code_takes_something_off(self):
        self.assert_refused(amount=0)

    def test_a_fixed_amount_can_be_more_than_100p(self):
        code = PromoCode.objects.create(
            code='TWOPOUNDS', kind=PromoCode.Kind.FIXED, amount=200,
        )
        self.assertEqual(code.amount, 200)

    def test_a_code_cant_end_before_it_starts(self):
        now = timezone.now()
        self.assert_refused(amount=10, valid_from=now,
                            valid_until=now - timedelta(days=1))

    def test_a_film_with_a_code_cant_be_deleted(self):
        """It has historical value (4.21)."""
        film = Film.objects.create(title='Nosferatu', duration_minutes=100)
        PromoCode.objects.create(code='NOSF', amount=10, film=film)
        with self.assertRaises(ProtectedError):
            film.delete()


class BookingPromoCodeTests(TestCase):
    """A booking records the code it used and what it took off, a
    snapshot never worked out again (4.2)."""

    def setUp(self):
        screening, _ = make_screening()
        self.code = PromoCode.objects.create(code='SPRING', amount=25)
        self.booking = Booking.objects.create(screening=screening)

    def test_a_booking_starts_with_no_code_and_nothing_off(self):
        self.assertEqual((self.booking.promo_code,
                          self.booking.promo_discount_pence), (None, 0))

    def test_a_code_a_booking_used_cant_be_deleted(self):
        self.booking.promo_code = self.code
        self.booking.promo_discount_pence = 475
        self.booking.save()
        with self.assertRaises(ProtectedError):
            self.code.delete()


class FindPromoTests(TestCase):
    """Whether a code applies, with a plain reason when it doesn't
    (journey 5, "Promo refused"; architecture 4.2)."""

    def setUp(self):
        self.screening, self.seats = make_screening()
        self.customer = get_user_model().objects.create_user(
            'jo@example.com', 'a-long-pw-1')
        self.booking = Booking.objects.create(screening=self.screening,
                                              user=self.customer)

    def assert_refused(self, typed, reason):
        with self.assertRaises(PromoRefused) as caught:
            find_promo(typed, self.booking)
        self.assertEqual(str(caught.exception), reason)

    def test_a_running_code_is_found_however_its_typed(self):
        code = PromoCode.objects.create(code='SPRING25', amount=25)
        self.assertEqual(find_promo(' spring 25 ', self.booking), code)

    def test_a_refusal_carries_a_reason_code_beside_its_words(self):
        """So the till can word it for staff while the rule stays
        here (4.14)."""
        PromoCode.objects.create(code='FRIENDS', amount=25,
                                 members_only=True)
        with self.assertRaises(PromoRefused) as caught:
            find_promo('FRIENDS', self.booking)
        self.assertEqual(caught.exception.reason, 'members_only')

    def test_nothing_typed_asks_for_a_code(self):
        self.assert_refused('  ', 'Enter a promo code.')

    def test_an_unknown_code_says_so(self):
        self.assert_refused(
            'NOPE', "There's no promo code like that. Check it and try "
                    "again.")

    def test_a_code_switched_off_isnt_running(self):
        PromoCode.objects.create(code='OFF', amount=10, is_active=False)
        self.assert_refused('OFF', "That code isn't running at the "
                                   "moment.")

    def test_a_code_not_started_says_when_it_starts(self):
        PromoCode.objects.create(
            code='LATER', amount=10,
            valid_from=timezone.make_aware(timezone.datetime(2030, 3, 1)),
        )
        self.assert_refused('LATER', 'That code starts on 1 March 2030.')

    def test_an_expired_code_says_so(self):
        PromoCode.objects.create(
            code='GONE', amount=10,
            valid_until=timezone.now() - timedelta(days=1),
        )
        self.assert_refused('GONE', 'That code has expired.')

    def used(self, promo, user=None, status=Booking.Status.PAID,
             hold_minutes=None, at_pay=True):
        """Another booking that used the code. A pending one holds a
        seat, priced if it has reached Pay."""
        other = Booking.objects.create(screening=self.screening, user=user,
                                       status=status, promo_code=promo)
        if hold_minutes is not None:
            SeatHold.objects.create(
                booking=other, screening=self.screening,
                seat=self.seats[0], session_key='other',
                ticket_type=TicketType.objects.get(name='Adult'),
                expires_at=timezone.now() + timedelta(minutes=hold_minutes),
                price_pence=675 if at_pay else None,
            )
        return other

    def test_a_code_used_up_by_paid_bookings_says_so(self):
        promo = PromoCode.objects.create(code='TWO', amount=10, max_uses=2)
        self.used(promo)
        self.assertEqual(find_promo('TWO', self.booking), promo)
        self.used(promo)
        self.assert_refused('TWO', 'That code has been used up.')

    def test_a_checkout_that_reached_pay_counts_as_a_use(self):
        promo = PromoCode.objects.create(code='ONE', amount=10, max_uses=1)
        self.used(promo, status=Booking.Status.PENDING, hold_minutes=5)
        self.assert_refused('ONE', 'That code has been used up.')

    def test_entering_a_code_doesnt_use_it_up(self):
        """Only Pay reserves a use, as for vouchers and free tickets,
        so two customers who have both entered the last use don't block
        each other (4.13)."""
        promo = PromoCode.objects.create(code='ONE', amount=10, max_uses=1)
        self.used(promo, status=Booking.Status.PENDING, hold_minutes=5,
                  at_pay=False)
        self.assertEqual(find_promo('ONE', self.booking), promo)

    def test_a_checkout_whose_seats_ran_out_doesnt_count(self):
        promo = PromoCode.objects.create(code='ONE', amount=10, max_uses=1)
        self.used(promo, status=Booking.Status.PENDING, hold_minutes=-5)
        self.used(promo, status=Booking.Status.CANCELLED)
        self.assertEqual(find_promo('ONE', self.booking), promo)

    def test_the_booking_being_priced_isnt_counted_against_itself(self):
        promo = PromoCode.objects.create(code='ONE', amount=10, max_uses=1,
                                         max_uses_per_user=1)
        self.booking.promo_code = promo
        self.booking.save()
        SeatHold.objects.create(
            booking=self.booking, screening=self.screening,
            seat=self.seats[1], session_key='mine',
            ticket_type=TicketType.objects.get(name='Adult'),
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        self.assertEqual(find_promo('ONE', self.booking), promo)

    def test_a_customer_who_has_used_it_is_told_so(self):
        promo = PromoCode.objects.create(code='ONCE', amount=10,
                                         max_uses_per_user=1)
        self.used(promo, user=get_user_model().objects.create_user(
            'sam@example.com', 'a-long-pw-1'))
        self.assertEqual(find_promo('ONCE', self.booking), promo)
        self.used(promo, user=self.customer)
        self.assert_refused('ONCE', "You've already used this code.")

    def test_a_code_for_another_film_names_its_film(self):
        """The test screening is Nosferatu on Saturday 5 December."""
        film = Film.objects.create(title='Metropolis', duration_minutes=150)
        PromoCode.objects.create(code='METRO', amount=10, film=film)
        self.assert_refused('METRO', 'That code is only for Metropolis.')
        PromoCode.objects.create(code='NOSF', amount=10,
                                 film=self.screening.film)
        self.assertEqual(find_promo('NOSF', self.booking).code, 'NOSF')

    def another_screening(self):
        """The same film three days later."""
        first = self.screening
        return Screening.objects.create(
            film=first.film, screen=first.screen, layout=first.layout,
            ticket_class=first.ticket_class,
            date_time=first.date_time + timedelta(days=3),
        )

    def test_a_code_for_another_showing_says_so(self):
        promo = PromoCode.objects.create(code='SHOW', amount=10,
                                         screening=self.screening)
        self.assertEqual(find_promo('SHOW', self.booking), promo)
        self.booking.screening = self.another_screening()
        self.assert_refused('SHOW', 'That code is for a different showing.')

    def test_a_code_for_other_days_names_them(self):
        PromoCode.objects.create(
            code='EARLY', amount=10,
            weekdays=[PromoCode.Weekday.MONDAY, PromoCode.Weekday.TUESDAY],
        )
        self.assert_refused(
            'EARLY', 'That code is only for Monday and Tuesday showings.')
        PromoCode.objects.create(
            code='WEEKEND', amount=10,
            weekdays=[PromoCode.Weekday.FRIDAY, PromoCode.Weekday.SATURDAY,
                      PromoCode.Weekday.SUNDAY],
        )
        self.assertEqual(find_promo('WEEKEND', self.booking).code,
                         'WEEKEND')

    def test_a_members_code_is_kept_for_members(self):
        PromoCode.objects.create(code='FRIENDS', amount=20,
                                 members_only=True)
        reason = 'That code is for members. Log in or join to use it.'
        self.assert_refused('FRIENDS', reason)
        profile = self.customer.profile
        profile.membership_tier = MembershipTier.objects.create(
            name='Friend', annual_fee_pence=3000)
        profile.membership_expires_at = timezone.now() - timedelta(days=1)
        profile.save()
        with self.subTest('lapsed'):
            self.assert_refused('FRIENDS', reason)
        profile.membership_expires_at = timezone.now() + timedelta(days=30)
        profile.save()
        with self.subTest('current'):
            self.assertEqual(find_promo('FRIENDS', self.booking).code,
                             'FRIENDS')

    def test_a_visitor_cant_use_a_members_code(self):
        PromoCode.objects.create(code='FRIENDS', amount=20,
                                 members_only=True)
        self.booking.user = None
        self.assert_refused(
            'FRIENDS', 'That code is for members. Log in or join to use it.')

    def test_a_code_for_other_ticket_types_says_so(self):
        """It applies to the tickets it's for, so it's refused only when
        none of them are (4.2)."""
        SeatHold.objects.create(
            booking=self.booking, screening=self.screening,
            seat=self.seats[0], session_key='mine',
            ticket_type=TicketType.objects.get(name='Adult'),
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        students = PromoCode.objects.create(code='STUDY', amount=20)
        students.ticket_types.set([TicketType.objects.get(name='Student')])
        self.assert_refused(
            'STUDY', "That code doesn't apply to any of these tickets.")
        students.ticket_types.add(TicketType.objects.get(name='Adult'))
        self.assertEqual(find_promo('STUDY', self.booking), students)


class PromoPricingTests(TestCase):
    """Each ticket gets the lower of its member price and its promo
    price, worked out per ticket, so a code and membership never stack
    (journey 5, "Promo code"; architecture 4.10 step 2)."""

    def setUp(self):
        page = test_views.TicketTypesTests('setUp')
        page.client = self.client
        page.setUp()
        page.submit()  # An Adult at 900p and a Child at 650p.
        self.booking = Booking.objects.get()
        self.booking.user = get_user_model().objects.create_user(
            'jo@example.com', 'a-long-pw-1')
        self.booking.save()

    def with_code(self, **fields):
        fields.setdefault('code', 'SPRING')
        types = fields.pop('ticket_types', [])
        promo = PromoCode.objects.create(**fields)
        promo.ticket_types.set(TicketType.objects.filter(name__in=types))
        self.booking.promo_code = promo
        self.booking.save()
        holds = list(self.booking.holds.select_related('ticket_type')
                     .order_by('ticket_type__name'))
        return ([price for _, price in basket_lines(self.booking, holds)],
                promo_discount(self.booking, holds))

    def member(self, percent, free_tickets=0):
        profile = self.booking.user.profile
        profile.membership_tier = MembershipTier.objects.create(
            name='Friend', annual_fee_pence=3000,
            ticket_discount_percent=percent,
            free_tickets_per_year=free_tickets)
        profile.membership_expires_at = timezone.now() + timedelta(days=99)
        profile.save()
        apply_membership(self.booking)

    def test_a_percentage_comes_off_each_ticket_rounded_half_up(self):
        """25% of the 650p Child is 162.5p, which rounds up to 163p."""
        self.assertEqual(self.with_code(amount=25), ([675, 487], 388))

    def test_a_fixed_amount_comes_off_each_ticket_but_never_below_zero(self):
        self.assertEqual(
            self.with_code(kind=PromoCode.Kind.FIXED, amount=700),
            ([200, 0], 1350))

    def test_a_code_for_some_types_leaves_the_others_alone(self):
        self.assertEqual(self.with_code(amount=25, ticket_types=['Child']),
                         ([900, 487], 163))

    def test_each_ticket_takes_whichever_price_is_lower(self):
        """At 10% off, the member Adult is 810p and the Child 585p. 80p
        off makes them 820p and 570p, so the Adult stays at the member
        price and only the Child takes the code."""
        self.member(10)
        self.assertEqual(
            self.with_code(kind=PromoCode.Kind.FIXED, amount=80),
            ([810, 570], 80))

    def test_a_code_worth_less_than_membership_takes_nothing_off(self):
        self.member(10)
        self.assertEqual(self.with_code(amount=5), ([810, 585], 0))

    def test_a_free_ticket_stays_free(self):
        self.member(0, free_tickets=1)
        self.assertEqual(self.with_code(amount=25), ([675, 0], 225))


class PromoEntryTests(TestCase):
    """A customer enters a promo code on the order check, it's kept on
    the pending booking, and the tickets show their promo prices
    (journey 5, "Promo code" and "Promo refused")."""

    def setUp(self):
        caches['ratelimit'].clear()
        page = test_views.TicketTypesTests('setUp')
        page.client = self.client
        page.setUp()
        page.submit()  # An Adult at 900p and a Child at 650p.
        self.booking = Booking.objects.get()
        self.checkout = reverse('bookings:booking_checkout',
                                args=[self.booking.reference])
        self.url = reverse('bookings:booking_promo',
                           args=[self.booking.reference])
        self.promo = PromoCode.objects.create(code='SPRING', amount=25)

    def words(self, response):
        return unescape(text_of(response.content.decode()))

    def test_the_order_check_asks_for_a_promo_code(self):
        response = self.client.get(self.checkout)
        self.assertContains(response, f'action="{self.url}"')
        self.assertContains(response, '<label class="label" for="promo">'
                                      'Promo code</label>', html=True)

    def test_a_good_code_is_kept_and_the_tickets_cost_less(self):
        response = self.client.post(self.url, {'code': 'spring'},
                                    follow=True)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.promo_code, self.promo)
        words = self.words(response)
        self.assertIn('Promo code SPRING £3.88 off tickets', words)
        self.assertIn('£6.75', words)
        self.assertIn('£4.87', words)
        self.assertIn('Total £11.62', words)
        self.assertContains(response, 'Remove promo code')

    def test_a_refused_code_says_why_and_keeps_what_was_typed(self):
        response = self.client.post(self.url, {'code': 'nope'})
        self.assertEqual(response.status_code, 200)
        self.assertIn("There's no promo code like that.",
                      self.words(response))
        self.assertContains(response, 'aria-describedby="promo-error"')
        self.assertContains(response, 'value="nope"')
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.promo_code)

    def test_a_code_can_be_taken_off(self):
        self.client.post(self.url, {'code': 'SPRING'})
        response = self.client.post(self.url, {'remove': 'yes'},
                                    follow=True)
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.promo_code)
        self.assertIn('Total £15.50', self.words(response))

    def test_someone_elses_booking_is_not_found(self):
        self.client.logout()
        self.client.cookies.clear()
        response = self.client.post(self.url, {'code': 'SPRING'})
        self.assertEqual(response.status_code, 404)

    def test_entering_codes_allows_ten_tries_in_ten_minutes(self):
        """Architecture 4.29: a code can't be guessed by trying many."""
        codes = [self.client.post(self.url, {'code': 'NOPE'}).status_code
                 for _ in range(11)]
        self.assertNotIn(429, codes[:10])
        self.assertEqual(codes[10], 429)

    def test_a_code_that_stopped_applying_comes_off_with_the_reason(self):
        self.client.post(self.url, {'code': 'SPRING'})
        PromoCode.objects.filter(pk=self.promo.pk).update(is_active=False)
        response = self.client.get(self.checkout)
        words = self.words(response)
        self.assertIn("That code isn't running at the moment.", words)
        self.assertIn('Total £15.50', words)
        self.assertContains(response, 'aria-describedby="promo-error"')
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.promo_code)

    def test_pay_takes_off_a_code_that_stopped_applying(self):
        """Nothing is charged, and the customer sees why and the new
        total before paying."""
        FakeProvider.reset()
        self.client.post(self.url, {'code': 'SPRING'})
        user = get_user_model().objects.create_user('jo@example.com',
                                                    'a-long-pw-1')
        Booking.objects.filter(pk=self.booking.pk).update(user=user)
        self.client.force_login(user)
        PromoCode.objects.filter(pk=self.promo.pk).update(
            valid_until=timezone.now() - timedelta(minutes=1))
        response = self.client.post(
            reverse('bookings:booking_pay', args=[self.booking.reference]),
            follow=True)
        self.assertRedirects(response, self.checkout)
        self.assertIn('That code has expired.', self.words(response))
        self.assertEqual(FakeProvider.sessions, {})
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.promo_code)


class PromoAtPayTests(TestCase):
    """Pay reserves a use of the code and fixes what it took off, as it
    does for the voucher and the free ticket (4.13 step 3)."""

    def setUp(self):
        FakeProvider.reset()
        self.page = test_views.TicketTypesTests('setUp')
        self.page.client = self.client
        self.page.setUp()
        self.page.submit()  # An Adult at 900p and a Child at 650p.
        self.promo = PromoCode.objects.create(code='ONCE', amount=25,
                                              max_uses=1)
        self.first = Booking.objects.get()
        self.first.promo_code = self.promo
        self.first.save()

    def pay(self, booking):
        return start_payment(booking, 'https://site/ok',
                             'https://site/back')

    def test_pay_fixes_what_the_code_took_off(self):
        session = self.pay(self.first)
        self.first.refresh_from_db()
        self.assertEqual(self.first.promo_discount_pence, 388)
        self.assertEqual(session.amount_pence, 1162)
        self.assertEqual(
            sorted(self.first.holds.values_list('price_pence', flat=True)),
            [487, 675])

    def test_two_checkouts_cant_both_take_the_last_use(self):
        """Both entered the code. The first to press Pay reserves it,
        and the second is told and charged in full."""
        seat = self.page.seats[0]
        others = [Seat.objects.create(
            screen=seat.screen, layout=seat.layout, area=seat.area,
            number=number, row_index=seat.row_index, column_index=number,
        ) for number in (8, 9)]
        second = start_booking(
            self.page.screening,
            [(others[0], self.page.types['Adult']),
             (others[1], self.page.types['Child'])], 0, 'another-tab')
        second.promo_code = self.promo
        second.save()
        self.pay(self.first)
        with self.assertRaisesMessage(PromoChanged,
                                      'That code has been used up.'):
            self.pay(second)
        second.refresh_from_db()
        self.assertIsNone(second.promo_code)
        self.assertEqual(self.pay(second).amount_pence, 1550)


class PromoShownAfterTests(TestCase):
    """A paid booking shows the promo code and what it took off, from
    what was stored at Pay, never worked out again (4.2)."""

    def setUp(self):
        page = test_views.TicketTypesTests('setUp')
        page.client = self.client
        page.setUp()
        page.submit()  # An Adult at 900p and a Child at 650p.
        self.booking = Booking.objects.get()
        self.user = get_user_model().objects.create_user(
            'customer@example.com', 'a-long-pw-1')
        self.booking.user = self.user
        self.booking.promo_code = PromoCode.objects.create(code='SPRING',
                                                           amount=25)
        self.booking.promo_discount_pence = 388
        self.booking.save()
        self.client.force_login(self.user)
        settle(self.booking, 'pi_1', 1162)

    def test_the_confirmation_and_my_bookings_show_the_code(self):
        for url in (reverse('bookings:booking_confirming',
                            args=[self.booking.reference]),
                    reverse('bookings:booking_list')):
            with self.subTest(url):
                page = text_of(self.client.get(url).content.decode())
                self.assertIn('Promo code SPRING £3.88 off tickets', page)
                self.assertIn('Total paid £11.62', page)

    def test_the_email_shows_the_code(self):
        email = OutboundEmail.objects.get(
            kind=OutboundEmail.Kind.CONFIRMATION)
        for body in (email.text_body, text_of(email.html_body)):
            with self.subTest(body=body[:20]):
                self.assertIn('Promo code SPRING: £3.88 off tickets', body)

    def test_the_data_download_includes_the_code(self):
        booking, = personal_data(self.user)['bookings']
        self.assertEqual(
            (booking['promo_code'], booking['promo_discount_pence']),
            ('SPRING', 388))

    def test_a_booking_without_a_code_has_no_promo_line(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            promo_code=None, promo_discount_pence=0)
        page = text_of(self.client.get(
            reverse('bookings:booking_list')).content.decode())
        self.assertNotIn('Promo code', page)


class PromoCodeChangesTests(TestCase):
    """Staff add and change codes through one function, which writes an
    audit entry each time (4.2, 4.9)."""

    def setUp(self):
        self.manager = get_user_model().objects.create_user(
            'manager@example.com', 'a-long-pw-1', is_staff=True)

    def test_adding_a_code_logs_it_with_the_reason(self):
        promo = save_promo(PromoCode(code='spring', amount=25),
                           self.manager, 'Spring half-term offer')
        self.assertEqual(PromoCode.objects.get().code, 'SPRING')
        entry = AuditLogEntry.objects.get()
        self.assertEqual(
            (entry.actor, entry.action_type, entry.reason),
            (self.manager, AuditLogEntry.Action.PROMO_CODE_ADDED,
             'SPRING: Spring half-term offer'))
        self.assertEqual(promo.pk, PromoCode.objects.get().pk)

    def test_changing_a_code_logs_it_as_a_change(self):
        promo = save_promo(PromoCode(code='SPRING', amount=25),
                           self.manager, 'Spring half-term offer')
        promo.is_active = False
        save_promo(promo, self.manager, 'Offer ended early')
        entry = AuditLogEntry.objects.first()
        self.assertEqual(
            (entry.action_type, entry.reason),
            (AuditLogEntry.Action.PROMO_CODE_CHANGED,
             'SPRING: Offer ended early'))
        self.assertFalse(PromoCode.objects.get().is_active)

    def test_the_ticket_types_are_saved_with_the_code(self):
        child = TicketType.objects.get_or_create(name='Child')[0]
        promo = save_promo(PromoCode(code='KIDS', amount=50), self.manager,
                           'Children half price', ticket_types=[child])
        self.assertEqual(list(promo.ticket_types.all()), [child])

    def test_a_change_without_a_reason_saves_nothing(self):
        with self.assertRaises(ValueError):
            save_promo(PromoCode(code='SPRING', amount=25), self.manager,
                       '  ')
        self.assertFalse(PromoCode.objects.exists())
        self.assertFalse(AuditLogEntry.objects.exists())


class PromoCodePermissionTests(TestCase):
    """Managers add, change and see codes. Front of house doesn't (4.9)."""

    CODENAMES = ['add_promocode', 'change_promocode', 'view_promocode']

    def held_by(self, group):
        return sorted(Group.objects.get(name=group).permissions.filter(
            codename__in=self.CODENAMES).values_list('codename', flat=True))

    def test_only_a_manager_holds_them(self):
        self.assertEqual(self.held_by('Manager'), self.CODENAMES)
        self.assertEqual(self.held_by('FrontOfHouse'), [])

    def test_a_manager_group_made_before_codes_is_given_them(self):
        """A venue's Manager group only got the permissions there were
        when it was made, so the migration adds these."""
        manager = Group.objects.get(name='Manager')
        manager.permissions.remove(*manager.permissions.filter(
            codename__in=self.CODENAMES))
        migration = import_module(
            'membership.migrations.0011_give_manager_promo_codes')
        state = MigrationLoader(connection).project_state()
        migration.give_manager_promo_codes(state.apps, None)
        self.assertEqual(self.held_by('Manager'), self.CODENAMES)


class PromoCodeListTests(TestCase):
    """Managers see every code, what it takes off, when it runs, its
    limits and how often it's been used (4.2)."""

    def setUp(self):
        self.staff = get_user_model().objects.create_user(
            'staff@example.com', 'a-long-pw-1', is_staff=True)
        self.client.force_login(self.staff)
        self.url = reverse('membership_staff:promo_codes')

    def join(self, group):
        self.staff.groups.add(Group.objects.get(name=group))

    def page(self):
        return text_of(self.client.get(self.url).content.decode())

    def test_front_of_house_cant_see_the_codes(self):
        self.join('FrontOfHouse')
        self.assertEqual(self.client.get(self.url).status_code, 403)
        menu = text_of(self.client.get(
            reverse('staff:home')).content.decode())
        self.assertNotIn('Promo codes', menu)

    def test_a_manager_sees_each_code_and_its_rules(self):
        self.join('Manager')
        film = Film.objects.create(title='Nosferatu', duration_minutes=94)
        child = TicketType.objects.get_or_create(name='Child')[0]
        spring = PromoCode.objects.create(
            code='SPRING', amount=25, max_uses=100,
            valid_until=timezone.make_aware(datetime(2027, 3, 31, 23, 59)),
            weekdays=[1, 0], members_only=True, film=film,
            max_uses_per_user=1)
        spring.ticket_types.add(child)
        PromoCode.objects.create(code='SORRY', kind=PromoCode.Kind.FIXED,
                                 amount=150, is_active=False)
        page = self.page()
        for text in ('SPRING', '25% off each ticket', 'Until 31 Mar 2027',
                     'Nosferatu', 'Child tickets', 'Monday and Tuesday',
                     'Members only', '1 per customer', '0 of 100', 'On',
                     'SORRY', '£1.50 off each ticket', 'Any time',
                     'Switched off'):
            with self.subTest(text):
                self.assertIn(text, page)
        self.assertIn('Promo codes', text_of(self.client.get(
            reverse('staff:home')).content.decode()))

    def test_uses_count_paid_bookings(self):
        """A use counts once the booking is paid, or waiting on a
        cancellation request. Pending ones aren't uses yet."""
        self.join('Manager')
        promo = PromoCode.objects.create(code='SPRING', amount=25)
        screening, _ = make_screening()
        for status in (Booking.Status.PAID,
                       Booking.Status.CANCELLATION_REQUESTED,
                       Booking.Status.PENDING, Booking.Status.CANCELLED):
            Booking.objects.create(screening=screening, status=status,
                                   promo_code=promo)
        response = self.client.get(self.url)
        self.assertEqual(response.context['promos'][0].used, 2)

    def test_a_code_for_one_showing_names_it(self):
        self.join('Manager')
        screening, _ = make_screening()
        PromoCode.objects.create(code='PREVIEW', amount=10,
                                 screening=screening)
        self.assertIn('Nosferatu, Sat 5 Dec, 19:00', self.page())

    def test_the_status_says_when_a_code_has_ended_or_not_started(self):
        """A code switched on but outside its dates doesn't work, so the
        list doesn't call it on."""
        self.join('Manager')
        now = timezone.now()
        PromoCode.objects.create(code='OLD', amount=10,
                                 valid_until=now - timedelta(days=1))
        PromoCode.objects.create(
            code='SOON', amount=10,
            valid_from=timezone.make_aware(datetime(2099, 3, 1, 9, 0)))
        PromoCode.objects.create(code='NOW', amount=10)
        PromoCode.objects.create(code='OFF', amount=10, is_active=False,
                                 valid_until=now - timedelta(days=1))
        statuses = {promo.code: promo.status for promo in
                    self.client.get(self.url).context['promos']}
        self.assertEqual(statuses, {
            'OLD': 'Ended', 'SOON': 'Starts 1 Mar 2099', 'NOW': 'On',
            'OFF': 'Switched off'})


class PromoCodeAddTests(TestCase):
    """A manager adds a code on its own page, saying why (4.2, 4.9)."""

    def setUp(self):
        self.staff = get_user_model().objects.create_user(
            'staff@example.com', 'a-long-pw-1', is_staff=True)
        self.client.force_login(self.staff)
        self.url = reverse('membership_staff:promo_code_add')
        self.form = {'code': 'spring', 'kind': 'percent', 'amount': '25',
                     'reason': 'Spring half-term offer'}

    def join(self, group):
        self.staff.groups.add(Group.objects.get(name=group))

    def post(self, **changes):
        return self.client.post(self.url, {**self.form, **changes})

    def errors(self, response):
        return text_of(response.content.decode())

    def test_front_of_house_cant_add_a_code(self):
        self.join('FrontOfHouse')
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.post().status_code, 403)
        self.assertFalse(PromoCode.objects.exists())

    def test_a_manager_adds_a_code_with_its_rules(self):
        self.join('Manager')
        film = Film.objects.create(title='Nosferatu', duration_minutes=94)
        child = TicketType.objects.get_or_create(name='Child')[0]
        response = self.post(
            kind='fixed', amount='150', valid_from='2027-03-01T00:00',
            valid_until='2027-03-31T23:59', max_uses='100',
            max_uses_per_user='1', film=film.pk, ticket_types=[child.pk],
            weekdays=['0', '1'], members_only='on', is_active='on')
        self.assertRedirects(response,
                             reverse('membership_staff:promo_codes'),
                             fetch_redirect_response=False)
        promo = PromoCode.objects.get()
        self.assertEqual(
            (promo.code, promo.kind, promo.amount, promo.max_uses,
             promo.max_uses_per_user, promo.film, promo.weekdays,
             promo.members_only, promo.is_active,
             list(promo.ticket_types.all())),
            ('SPRING', 'fixed', 150, 100, 1, film, [0, 1], True, True,
             [child]))
        self.assertEqual(timezone.localtime(promo.valid_until).day, 31)
        entry = AuditLogEntry.objects.get()
        self.assertEqual(
            (entry.action_type, entry.reason),
            (AuditLogEntry.Action.PROMO_CODE_ADDED,
             'SPRING: Spring half-term offer'))
        self.assertIn('SPRING added.', text_of(self.client.get(
            reverse('membership_staff:promo_codes')).content.decode()))

    def test_the_list_links_to_the_form_for_a_manager(self):
        self.join('Manager')
        self.assertContains(self.client.get(
            reverse('membership_staff:promo_codes')), f'href="{self.url}"')

    def test_each_mistake_is_explained(self):
        self.join('Manager')
        PromoCode.objects.create(code='SUMMER', amount=10)
        for changes, message in [
            ({'reason': ' '}, 'Say why, so the log explains it later.'),
            ({'code': ' '}, 'Enter the code customers will type.'),
            ({'code': 'summer'}, "There's already a code called SUMMER."),
            ({'amount': '0'}, 'Enter an amount of 1 or more.'),
            ({'amount': '101'}, "A percentage can't be over 100."),
            ({'valid_from': '2027-03-31T00:00',
              'valid_until': '2027-03-01T00:00'},
             'The end has to be after the start.'),
        ]:
            with self.subTest(message):
                response = self.post(**changes)
                self.assertEqual(response.status_code, 200)
                self.assertIn(message, unescape(self.errors(response)))
        self.assertEqual(PromoCode.objects.count(), 1)
        self.assertFalse(AuditLogEntry.objects.exists())


class PromoCodeChangeTests(TestCase):
    """A manager changes a code or switches it off, saying why (4.2,
    4.9)."""

    def setUp(self):
        self.staff = get_user_model().objects.create_user(
            'staff@example.com', 'a-long-pw-1', is_staff=True)
        self.client.force_login(self.staff)
        self.promo = PromoCode.objects.create(code='SPRING', amount=25)
        self.url = reverse('membership_staff:promo_code_change',
                           args=[self.promo.pk])
        self.form = {'code': 'SPRING', 'kind': 'percent', 'amount': '25',
                     'is_active': 'on', 'reason': 'Offer ended early'}

    def join(self, group):
        self.staff.groups.add(Group.objects.get(name=group))

    def test_front_of_house_cant_change_a_code(self):
        self.join('FrontOfHouse')
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, self.form).status_code,
                         403)

    def test_the_form_starts_with_the_code_as_it_is(self):
        self.join('Manager')
        response = self.client.get(self.url)
        self.assertContains(response, 'value="SPRING"')
        self.assertContains(response, 'Change SPRING')

    def test_switching_a_code_off_is_logged(self):
        self.join('Manager')
        form = {**self.form}
        del form['is_active']
        response = self.client.post(self.url, form)
        self.assertRedirects(response,
                             reverse('membership_staff:promo_codes'),
                             fetch_redirect_response=False)
        self.promo.refresh_from_db()
        self.assertFalse(self.promo.is_active)
        entry = AuditLogEntry.objects.get()
        self.assertEqual(
            (entry.action_type, entry.reason),
            (AuditLogEntry.Action.PROMO_CODE_CHANGED,
             'SPRING: Offer ended early'))
        self.assertIn('SPRING changed.', text_of(self.client.get(
            reverse('membership_staff:promo_codes')).content.decode()))

    def test_a_code_keeps_its_own_name_without_a_clash(self):
        self.join('Manager')
        response = self.client.post(self.url, {**self.form, 'amount': '30'})
        self.assertEqual(response.status_code, 302)
        self.promo.refresh_from_db()
        self.assertEqual(self.promo.amount, 30)

    def test_a_code_for_a_past_showing_can_still_be_changed(self):
        self.join('Manager')
        screening, _ = make_screening()  # Saturday 5 December 2026.
        self.assertLess(screening.date_time, timezone.now())
        self.promo.screening = screening
        self.promo.save()
        response = self.client.post(
            self.url, {**self.form, 'screening': screening.pk})
        self.assertEqual(response.status_code, 302)

    def test_the_list_links_each_code_to_its_form(self):
        self.join('Manager')
        self.assertContains(self.client.get(
            reverse('membership_staff:promo_codes')), f'href="{self.url}"')


class FreePromoLoggedTests(TestCase):
    """A 100% code is allowed, and each booking it makes free is logged
    (4.2)."""

    def setUp(self):
        FakeProvider.reset()
        page = test_views.TicketTypesTests('setUp')
        page.client = self.client
        page.setUp()
        page.submit()  # An Adult at 900p and a Child at 650p.
        self.booking = Booking.objects.get()

    def pay_with(self, amount):
        self.booking.promo_code = PromoCode.objects.create(
            code='FREE', amount=amount)
        self.booking.save()
        start_payment(self.booking, 'https://site/ok', 'https://site/back')
        self.booking.refresh_from_db()

    def test_a_booking_made_free_by_a_code_is_logged(self):
        self.pay_with(100)
        self.assertEqual(self.booking.status, Booking.Status.PAID)
        entry = AuditLogEntry.objects.get()
        self.assertEqual(
            (entry.actor.email, entry.action_type, entry.related_booking,
             entry.reason),
            ('system@regal-cinema.invalid',
             AuditLogEntry.Action.PROMO_CODE_FREE, self.booking,
             'FREE took 100% off the tickets, £15.50 in all.'))

    def test_confirming_it_again_logs_nothing_more(self):
        self.pay_with(100)
        confirm_booking(self.booking)
        self.assertEqual(AuditLogEntry.objects.count(), 1)

    def test_a_smaller_discount_isnt_logged(self):
        self.pay_with(25)
        settle(self.booking, 'pi_1', 1162)
        self.assertFalse(AuditLogEntry.objects.filter(
            action_type=AuditLogEntry.Action.PROMO_CODE_FREE).exists())
