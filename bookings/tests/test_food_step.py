from datetime import timedelta

from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking
from bookings.tests import test_views
from bookings.views import food_form
from concessions.models import Product


class FoodStepTests(TestCase):
    """The optional food and drink step, between the tickets and the
    order check (journey 3, "Browse products" and "Skip"; 4.3)."""

    def setUp(self):
        test = test_views.TicketTypesTests('setUp')
        test.client = self.client
        test.setUp()
        test.submit()
        self.booking = Booking.objects.get()
        self.url = reverse('bookings:booking_food',
                           args=[self.booking.reference])

    def test_the_menu_shows_each_product_with_its_price(self):
        Product.objects.create(name='Cola', price_pence=300,
                               category='drink')
        Product.objects.create(name='House wine, glass', price_pence=600,
                               category='drink', is_available=False)
        text = test_views.text_of(self.client.get(self.url).content.decode())
        self.assertIn('Cola £3.00', ' '.join(text.split()))
        self.assertNotIn('House wine', text)

    def test_skipping_goes_on_to_the_order_check(self):
        checkout = reverse('bookings:booking_checkout',
                           args=[self.booking.reference])
        self.assertContains(self.client.get(self.url), f'href="{checkout}"')

    def test_the_step_links_back_to_change_seats_or_tickets(self):
        seats = reverse('bookings:screening_seats',
                        args=[self.booking.screening.pk])
        response = self.client.get(self.url)
        self.assertContains(response, 'Change seats or tickets')
        self.assertContains(response, f'href="{seats}"')

    def test_choosing_quantities_saves_them_and_goes_on(self):
        cola = Product.objects.create(name='Cola', price_pence=300,
                                      category='drink')
        response = self.client.post(self.url, {f'quantity_{cola.pk}': '2',
                                               'fulfilment': 'seat'})
        self.assertRedirects(response, reverse(
            'bookings:booking_checkout', args=[self.booking.reference]
        ))
        item = self.booking.order_items.get()
        self.assertEqual((item.product, item.quantity), (cola, 2))
        page = self.client.get(self.url)
        self.assertContains(page, f'<label class="label" '
                                  f'for="quantity_{cola.pk}">Cola</label>')
        self.assertContains(page, 'value="2"')
        self.assertContains(page, 'value="seat" checked')

    def test_the_order_check_lists_the_food_and_counts_it(self):
        """An Adult at £9.00, a Child at £6.50 and two colas."""
        cola = Product.objects.create(name='Cola', price_pence=300,
                                      category='drink')
        self.client.post(self.url, {f'quantity_{cola.pk}': '2',
                                    'fulfilment': 'seat'})
        html = self.client.get(reverse(
            'bookings:booking_checkout', args=[self.booking.reference]
        )).content.decode()
        text = ' '.join(test_views.text_of(html).split())
        self.assertIn('Food and drink, brought to your seats', text)
        self.assertIn('2 × Cola £6.00', text)
        self.assertIn('Total £21.50', text)
        self.assertIn('<span aria-hidden="true">×</span>', html)

    def test_the_order_check_links_back_to_the_food(self):
        checkout = reverse('bookings:booking_checkout',
                           args=[self.booking.reference])
        self.assertNotContains(self.client.get(checkout), self.url)
        cola = Product.objects.create(name='Cola', price_pence=300,
                                      category='drink')
        self.assertContains(self.client.get(checkout),
                            f'<a href="{self.url}">Add food and drink</a>')
        self.client.post(self.url, {f'quantity_{cola.pk}': '1',
                                    'fulfilment': 'bar'})
        self.assertContains(self.client.get(checkout),
                            f'<a href="{self.url}">Change food and drink</a>')

    def test_an_age_restricted_item_says_id_is_checked(self):
        """Journey 3, "Age-restricted": on the menu and the order
        check. The note describes the quantity, so the stepper's
        button names stay short."""
        beer = Product.objects.create(name='Craft beer', price_pence=550,
                                      category='drink', min_age=18)
        note = '18+, ID checked on delivery or collection'
        html = self.client.get(self.url).content.decode()
        self.assertIn(f'<p class="field__hint" id="note_{beer.pk}">{note}'
                      f'</p>', html)
        self.assertIn(f'aria-describedby="note_{beer.pk}"', html)
        self.client.post(self.url, {f'quantity_{beer.pk}': '1',
                                    'fulfilment': 'bar'})
        html = self.client.get(reverse(
            'bookings:booking_checkout', args=[self.booking.reference]
        )).content.decode()
        text = ' '.join(test_views.text_of(html).split())
        self.assertIn(f'1 × Craft beer. {note} £5.50', text)

    def test_a_refused_order_says_why_and_keeps_what_was_typed(self):
        cola = Product.objects.create(name='Cola', price_pence=300,
                                      category='drink')
        for typed, reason in (('11', 'up to 10'), ('two', '0 to 10')):
            response = self.client.post(
                self.url, {f'quantity_{cola.pk}': typed, 'fulfilment': 'bar'}
            )
            self.assertContains(response, reason)
            self.assertContains(response, f'value="{typed}"')
        self.assertFalse(self.booking.order_items.exists())

    def test_each_quantity_sits_in_a_stepper_the_script_finds(self):
        """quantity-stepper.js adds the buttons. Without it each item
        is still a number box. The buttons are checked in a browser."""
        Product.objects.create(name='Cola', price_pence=300,
                               category='drink')
        html = self.client.get(self.url).content.decode()
        self.assertIn('src="/static/js/quantity-stepper.js" defer', html)
        self.assertRegex(html, r'<div class="quantity-stepper" '
                               r'data-quantity-stepper>\s*<input')

    def test_each_item_has_its_name_apart_from_its_price_and_stepper(self):
        """As on the wireframe: the name on the left, the price and
        stepper together on the right, dropping beneath when there's no
        room."""
        Product.objects.create(name='Cola', price_pence=300,
                               category='drink')
        html = self.client.get(self.url).content.decode()
        self.assertRegex(html, (
            r'<li class="cluster" style="--cluster-justify: '
            r'space-between;">\s*<div[^>]*>\s*<label[^>]*>Cola</label>\s*'
            r'</div>\s*<div class="cluster">\s*<strong>£3\.00</strong>\s*'
            r'<div class="quantity-stepper"'
        ))

    def test_seat_or_bar_is_asked_once_with_seat_first(self):
        html = self.client.get(self.url).content.decode()
        self.assertIn('<legend class="legend">How would you like it?', html)
        self.assertLess(html.index('value="seat" checked'),
                        html.index('value="bar"'))

    def test_only_the_bar_is_offered_when_seat_delivery_is_off(self):
        self.booking.screening.table_service_enabled = False
        self.booking.screening.save()
        html = self.client.get(self.url).content.decode()
        self.assertNotIn('value="seat"', html)
        self.assertIn('value="bar" checked', html)

    def test_once_orders_close_the_step_says_so_and_goes_on(self):
        """Journey 3, "Order cutoff"."""
        self.booking.screening.date_time = (
            timezone.now() + timedelta(minutes=60)
        )
        self.booking.screening.save()
        checkout = reverse('bookings:booking_checkout',
                           args=[self.booking.reference])
        response = self.client.get(self.url)
        self.assertContains(response, 'closed for this screening')
        self.assertContains(response, f'href="{checkout}"')
        self.assertNotContains(response, '<form')

    def test_nobody_else_can_see_the_step(self):
        self.client.logout()
        self.client.cookies.clear()
        self.assertEqual(self.client.get(self.url).status_code, 404)


class FoodFormTests(TestCase):
    """The food form both the online step and the till use, so the two
    can't drift apart. Each caller words a refusal its own way and
    keeps its own page and next step (4.3, 4.14)."""

    def setUp(self):
        test = test_views.TicketTypesTests('setUp')
        test.client = self.client
        test.setUp()
        test.submit()
        self.booking = Booking.objects.get()
        self.cola = Product.objects.create(name='Cola', price_pence=300,
                                           category='drink')

    def post(self, quantity, **options):
        request = RequestFactory().post('/', {
            f'quantity_{self.cola.pk}': quantity, 'fulfilment': 'bar',
        })
        return food_form(request, self.booking, **options)

    def test_a_saved_order_leaves_nothing_to_show(self):
        self.assertIsNone(self.post('2'))
        self.assertEqual(self.booking.order_items.get().quantity, 2)

    def test_a_refusal_is_worded_by_the_caller(self):
        context = self.post('lots', word=lambda refusal: refusal.reason)
        self.assertEqual(context['error'], 'not_a_number')
        self.assertEqual(context['chosen'], {self.cola.pk: 'lots'})
        self.assertFalse(self.booking.order_items.exists())

    def test_the_form_starts_from_the_food_already_chosen(self):
        self.post('3')
        context = food_form(RequestFactory().get('/'), self.booking)
        self.assertEqual(context['chosen'], {self.cola.pk: 3})
        self.assertEqual(context['fulfilment'], 'bar')
        self.assertEqual(context['max_each'], 10)

    def test_once_orders_close_it_says_so(self):
        self.booking.screening.date_time = (
            timezone.now() + timedelta(minutes=60)
        )
        self.booking.screening.save()
        context = food_form(RequestFactory().get('/'), self.booking)
        self.assertTrue(context['closed'])
        self.assertEqual(context['cutoff_minutes'], 90)


class TicketsLeadToFoodTests(TestCase):
    """The tickets step goes on to the food step only when there is
    something to order (journey 3, "Skip"; 4.3)."""

    def setUp(self):
        self.test = test_views.TicketTypesTests('setUp')
        self.test.client = self.client
        self.test.setUp()

    def next_step(self):
        response = self.test.submit()
        return response, Booking.objects.get().reference

    def test_with_something_on_sale_the_food_step_comes_next(self):
        Product.objects.create(name='Cola', price_pence=300,
                               category='drink')
        response, reference = self.next_step()
        self.assertRedirects(response, reverse('bookings:booking_food',
                                               args=[reference]))

    def test_with_nothing_on_sale_the_order_check_comes_next(self):
        Product.objects.create(name='Cola', price_pence=300,
                               category='drink', is_available=False)
        response, reference = self.next_step()
        self.assertRedirects(response, reverse('bookings:booking_checkout',
                                               args=[reference]))
