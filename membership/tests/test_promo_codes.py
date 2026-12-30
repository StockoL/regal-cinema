from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.utils import timezone

from bookings.models import Booking
from bookings.tests.test_holds import make_screening
from membership.models import PromoCode
from membership.promos import PromoRefused, find_promo
from screenings.models import Film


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

    def assert_refused(self, typed, reason):
        with self.assertRaises(PromoRefused) as caught:
            find_promo(typed)
        self.assertEqual(str(caught.exception), reason)

    def test_a_running_code_is_found_however_its_typed(self):
        code = PromoCode.objects.create(code='SPRING25', amount=25)
        self.assertEqual(find_promo(' spring 25 '), code)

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
