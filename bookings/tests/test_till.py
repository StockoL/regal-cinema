import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking, OutboundEmail, SeatBooking, SeatHold
from bookings.services import (
    HoldsExpired,
    attach_customer,
    basket_lines,
    find_till_customer,
    seats_left,
    start_booking,
    take_payment_in_person,
)
from bookings.tests.test_views import text_of
from concessions.models import OrderItem, Product
from membership.models import MembershipTier, PromoCode, Voucher
from membership.tests.test_redemption import make_voucher
from screenings.models import (
    Film,
    Screen,
    Screening,
    ScreeningPrice,
    Seat,
    SeatingLayout,
    TicketClass,
    TicketType,
)
from venue.models import get_settings

User = get_user_model()


def screening_in(minutes, title='Nosferatu', **fields):
    """A two-seat screening starting this many minutes from now, on a
    screen of its own so screenings never overlap."""
    screen = Screen.objects.create(name=f'Screen {Screen.objects.count()}')
    layout = SeatingLayout.objects.create(screen=screen, name='Rows')
    screening = Screening.objects.create(
        film=Film.objects.create(title=title, duration_minutes=100),
        screen=screen, layout=layout,
        ticket_class=TicketClass.objects.get_or_create(name='Standard')[0],
        date_time=timezone.now() + timedelta(minutes=minutes), **fields,
    )
    for number in (1, 2):
        Seat.objects.create(screen=screen, layout=layout,
                            area=Seat.Area.STALLS, number=number,
                            row_index=0, column_index=number)
    return screening


class SeatsLeftTests(TestCase):
    """What the till can still sell, so staff can answer "are there
    seats?" before choosing any (4.14)."""

    def setUp(self):
        self.screening = screening_in(120)
        self.seat_1, self.seat_2 = self.screening.seats()

    def test_every_seat_is_left_when_nothing_is_sold(self):
        self.assertEqual(seats_left(self.screening), 2)

    def test_a_sold_seat_is_not_left(self):
        SeatBooking.objects.create(
            booking=Booking.objects.create(screening=self.screening),
            screening=self.screening, seat=self.seat_1,
            ticket_type=TicketType.objects.get(name='Adult'),
            price_pence=950, vat_rate_percent=20,
        )
        self.assertEqual(seats_left(self.screening), 1)

    def test_a_held_seat_is_not_left_until_the_hold_runs_out(self):
        hold = SeatHold.objects.create(
            screening=self.screening, seat=self.seat_1,
            session_key='session-a',
            ticket_type=TicketType.objects.get(name='Adult'),
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        self.assertEqual(seats_left(self.screening), 1)
        hold.expires_at = timezone.now() - timedelta(minutes=1)
        hold.save()
        self.assertEqual(seats_left(self.screening), 2)


class StartTillBookingTests(TestCase):
    """A till sale goes through the same start_booking as online, and
    says where it was made and by whom (4.14)."""

    def test_a_till_booking_records_its_channel_and_staff_member(self):
        screening = screening_in(120)
        staff = User.objects.create_user('staff@example.com', 'a-long-pw-1',
                                         is_staff=True)
        adult = TicketType.objects.get(name='Adult')
        booking = start_booking(
            screening, [(seat, adult) for seat in screening.seats()], 0,
            'staff-session', channel=Booking.Channel.IN_VENUE,
            created_by=staff,
        )
        self.assertEqual(booking.channel, Booking.Channel.IN_VENUE)
        self.assertEqual(booking.created_by, staff)
        self.assertIsNone(booking.user)
        self.assertEqual(booking.holds.count(), 2)


class TillScreeningsTests(TestCase):
    """The first step of a sale at the till: the screenings staff can
    still sell (journey 14, "In-venue booking"; architecture 4.14)."""

    def setUp(self):
        self.url = reverse('bookings_staff:till_screenings')
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(self.staff)

    def test_the_address_is_under_staff_bookings(self):
        self.assertEqual(self.url, '/staff/bookings/new/')

    def test_it_needs_the_permission_to_take_a_booking(self):
        self.staff.groups.clear()
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_a_manager_can_sell(self):
        self.staff.groups.set([Group.objects.get(name='Manager')])
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_it_lists_what_the_till_can_sell(self):
        """Online sales have closed for the first and the second is in
        its trailers, but the till can sell both."""
        self.close_online_sales(30)
        screening_in(10, title='Metropolis')
        screening_in(-10, title='Sunrise')
        response = self.client.get(self.url)
        self.assertContains(response, 'Metropolis')
        self.assertContains(response, 'Sunrise')
        self.assertContains(response, '2 left')

    def test_it_leaves_out_what_the_till_cannot_sell(self):
        screening_in(-30, title='Finished')
        screening_in(120, title='Called off', cancelled_at=timezone.now())
        screening_in(60 * 24 * 8, title='Next week')
        response = self.client.get(self.url)
        for title in ('Finished', 'Called off', 'Next week'):
            with self.subTest(title=title):
                self.assertNotContains(response, title)

    def close_online_sales(self, minutes):
        venue = get_settings()
        venue.online_sales_close_minutes = minutes
        venue.save()

    def test_it_says_whether_online_sales_are_open(self):
        self.close_online_sales(30)
        screening_in(10, title='Metropolis')
        screening_in(120, title='Sunrise')
        response = self.client.get(self.url)
        self.assertContains(response, '<td>Closed</td>', html=True)
        self.assertContains(response, '<td>Open</td>', html=True)
        venue = get_settings()
        venue.online_sales_paused = True
        venue.save()
        self.assertContains(self.client.get(self.url), '<td>Paused</td>',
                            count=2, html=True)

    def test_a_private_screening_is_sold_here_and_labelled(self):
        """Private hire seats go through the till (4.19)."""
        screening_in(120, title='Party', is_private=True)
        self.assertContains(self.client.get(self.url), 'Private')

    def test_screenings_are_grouped_by_day_in_the_venue_s_time(self):
        today = screening_in(10, title='Metropolis')
        tomorrow = screening_in(60 * 48, title='Sunrise')
        days = self.client.get(self.url).context['days']
        self.assertEqual(
            [(day['date'], [row['screening'] for row in day['rows']])
             for day in days],
            [(timezone.localdate(today.date_time), [today]),
             (timezone.localdate(tomorrow.date_time), [tomorrow])],
        )

    def test_on_a_phone_each_screening_is_one_link(self):
        """One focus stop per screening, named with its film, date and
        time, instead of a table that scrolls sideways (4.14)."""
        screening = screening_in(120, title='Metropolis')
        seats_url = reverse('bookings_staff:till_seats',
                            args=[screening.pk])
        html = self.client.get(self.url).content.decode()
        when = timezone.localtime(screening.date_time)
        link = html[html.index(f'<a class="till-screening" '
                               f'href="{seats_url}">'):]
        link = text_of(link[:link.index('</a>')])
        for words in (f'{when:%A} {when.day} {when:%B}',
                      f'{when:%H:%M}', 'Metropolis', '2 seats left',
                      'Online open'):
            with self.subTest(words=words):
                self.assertIn(words, link)

    def test_the_list_and_the_table_share_no_ids(self):
        screening_in(120, title='Metropolis')
        html = self.client.get(self.url).content.decode()
        ids = re.findall(r'\sid="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))

    def test_the_staff_menu_links_here(self):
        response = self.client.get(reverse('staff:home'))
        self.assertContains(response, f'href="{self.url}"', count=2)


class TillSeatsTests(TestCase):
    """Choosing seats at the till on the same seat map as online
    (journey 14, "In-venue booking"; architecture 4.14)."""

    def setUp(self):
        self.screening = screening_in(10, title='Metropolis')
        self.seat_1, self.seat_2 = self.screening.seats()
        self.url = reverse('bookings_staff:till_seats',
                           args=[self.screening.pk])
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(self.staff)

    def test_the_address_is_under_the_till(self):
        self.assertEqual(self.url,
                         f'/staff/bookings/new/{self.screening.pk}/seats/')

    def test_it_needs_the_permission_to_take_a_booking(self):
        self.staff.groups.clear()
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_the_screening_list_links_here(self):
        response = self.client.get(reverse('bookings_staff:till_screenings'))
        self.assertContains(response, f'href="{self.url}"')

    def test_it_shows_the_seat_map_with_sold_seats_marked(self):
        SeatBooking.objects.create(
            booking=Booking.objects.create(screening=self.screening),
            screening=self.screening, seat=self.seat_1,
            ticket_type=TicketType.objects.get(name='Adult'),
            price_pence=950, vat_rate_percent=20,
        )
        response = self.client.get(self.url)
        self.assertContains(response, 'Metropolis')
        self.assertContains(response, 'data-seat-map')
        self.assertContains(response, 'data-seat-status="sold"', count=2)
        self.assertContains(response, 'js/seat-map.js')

    def test_it_sells_after_online_sales_close_or_pause(self):
        venue = get_settings()
        venue.online_sales_close_minutes = 30
        venue.online_sales_paused = True
        venue.save()
        self.assertContains(self.client.get(self.url), 'data-seat-map')

    def test_chosen_seats_are_kept_for_the_next_step(self):
        response = self.client.post(self.url, {'seats': [self.seat_2.pk]})
        self.assertRedirects(
            response, reverse('bookings_staff:till_tickets',
                              args=[self.screening.pk]),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            self.client.session[f'till:{self.screening.pk}'],
            [self.seat_2.pk],
        )
        self.assertContains(self.client.get(self.url), 'checked', count=1)

    def test_it_asks_for_a_seat(self):
        response = self.client.post(self.url, {})
        self.assertContains(response, 'Choose at least one seat.')

    def test_a_screening_the_till_cannot_sell_goes_back_to_the_list(self):
        late = screening_in(-30, title='Finished')
        url = reverse('bookings_staff:till_seats', args=[late.pk])
        response = self.client.get(url, follow=True)
        self.assertRedirects(response,
                             reverse('bookings_staff:till_screenings'))
        self.assertContains(response, 'can no longer be sold at the till')


class TillTicketsTests(TestCase):
    """A ticket type for each seat and any infants, then the seats are
    held for the till sale (journey 14, "In-venue booking"; 4.14)."""

    def setUp(self):
        self.screening = screening_in(10, title='Metropolis')
        self.seat_1, self.seat_2 = self.screening.seats()
        self.adult = TicketType.objects.get(name='Adult')
        ScreeningPrice.objects.create(screening=self.screening,
                                      ticket_type=self.adult,
                                      price_pence=950)
        self.url = reverse('bookings_staff:till_tickets',
                           args=[self.screening.pk])
        self.seats_url = reverse('bookings_staff:till_seats',
                                 args=[self.screening.pk])
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(self.staff)
        self.client.post(self.seats_url,
                         {'seats': [self.seat_1.pk, self.seat_2.pk]})

    def submit(self, **fields):
        data = {f'type_{seat.pk}': self.adult.pk
                for seat in (self.seat_1, self.seat_2)}
        data.update(fields)
        return self.client.post(self.url, data)

    def test_the_address_is_under_the_till(self):
        self.assertEqual(self.url,
                         f'/staff/bookings/new/{self.screening.pk}/tickets/')

    def test_it_needs_the_permission_to_take_a_booking(self):
        self.staff.groups.clear()
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_it_offers_each_seat_the_screening_prices(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'Adult, £9.50', count=2)

    def test_without_seats_it_goes_back_to_the_seat_map(self):
        self.client.session.flush()
        self.client.force_login(self.staff)
        self.assertRedirects(self.client.get(self.url), self.seats_url)

    def test_it_holds_the_seats_for_the_till_sale(self):
        response = self.submit()
        booking = Booking.objects.get()
        self.assertRedirects(response, reverse(
            'bookings_staff:till_summary', args=[booking.reference]
        ))
        self.assertEqual(booking.channel, Booking.Channel.IN_VENUE)
        self.assertEqual(booking.created_by, self.staff)
        self.assertIsNone(booking.user)
        self.assertEqual(booking.holds.count(), 2)
        self.assertNotIn(f'till:{self.screening.pk}', self.client.session)

    def test_it_holds_after_online_sales_close_or_pause(self):
        venue = get_settings()
        venue.online_sales_close_minutes = 30
        venue.online_sales_paused = True
        venue.save()
        self.submit()
        self.assertEqual(Booking.objects.count(), 1)

    def test_each_seat_needs_a_ticket_type(self):
        response = self.submit(**{f'type_{self.seat_2.pk}': ''})
        self.assertContains(response, 'Choose a ticket type for each seat.')
        self.assertFalse(Booking.objects.exists())

    def test_the_basket_rules_still_apply(self):
        """Infants need a 12A film or younger (4.2): the film here has
        no rating, so the same rule as online refuses them."""
        response = self.submit(infants='1')
        self.assertContains(response, 'role="alert"')
        self.assertFalse(Booking.objects.exists())

    def test_a_seat_taken_meanwhile_goes_back_with_the_others_kept(self):
        SeatHold.objects.create(
            screening=self.screening, seat=self.seat_1,
            session_key='someone-online', ticket_type=self.adult,
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        response = self.submit()
        self.assertRedirects(response, self.seats_url)
        self.assertEqual(self.client.session[f'till:{self.screening.pk}'],
                         [self.seat_2.pk])
        self.assertFalse(Booking.objects.exists())


class HeldTillSale(TestCase):
    """A held till sale for two, an Adult and a Child, £16 in all."""

    # Minutes until the screening starts.
    starts_in = 10

    def setUp(self):
        self.screening = screening_in(self.starts_in, title='Metropolis')
        self.seat_1, self.seat_2 = self.screening.seats()
        self.adult = TicketType.objects.get(name='Adult')
        self.child = TicketType.objects.get(name='Child')
        for ticket_type, pence in ((self.adult, 950), (self.child, 650)):
            ScreeningPrice.objects.create(screening=self.screening,
                                          ticket_type=ticket_type,
                                          price_pence=pence)
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(self.staff)
        self.booking = start_booking(
            self.screening,
            [(self.seat_1, self.adult), (self.seat_2, self.child)], 0,
            'staff-session', channel=Booking.Channel.IN_VENUE,
            created_by=self.staff,
        )
        self.url = reverse('bookings_staff:till_summary',
                           args=[self.booking.reference])


class TillSummaryTests(HeldTillSale):
    """The order summary staff read back before taking the card: seats,
    ticket types, infants and the total (journey 14; 4.14)."""

    def test_the_address_is_under_the_till(self):
        self.assertEqual(
            self.url, f'/staff/bookings/new/booking/{self.booking.reference}/'
        )

    def test_it_needs_the_permission_to_take_a_booking(self):
        self.staff.groups.clear()
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_it_shows_each_seat_and_the_total(self):
        response = self.client.get(self.url)
        for words in ('Metropolis', self.booking.reference,
                      'Stalls, seat 1', 'Adult', '£9.50',
                      'Stalls, seat 2', 'Child', '£6.50', '£16.00'):
            with self.subTest(words=words):
                self.assertContains(response, words)

    def test_it_shows_infants(self):
        Booking.objects.filter(pk=self.booking.pk).update(infant_count=1)
        self.assertContains(self.client.get(self.url), '1 under 2')

    def test_an_online_booking_is_not_shown_here(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            channel=Booking.Channel.ONLINE
        )
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_seats_whose_hold_ran_out_must_be_chosen_again(self):
        self.booking.holds.update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
        response = self.client.get(self.url)
        self.assertContains(response, 'The hold on these seats ran out')
        self.assertContains(response, reverse(
            'bookings_staff:till_seats', args=[self.screening.pk]
        ))
        self.assertNotContains(response, '£16.00')


class TakePaymentInPersonTests(HeldTillSale):
    """Staff confirm a sale once the venue's card terminal approves it:
    the same confirm_booking as online, with no Stripe call (4.14)."""

    def test_the_booking_is_paid_by_card_in_person(self):
        booking = take_payment_in_person(self.booking)
        self.assertEqual(booking.status, Booking.Status.PAID)
        self.assertEqual(booking.payment_method,
                         Booking.PaymentMethod.CARD_IN_PERSON)
        self.assertEqual(booking.amount_charged_pence, 1600)
        self.assertIsNotNone(booking.paid_at)
        self.assertIsNone(booking.stripe_checkout_session_id)

    def test_the_seats_are_sold_at_their_snapshotted_prices(self):
        take_payment_in_person(self.booking)
        self.assertEqual(
            sorted(SeatBooking.objects.values_list('price_pence', flat=True)),
            [650, 950],
        )
        self.assertFalse(SeatHold.objects.exists())

    def test_a_walk_up_sale_queues_no_email(self):
        """There's no customer email to send to (4.14)."""
        take_payment_in_person(self.booking)
        self.assertFalse(OutboundEmail.objects.exists())

    def test_seats_whose_hold_ran_out_are_not_sold(self):
        self.booking.holds.update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
        with self.assertRaises(HoldsExpired):
            take_payment_in_person(self.booking)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PENDING)


class TillPayViewTests(HeldTillSale):
    """"Card payment taken" on the order summary, ending on a page with
    the reference (journey 14, "In-venue booking")."""

    def setUp(self):
        super().setUp()
        self.pay_url = reverse('bookings_staff:till_pay',
                               args=[self.booking.reference])
        self.paid_url = reverse('bookings_staff:till_paid',
                                args=[self.booking.reference])

    def test_the_summary_has_the_button(self):
        response = self.client.get(self.url)
        self.assertContains(response, f'action="{self.pay_url}"')
        self.assertContains(response, 'Card payment taken')

    def test_it_needs_the_permission_to_take_a_booking(self):
        self.staff.groups.clear()
        self.assertEqual(self.client.post(self.pay_url).status_code, 403)

    def test_it_only_takes_a_post(self):
        self.assertEqual(self.client.get(self.pay_url).status_code, 405)

    def test_it_confirms_and_shows_the_reference(self):
        response = self.client.post(self.pay_url, follow=True)
        self.assertRedirects(response, self.paid_url)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PAID)
        for words in (self.booking.reference, 'Paid by card', '£16.00',
                      'Stalls, seat 1, Adult', 'Stalls, seat 2, Child',
                      'Take another booking'):
            with self.subTest(words=words):
                self.assertContains(response, words)

    def test_pressing_it_twice_sells_the_seats_once(self):
        self.client.post(self.pay_url)
        response = self.client.post(self.pay_url)
        self.assertRedirects(response, self.paid_url)
        self.assertEqual(SeatBooking.objects.count(), 2)

    def test_a_hold_that_ran_out_goes_back_to_the_summary(self):
        self.booking.holds.update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
        response = self.client.post(self.pay_url)
        self.assertRedirects(response, self.url)
        self.assertFalse(SeatBooking.objects.exists())

    def test_the_paid_page_is_only_for_paid_till_sales(self):
        self.assertEqual(self.client.get(self.paid_url).status_code, 404)


class TillChangeSaleTests(TestCase):
    """Going back from the summary to change seats, tickets or infants
    changes the held sale, as online, rather than starting another that
    would hold the first one's seats against it (4.8 step 11; 4.14)."""

    def setUp(self):
        self.screening = screening_in(10, title='Metropolis')
        self.seat_1, self.seat_2 = self.screening.seats()
        self.adult = TicketType.objects.get(name='Adult')
        ScreeningPrice.objects.create(screening=self.screening,
                                      ticket_type=self.adult,
                                      price_pence=950)
        self.staff = User.objects.create_user('staff@example.com',
                                              'a-long-pw-1', is_staff=True)
        self.staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(self.staff)
        self.seats_url = reverse('bookings_staff:till_seats',
                                 args=[self.screening.pk])
        self.tickets_url = reverse('bookings_staff:till_tickets',
                                   args=[self.screening.pk])
        self.hold(self.seat_1)
        self.booking = Booking.objects.get()

    def hold(self, *seats):
        self.client.post(self.seats_url,
                         {'seats': [seat.pk for seat in seats]})
        return self.client.post(self.tickets_url, {
            f'type_{seat.pk}': self.adult.pk for seat in seats
        })

    def test_the_summary_links_back_to_change_the_sale(self):
        response = self.client.get(reverse('bookings_staff:till_summary',
                                           args=[self.booking.reference]))
        self.assertContains(response, f'href="{self.seats_url}"')

    def test_the_held_seats_show_as_this_sale_s_own(self):
        response = self.client.get(self.seats_url)
        self.assertContains(response, 'data-seat-status="sold"', count=1)
        self.assertContains(response, 'checked', count=1)

    def test_the_tickets_step_starts_from_what_is_held(self):
        self.client.get(self.seats_url)
        self.client.post(self.seats_url, {'seats': [self.seat_1.pk]})
        response = self.client.get(self.tickets_url)
        self.assertContains(response, f'value="{self.adult.pk}" selected')

    def test_changing_seats_changes_the_same_booking(self):
        response = self.hold(self.seat_2)
        self.assertRedirects(response, reverse(
            'bookings_staff:till_summary', args=[self.booking.reference]
        ))
        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(
            list(self.booking.holds.values_list('seat', flat=True)),
            [self.seat_2.pk],
        )

    def test_a_paid_sale_leaves_the_next_one_to_start_afresh(self):
        self.client.post(reverse('bookings_staff:till_pay',
                                 args=[self.booking.reference]))
        self.hold(self.seat_2)
        self.assertEqual(Booking.objects.count(), 2)

    def test_after_thirty_minutes_the_seats_are_chosen_again(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            created_at=timezone.now() - timedelta(minutes=31)
        )
        response = self.hold(self.seat_2)
        self.assertRedirects(response, self.seats_url,
                             fetch_redirect_response=False)
        self.assertFalse(Booking.objects.exists())


class TillCancelSaleTests(HeldTillSale):
    """A customer who walks away: the held seats go back on sale at once
    rather than when the hold runs out (4.8 step 6; 4.14)."""

    def setUp(self):
        super().setUp()
        self.cancel_url = reverse('bookings_staff:till_cancel',
                                  args=[self.booking.reference])

    def test_the_summary_has_the_button(self):
        response = self.client.get(self.url)
        self.assertContains(response, f'action="{self.cancel_url}"')
        self.assertContains(response, 'Cancel this sale')

    def test_it_needs_the_permission_to_take_a_booking(self):
        self.staff.groups.clear()
        self.assertEqual(self.client.post(self.cancel_url).status_code, 403)

    def test_it_only_takes_a_post(self):
        self.assertEqual(self.client.get(self.cancel_url).status_code, 405)

    def test_it_lets_the_seats_go(self):
        response = self.client.post(self.cancel_url, follow=True)
        self.assertRedirects(response,
                             reverse('bookings_staff:till_screenings'))
        self.assertContains(response, 'Sale cancelled. Its seats are back '
                            'on sale.')
        self.assertFalse(Booking.objects.exists())
        self.assertEqual(seats_left(self.screening), 2)

    def test_a_paid_sale_is_not_cancelled_here(self):
        take_payment_in_person(self.booking)
        self.assertEqual(self.client.post(self.cancel_url).status_code, 404)
        self.assertEqual(SeatBooking.objects.count(), 2)


class HeldSaleAndMember(HeldTillSale):
    """The held sale, and a Friend member with 10% off tickets."""

    def setUp(self):
        super().setUp()
        self.member = User.objects.create_user('jo@example.com',
                                               'a-long-pw-1')
        profile = self.member.profile
        profile.membership_tier = MembershipTier.objects.create(
            name='Friend', annual_fee_pence=3000, ticket_discount_percent=10)
        profile.membership_expires_at = timezone.now() + timedelta(days=99)
        profile.save()


class TillCustomerTests(HeldSaleAndMember):
    """A customer who wants their membership discount gives their email
    and staff attach their account to the sale (journey 14, "Member
    discount"; 4.14)."""

    def prices(self):
        holds = self.booking.holds.order_by('seat__number')
        return [price for _, price in basket_lines(self.booking, holds)]

    def test_the_address_must_match_in_full_in_any_case(self):
        self.assertEqual(find_till_customer(' JO@example.com '), self.member)
        self.assertIsNone(find_till_customer('jo@example'))
        self.assertIsNone(find_till_customer('  '))

    def test_staff_and_deactivated_accounts_are_never_found(self):
        self.assertIsNone(find_till_customer('staff@example.com'))
        self.member.is_active = False
        self.member.save()
        self.assertIsNone(find_till_customer('jo@example.com'))

    def test_attaching_a_member_gives_their_discount(self):
        attach_customer(self.booking, self.member)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.user, self.member)
        self.assertEqual(self.booking.ticket_discount_percent, 10)
        self.assertEqual(self.prices(), [855, 585])

    def test_taking_the_account_off_takes_the_discount_off(self):
        attach_customer(self.booking, self.member)
        attach_customer(self.booking, None)
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.user)
        self.assertEqual(self.prices(), [950, 650])


class TillCustomerViewTests(HeldSaleAndMember):
    """Attaching a member from the order summary (journey 14, "Member
    discount")."""

    def setUp(self):
        super().setUp()
        self.customer_url = reverse('bookings_staff:till_customer',
                                    args=[self.booking.reference])

    def test_the_summary_asks_for_their_email(self):
        response = self.client.get(self.url)
        self.assertContains(response, f'action="{self.customer_url}"')
        self.assertContains(response, 'name="email"')

    def test_it_needs_the_permission_to_take_a_booking(self):
        self.staff.groups.clear()
        response = self.client.post(self.customer_url,
                                    {'email': 'jo@example.com'})
        self.assertEqual(response.status_code, 403)

    def test_it_only_takes_a_post(self):
        self.assertEqual(self.client.get(self.customer_url).status_code, 405)

    def test_a_member_is_attached_and_the_total_drops(self):
        response = self.client.post(self.customer_url,
                                    {'email': 'JO@example.com'}, follow=True)
        self.assertRedirects(response, self.url)
        for words in ('jo@example.com', 'Friend member, 10% off tickets',
                      '£8.55', '£5.85', '£14.40'):
            with self.subTest(words=words):
                self.assertContains(response, words)

    def test_a_free_ticket_says_free_as_online(self):
        MembershipTier.objects.update(free_tickets_per_year=1)
        response = self.client.post(self.customer_url,
                                    {'email': 'jo@example.com'}, follow=True)
        self.assertContains(response, '<td>Free</td>', html=True)

    def test_an_unknown_address_says_so_beside_the_field(self):
        response = self.client.post(self.customer_url,
                                    {'email': 'sam@example.com'})
        self.assertContains(response, 'No customer account uses that '
                            'address.')
        self.assertContains(response, 'value="sam@example.com"')
        self.assertContains(response, 'aria-invalid="true"')
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.user)

    def test_the_account_can_be_taken_off(self):
        self.client.post(self.customer_url, {'email': 'jo@example.com'})
        self.client.post(self.customer_url, {'remove': 'yes'})
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.user)

    def test_a_member_s_sale_emails_them_a_confirmation(self):
        """They gave their address, so the receipt can go to it
        (4.14)."""
        self.client.post(self.customer_url, {'email': 'jo@example.com'})
        self.client.post(reverse('bookings_staff:till_pay',
                                 args=[self.booking.reference]))
        self.assertEqual(
            list(OutboundEmail.objects.values_list('recipient', flat=True)),
            ['jo@example.com'],
        )


class TillFoodTests(HeldTillSale):
    """Food and drink added to a till sale, paid with the tickets, under
    the same rules as online, including its cut-off (journey 3;
    architecture 4.3, 4.14)."""

    starts_in = 180

    def setUp(self):
        super().setUp()
        self.cola = Product.objects.create(name='Cola', price_pence=300,
                                           category='drink')
        self.food_url = reverse('bookings_staff:till_food',
                                args=[self.booking.reference])

    def test_the_summary_links_to_it(self):
        response = self.client.get(self.url)
        self.assertContains(response, f'href="{self.food_url}"')
        self.assertContains(response, 'Add food and drink')

    def test_it_needs_the_permission_to_take_a_booking(self):
        self.staff.groups.clear()
        self.assertEqual(self.client.get(self.food_url).status_code, 403)

    def test_it_offers_the_menu(self):
        response = self.client.get(self.food_url)
        self.assertContains(response, 'Cola')
        self.assertContains(response, f'name="quantity_{self.cola.pk}"')

    def test_food_goes_on_the_sale_and_the_summary(self):
        response = self.client.post(self.food_url, {
            f'quantity_{self.cola.pk}': '2', 'fulfilment': 'bar',
        }, follow=True)
        self.assertRedirects(response, self.url)
        self.assertEqual(OrderItem.objects.get().quantity, 2)
        text = text_of(response.content.decode())
        for words in ('2 × Cola', '£6.00', 'collect from the bar',
                      '£22.00', 'Change food and drink'):
            with self.subTest(words=words):
                self.assertIn(words, text)

    def test_food_sold_out_before_payment_shows_the_new_total(self):
        """The card hasn't been taken for the food that's gone, so staff
        see the reason and the new total before taking it (4.13)."""
        self.client.post(self.food_url, {
            f'quantity_{self.cola.pk}': '2', 'fulfilment': 'bar',
        })
        Product.objects.filter(pk=self.cola.pk).update(is_available=False)
        response = self.client.post(
            reverse('bookings_staff:till_pay', args=[self.booking.reference]),
            follow=True,
        )
        self.assertRedirects(response, self.url)
        self.assertContains(response, 'Cola has sold out, so it has come '
                            'off this sale.')
        self.assertNotContains(response, 'your order')
        self.assertContains(response, '£16.00')
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PENDING)

    def test_a_refused_order_says_why(self):
        response = self.client.post(self.food_url, {
            f'quantity_{self.cola.pk}': 'lots', 'fulfilment': 'bar',
        })
        self.assertContains(response, 'role="alert"')
        self.assertFalse(OrderItem.objects.exists())

    def test_seat_delivery_being_off_is_worded_for_staff(self):
        """The rule is the same as online, but staff are told what to
        choose rather than asked to collect anything (4.14)."""
        self.screening.table_service_enabled = False
        self.screening.save()
        response = self.client.post(self.food_url, {
            f'quantity_{self.cola.pk}': '1', 'fulfilment': 'seat',
        })
        self.assertContains(response, 'Seat delivery is off for this '
                            'screening. Choose collection from the bar.')
        self.assertNotContains(response, 'please collect it')

    def test_too_many_of_one_item_is_worded_for_staff(self):
        response = self.client.post(self.food_url, {
            f'quantity_{self.cola.pk}': '11', 'fulfilment': 'bar',
        })
        self.assertContains(response, 'A booking can have up to 10 of '
                            'each item.')
        self.assertNotContains(response, 'You can order')


class TillFoodClosedTests(HeldTillSale):
    """Inside the cut-off, 90 minutes before the start by default, food
    is sold over the bar instead, as for anyone online (4.3)."""

    def setUp(self):
        super().setUp()
        Product.objects.create(name='Cola', price_pence=300,
                               category='drink')
        self.food_url = reverse('bookings_staff:till_food',
                                args=[self.booking.reference])

    def test_the_summary_says_food_orders_have_closed(self):
        response = self.client.get(self.url)
        self.assertNotContains(response, f'href="{self.food_url}"')
        self.assertContains(response, 'Food and drink orders closed 90 '
                            'minutes before the start')

    def test_the_food_page_says_so_too(self):
        response = self.client.get(self.food_url)
        self.assertContains(response, 'closed')
        self.assertNotContains(response, 'name="fulfilment"')


class TillPromoTests(HeldTillSale):
    """A promo code at the till, under the same rules as online: each
    ticket takes the lower of its member and promo prices (journey 5;
    architecture 4.10, 4.14)."""

    def setUp(self):
        super().setUp()
        self.promo = PromoCode.objects.create(code='SPRING', amount=50)
        self.promo_url = reverse('bookings_staff:till_promo',
                                 args=[self.booking.reference])
        self.pay_url = reverse('bookings_staff:till_pay',
                               args=[self.booking.reference])

    def test_the_summary_asks_for_a_code(self):
        response = self.client.get(self.url)
        self.assertContains(response, f'action="{self.promo_url}"')

    def test_it_needs_the_permission_to_take_a_booking(self):
        self.staff.groups.clear()
        response = self.client.post(self.promo_url, {'code': 'SPRING'})
        self.assertEqual(response.status_code, 403)

    def test_a_code_comes_off_the_tickets(self):
        response = self.client.post(self.promo_url, {'code': 'spring'},
                                    follow=True)
        self.assertRedirects(response, self.url)
        for words in ('SPRING', '£8.00 off tickets', '£4.75', '£3.25'):
            with self.subTest(words=words):
                self.assertContains(response, words)

    def test_a_refused_code_says_why_beside_the_field(self):
        response = self.client.post(self.promo_url, {'code': 'AUTUMN'})
        self.assertContains(response, 'no promo code like that.')
        self.assertContains(response, 'value="AUTUMN"')
        self.assertContains(response, 'aria-describedby="promo-error"')

    def test_the_code_can_be_taken_off(self):
        self.client.post(self.promo_url, {'code': 'SPRING'})
        self.client.post(self.promo_url, {'remove': 'yes'})
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.promo_code)

    def test_the_sale_is_charged_at_the_promo_price(self):
        self.client.post(self.promo_url, {'code': 'SPRING'})
        self.client.post(self.pay_url)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.amount_charged_pence, 800)
        self.assertEqual(self.booking.promo_discount_pence, 800)

    def test_a_code_that_stopped_before_payment_is_taken_off(self):
        self.client.post(self.promo_url, {'code': 'SPRING'})
        PromoCode.objects.filter(pk=self.promo.pk).update(is_active=False)
        response = self.client.post(self.pay_url, follow=True)
        self.assertRedirects(response, self.url)
        self.assertContains(response, 'running at the moment')
        self.assertContains(response, '£16.00')
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PENDING)


class TillVoucherTests(HeldTillSale):
    """A voucher at the till: its balance comes off what's taken on the
    card, and only when the sale is confirmed (journey 5; architecture
    4.10 step 3, 4.13, 4.14)."""

    def setUp(self):
        super().setUp()
        self.voucher = make_voucher(initial_value_pence=1000,
                                    remaining_value_pence=1000)
        self.voucher_url = reverse('bookings_staff:till_voucher',
                                   args=[self.booking.reference])
        self.pay_url = reverse('bookings_staff:till_pay',
                               args=[self.booking.reference])

    def use_voucher(self, **extra):
        return self.client.post(self.voucher_url,
                                {'code': self.voucher.code}, **extra)

    def test_it_needs_the_permission_to_take_a_booking(self):
        self.staff.groups.clear()
        self.assertEqual(self.use_voucher().status_code, 403)

    def test_the_voucher_comes_off_what_to_take_on_the_card(self):
        response = self.use_voucher(follow=True)
        self.assertRedirects(response, self.url)
        for words in (self.voucher.code, '£10.00 off', 'Take £6.00 on the '
                      'card terminal'):
            with self.subTest(words=words):
                self.assertContains(response, words)

    def test_a_refused_voucher_says_why_beside_the_field(self):
        response = self.client.post(self.voucher_url, {'code': 'NOPE'})
        self.assertContains(response, 'no voucher with that code')
        self.assertContains(response, 'aria-describedby="voucher-error"')

    def test_the_voucher_can_be_taken_off(self):
        self.use_voucher()
        self.client.post(self.voucher_url, {'remove': 'yes'})
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.voucher_used)

    def test_its_balance_is_spent_when_the_sale_is_confirmed(self):
        self.use_voucher()
        self.voucher.refresh_from_db()
        self.assertEqual(self.voucher.remaining_value_pence, 1000)
        self.client.post(self.pay_url)
        self.booking.refresh_from_db()
        self.voucher.refresh_from_db()
        self.assertEqual(self.booking.amount_charged_pence, 600)
        self.assertEqual(self.booking.voucher_applied_pence, 1000)
        self.assertEqual(self.voucher.remaining_value_pence, 0)

    def test_a_voucher_that_covers_it_all_needs_no_card(self):
        Voucher.objects.filter(pk=self.voucher.pk).update(
            initial_value_pence=5000, remaining_value_pence=5000)
        response = self.use_voucher(follow=True)
        self.assertContains(response, 'The voucher covers it all')
        self.assertContains(response, 'Confirm the sale')
        self.client.post(self.pay_url)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PAID)
        self.assertEqual(self.booking.amount_charged_pence, 0)

    def test_a_voucher_used_up_before_payment_is_taken_off(self):
        self.use_voucher()
        Voucher.objects.filter(pk=self.voucher.pk).update(
            remaining_value_pence=0)
        response = self.client.post(self.pay_url, follow=True)
        self.assertRedirects(response, self.url)
        self.assertContains(response, 'nothing left on it')
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, Booking.Status.PENDING)


class TillPromoWordingTests(HeldSaleAndMember):
    """The till keeps the promo rules but words their outcome for staff:
    staff aren't told to log in or join (4.14)."""

    def setUp(self):
        super().setUp()
        PromoCode.objects.create(code='FRIENDS', amount=25,
                                 members_only=True)
        self.promo_url = reverse('bookings_staff:till_promo',
                                 args=[self.booking.reference])
        self.customer_url = reverse('bookings_staff:till_customer',
                                    args=[self.booking.reference])

    def test_a_members_code_asks_for_their_account(self):
        response = self.client.post(self.promo_url, {'code': 'FRIENDS'})
        self.assertContains(response, 'That code is for members. Attach '
                            'the member&#x27;s account first.')
        self.assertNotContains(response, 'Log in or join')

    def test_taking_the_account_off_says_why_the_code_went(self):
        self.client.post(self.customer_url, {'email': 'jo@example.com'})
        self.client.post(self.promo_url, {'code': 'FRIENDS'})
        self.client.post(self.customer_url, {'remove': 'yes'})
        response = self.client.get(self.url)
        self.assertContains(response, 'Attach the member&#x27;s account')
        self.booking.refresh_from_db()
        self.assertIsNone(self.booking.promo_code)

    def test_a_code_the_member_has_used_up_says_so_for_staff(self):
        PromoCode.objects.filter(code='FRIENDS').update(max_uses_per_user=1)
        Booking.objects.create(
            screening=self.screening, user=self.member,
            status=Booking.Status.PAID,
            promo_code=PromoCode.objects.get(code='FRIENDS'))
        self.client.post(self.customer_url, {'email': 'jo@example.com'})
        response = self.client.post(self.promo_url, {'code': 'FRIENDS'})
        self.assertContains(response, 'This customer has already used '
                            'this code.')


class TillBasketWordingTests(TestCase):
    """The ticket limit applies at the till as online, but staff are
    the box office, so they aren't told to call it (4.14, 4.23)."""

    def test_too_many_tickets_says_so_for_staff(self):
        staff = User.objects.create_user('staff@example.com', 'a-long-pw-1',
                                         is_staff=True)
        staff.groups.add(Group.objects.get(name='FrontOfHouse'))
        self.client.force_login(staff)
        venue = get_settings()
        venue.max_tickets_per_booking = 1
        venue.save()
        screening = screening_in(120)
        adult = TicketType.objects.get(name='Adult')
        ScreeningPrice.objects.create(screening=screening, ticket_type=adult,
                                      price_pence=950)
        seats = list(screening.seats())
        self.client.post(
            reverse('bookings_staff:till_seats', args=[screening.pk]),
            {'seats': [seat.pk for seat in seats]})
        response = self.client.post(
            reverse('bookings_staff:till_tickets', args=[screening.pk]),
            {f'type_{seat.pk}': adult.pk for seat in seats})
        self.assertContains(response, 'A booking can have up to 1 ticket. '
                            'Split a larger group into more than one '
                            'booking.')
        self.assertNotContains(response, 'call the box office')
