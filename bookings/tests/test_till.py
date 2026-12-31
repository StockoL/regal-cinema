from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking, SeatBooking, SeatHold
from bookings.services import seats_left, start_booking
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


class TillSummaryTests(TestCase):
    """The order summary staff read back before taking the card: seats,
    ticket types, infants and the total (journey 14; 4.14)."""

    def setUp(self):
        self.screening = screening_in(10, title='Metropolis')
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
