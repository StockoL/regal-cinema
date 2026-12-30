import logging
import re
from pathlib import Path

from django.conf import settings as django_settings
from django.contrib import messages
from django.contrib.messages.storage.base import Message
from django.contrib.staticfiles import finders
from django.core.cache import caches
from django.db import connection
from django.http import HttpResponse
from django.template.loader import get_template, render_to_string
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.views.defaults import server_error
from django_looseleaf import tokens

from regal.email_config import email_settings
from regal.ratelimit import rate_limit
from venue.models import VenueSettings


class HealthCheckTests(TestCase):
    """The page cron-job.org requests to keep the Render service awake."""

    def test_returns_ok(self):
        response = self.client.get(reverse('health'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'ok')

    def test_does_not_touch_the_database(self):
        """A database query on every ping would keep Neon's free compute
        running around the clock."""
        with self.assertNumQueries(0):
            self.client.get(reverse('health'))

    def test_rejects_post(self):
        response = self.client.post(reverse('health'))
        self.assertEqual(response.status_code, 405)

    @override_settings(DEBUG=False)
    def test_works_with_debug_off(self):
        response = self.client.get(reverse('health'))
        self.assertEqual(response.status_code, 200)


class TableTests(TestCase):
    """On a phone a wide table scrolls by itself, never the whole page,
    and a keyboard can reach it to scroll it (4.17)."""

    def test_every_table_is_in_its_own_scrolling_region(self):
        found = 0
        for path in django_settings.BASE_DIR.glob('*/templates/**/*.html'):
            html = path.read_text(encoding='utf-8')
            for before, table in re.findall(
                r'([^\n]*)\n\s*<table class="table">(.*?)</table>', html, re.S,
            ):
                found += 1
                with self.subTest(template=path.name, table=found):
                    # The label's id may come from a variable, in a
                    # partial used for more than one table.
                    self.assertRegex(before, (
                        '<div class="table-wrapper" role="region" '
                        r'aria-labelledby="([a-z-]+|\{\{ [a-z_]+ \}\})" '
                        'tabindex="0">'
                    ))
                    # Hidden text is taken out of the wrapper's flow, so
                    # it widens the page instead.
                    self.assertNotIn('visually-hidden', table)
        self.assertGreater(found, 0)


class NoticeTests(TestCase):
    """Each notice names its status in words, so the colour is never
    the only sign (4.17)."""

    def test_every_notice_names_its_status_in_words(self):
        """The messages after an action come from LooseLeaf's tag, not
        these templates."""
        found = 0
        root = django_settings.BASE_DIR
        paths = [*root.glob('templates/**/*.html'),
                 *root.glob('*/templates/**/*.html')]
        for path in paths:
            html = path.read_text(encoding='utf-8')
            for status, after in re.findall(
                r'<div class="alert[^"]*" data-status="(\w+)"[^>]*>\s*'
                r'([^\n]*)', html,
            ):
                found += 1
                with self.subTest(template=path.name, notice=found):
                    self.assertTrue(after.startswith(
                        "{% include '_alert_status.html' with "
                        f"status='{status}' %}}"
                    ), after)
        self.assertGreater(found, 9)

    def test_messages_after_an_action_name_their_status_too(self):
        """The site's own template, as LooseLeaf's tag has no room for
        the word. A problem is announced at once; the rest politely."""
        levels = [(messages.SUCCESS, 'success', 'Done', 'status'),
                  (messages.INFO, 'info', 'Note', 'status'),
                  (messages.WARNING, 'warning', 'Warning', 'status'),
                  (messages.ERROR, 'danger', 'Problem', 'alert')]
        for level, status, word, role in levels:
            with self.subTest(status=status):
                html = render_to_string('_messages.html', {
                    'messages': [Message(level, 'Online sales are on.')],
                })
                self.assertIn(
                    f'class="alert flow" data-status="{status}" '
                    f'role="{role}"', html,
                )
                self.assertInHTML(
                    f'<p class="alert__status">{word}</p>', html
                )
                self.assertIn('Online sales are on.', html)
                self.assertIn('class="alert__close"', html)

    def test_every_page_uses_the_sites_messages(self):
        base = (django_settings.BASE_DIR / 'templates/base.html').read_text(
            encoding='utf-8')
        self.assertIn("{% include '_messages.html' %}", base)
        self.assertNotIn('ll_messages', base)

    def test_each_status_has_its_own_word(self):
        words = {'info': 'Note', 'success': 'Done', 'warning': 'Warning',
                 'danger': 'Problem'}
        for status, word in words.items():
            with self.subTest(status=status):
                self.assertHTMLEqual(
                    render_to_string('_alert_status.html',
                                     {'status': status}),
                    f'<p class="alert__status">{word}</p>',
                )


class ClockTests(TestCase):
    """Times use the 24-hour clock on every page and in every email, so
    an evening showing can't be read as a morning one."""

    def test_every_time_is_on_the_24_hour_clock(self):
        found = 0
        for pattern in ('templates/**/*', '*/templates/**/*'):
            for path in django_settings.BASE_DIR.glob(pattern):
                if path.suffix not in ('.html', '.txt'):
                    continue
                text = path.read_text(encoding='utf-8')
                # A bare |time uses Django's British format, "7:30 p.m."
                self.assertNotRegex(text, r'\|time(?!:)', path.name)
                for given in re.findall(r'\|(?:time|date):"([^"]*)"', text):
                    with self.subTest(template=path.name, given=given):
                        self.assertNotRegex(given, '[aAfghP]')
                        found += 'H:i' in given
        self.assertGreater(found, 0)


class OutsideLinkTests(TestCase):
    """A link to another site opens in a new tab, so nobody loses their
    place here, and says so in words (WCAG technique G201)."""

    def test_every_outside_link_opens_a_new_tab_and_says_so(self):
        links = []
        for path in django_settings.BASE_DIR.glob('**/templates/**/*.html'):
            if '.venv' in path.parts or 'emails' in path.parts:
                continue
            links += re.findall(r'<a\b[^>]*href="https?://.*?</a>',
                                path.read_text(encoding='utf-8'), re.DOTALL)
        self.assertGreaterEqual(len(links), 3)
        for link in links:
            with self.subTest(link=link):
                self.assertIn('target="_blank"', link)
                self.assertIn('(opens in a new tab)', link)


class FooterTests(TestCase):
    """The footer gives the box office's details from the venue settings,
    so a venue changes them in one place (4.23)."""

    def test_the_footer_phone_comes_from_the_settings(self):
        VenueSettings.objects.filter(pk=1).update(phone='01632 960 999')
        response = self.client.get(reverse('screenings:screening_list'))
        self.assertContains(response, '<a href="tel:01632960999">'
                                      '01632 960 999</a>', html=True)

    def test_it_gives_the_hours_and_address_once_they_are_set(self):
        url = reverse('screenings:screening_list')
        before = self.client.get(url)
        self.assertNotContains(before, 'Opening hours')
        self.assertNotContains(before, '<address')
        VenueSettings.objects.filter(pk=1).update(
            opening_hours='Daily from 11:00\nto the last film',
            address='1 Example Street\nSampleton',
        )
        after = self.client.get(url)
        self.assertContains(after, 'Daily from 11:00<br>to the last film')
        self.assertContains(after, '1 Example Street<br>Sampleton')

    def test_it_credits_tmdb_as_its_terms_ask(self):
        """Film details and posters come from TMDb, whose terms ask for
        this notice and its logo, less prominent than the site's own
        (4.15)."""
        response = self.client.get(reverse('screenings:screening_list'))
        self.assertContains(
            response, 'This website uses TMDB and the TMDB APIs but is not '
                      'endorsed, certified, or otherwise approved by TMDB.')
        self.assertContains(response, 'img/tmdb-logo')
        self.assertContains(response, 'alt="TMDB"')


class MissingPageTests(TestCase):
    """An address that doesn't exist says so and gives a way on, rather
    than leaving people to the Back button."""

    def test_it_offers_a_way_back_to_whats_on(self):
        response = self.client.get('/nothing-here/')
        self.assertContains(response, '<h1>Page not found</h1>',
                            status_code=404)
        self.assertContains(response, """See what's on</a>""",
                            status_code=404)
        self.assertContains(response, 'aria-label="Main"', status_code=404)

    def test_a_film_that_has_gone_gets_the_same_page(self):
        self.assertContains(self.client.get('/films/gone/'),
                            'Page not found', status_code=404)


class ServerErrorPageTests(TestCase):
    """What people see when the site itself fails, which may be because
    the database has (4.17, errors in text)."""

    def setUp(self):
        with self.assertNumQueries(0):
            self.response = server_error(RequestFactory().get('/'))
        self.page = self.response.content.decode()

    def test_it_says_what_to_do_without_the_database(self):
        self.assertEqual(self.response.status_code, 500)
        self.assertInHTML('<h1>Something went wrong</h1>', self.page)
        self.assertIn('before paying again', self.page)

    def test_it_has_no_menu_as_it_cant_tell_who_is_logged_in(self):
        self.assertNotIn('aria-label="Main"', self.page)
        self.assertNotIn('Log in', self.page)

    def test_its_phone_number_is_the_settings_default(self):
        """It can't read the settings, so the number is written in."""
        phone = VenueSettings._meta.get_field('phone').default
        link = f'<a href="tel:{phone.replace(" ", "")}">{phone}</a>'
        self.assertInHTML(link, self.page)


class PrivacyPageTests(TestCase):
    """What the site holds, why, for how long and who else sees it, in
    plain English (journey 7; architecture 4.30)."""

    url = '/privacy/'

    def setUp(self):
        self.response = self.client.get(self.url)

    def test_the_address(self):
        self.assertEqual(reverse('privacy'), self.url)
        self.assertEqual(self.response.status_code, 200)

    def test_every_page_links_to_it(self):
        page = self.client.get(reverse('screenings:screening_list'))
        self.assertContains(page, f'href="{self.url}"')

    def test_it_names_who_processes_the_data(self):
        for name in ('Stripe', 'Gmail', 'Render', 'Neon', 'Frankfurt',
                     'TMDb'):
            with self.subTest(name=name):
                self.assertContains(self.response, name)

    def test_it_states_each_retention_period(self):
        """The same periods the scheduled job enforces (4.32)."""
        for period in ('six years after the screening', '90 days',
                       'two weeks', 'seven days'):
            with self.subTest(period=period):
                self.assertContains(self.response, period)

    def test_it_says_where_to_download_or_delete(self):
        link = f'<a href="{reverse("bookings:booking_list")}">My bookings</a>'
        self.assertContains(self.response, f'you can go to {link}')

    def test_it_says_why_there_is_no_cookie_banner(self):
        self.assertContains(self.response, 'no cookie banner')
        self.assertContains(self.response, 'no analytics')


@override_settings(SCHEDULED_TASK_TOKEN='a-long-random-token')
class ScheduledTaskTests(TestCase):
    """The one address cron-job.org calls to run the scheduled work,
    which needs the secret token (architecture 4.32)."""

    url = '/tasks/run/'

    def run_tasks(self, token='a-long-random-token'):
        return self.client.post(self.url,
                                HTTP_AUTHORIZATION=f'Bearer {token}')

    def test_the_address(self):
        self.assertEqual(reverse('scheduled_tasks'), self.url)

    def test_the_right_token_runs_reconcile_pending(self):
        response = self.run_tasks()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/plain')
        self.assertContains(response, 'Checked 0 stuck payments')

    def test_a_wrong_or_missing_token_is_refused(self):
        self.assertEqual(self.run_tasks('a-guess').status_code, 403)
        self.assertEqual(self.client.post(self.url).status_code, 403)

    def test_with_no_token_set_nothing_can_run_it(self):
        with self.settings(SCHEDULED_TASK_TOKEN=''):
            self.assertEqual(self.run_tasks('').status_code, 403)

    def test_only_a_post_runs_it(self):
        response = self.client.get(
            self.url, HTTP_AUTHORIZATION='Bearer a-long-random-token',
        )
        self.assertEqual(response.status_code, 405)


class LoggingSettingsTests(TestCase):
    """The site's own log lines, such as what the scheduled work did,
    reach the console, which is where Render collects its logs."""

    def test_the_sites_own_info_lines_reach_the_console(self):
        for name in ('regal.views', 'bookings.emails', 'payments.fake'):
            with self.subTest(name=name):
                logger = logging.getLogger(name)
                self.assertEqual(logger.getEffectiveLevel(), logging.INFO)
                app = logging.getLogger(name.split('.')[0])
                self.assertTrue(any(
                    isinstance(handler, logging.StreamHandler)
                    for handler in app.handlers
                ))

    def test_the_test_run_keeps_them_quiet(self):
        """A test that makes an email fail on purpose shouldn't fill
        the test output with its warning or traceback."""
        logger = logging.getLogger('bookings.emails')
        self.assertFalse(logger.isEnabledFor(logging.ERROR))
        self.assertTrue(logger.isEnabledFor(logging.CRITICAL))


class PageHeadingTests(TestCase):
    """Every customer page opens with its heading and the brass rule,
    as the approved designs do (docs/ux_design.md, Headings)."""

    TEMPLATES = [
        'bookings/screening_seats.html',
        'bookings/screening_tickets.html',
        'bookings/booking_food.html',
        'bookings/booking_checkout.html',
        'bookings/booking_confirming.html',
        'bookings/screening_cancelled.html',
        'bookings/booking_list.html',
        'bookings/cancellation_request.html',
        'accounts/login.html',
        'accounts/register.html',
        'accounts/password_reset_form.html',
        'accounts/password_reset_done.html',
        'accounts/password_reset_confirm.html',
        'accounts/password_reset_complete.html',
        'accounts/verify_email_result.html',
        'accounts/delete_account.html',
        'privacy.html',
        '404.html',
        '429.html',
        '500.html',
    ]

    def test_each_heading_has_the_rule(self):
        heading = re.compile(
            r'<div class="heading-rule">\s*<h1[^>]*>.*?</h1>\s*'
            r'<span class="heading-rule__line" aria-hidden="true"></span>'
            r'\s*</div>', re.S,
        )
        for name in self.TEMPLATES:
            with self.subTest(template=name):
                source = Path(get_template(name).origin.name).read_text(
                    encoding='utf-8'
                )
                self.assertGreater(source.count('<h1'), 0)
                self.assertEqual(
                    len(heading.findall(source)), source.count('<h1')
                )


class StylesheetTests(TestCase):
    """LooseLeaf UI first, then this project's own styles in LooseLeaf's
    cascade layers, with colours that keep WCAG AA contrast
    (architecture 4.17, 4.24)."""

    def test_pages_load_looseleaf_then_the_projects_styles(self):
        html = self.client.get('/').content.decode()
        looseleaf = html.index('href="/static/looseleaf/looseleaf.css"')
        project = html.index('href="/static/css/main.css"')
        self.assertLess(looseleaf, project)

    def test_every_import_in_main_css_exists(self):
        imports = re.findall(
            r'@import url\("([^"]+)"\)', read_css('main.css')
        )
        for path in imports:
            with self.subTest(path=path):
                self.assertIsNotNone(finders.find(f'css/{path}'))

    def test_every_image_and_font_the_styles_use_exists(self):
        """A missing one only shows as a gap in the browser, then stops
        the deploy, where every static file is given a hashed name."""
        root = Path(finders.find('css'))
        found = 0
        for path in root.rglob('*.css'):
            css = path.read_text(encoding='utf-8')
            for url in re.findall(r'url\("([^"]+)"\)', css):
                found += 1
                with self.subTest(file=path.name, url=url):
                    self.assertTrue((path.parent / url).is_file())
        self.assertGreater(found, 0)

    def test_every_import_joins_one_of_looseleafs_layers(self):
        layers = {'reset', 'global', 'compositions', 'blocks', 'motion',
                  'utilities'}
        for layer in re.findall(r'layer\((\w+)\)', read_css('main.css')):
            with self.subTest(layer=layer):
                self.assertIn(layer, layers)

    def test_unstyled_lists_lose_the_browsers_indent(self):
        """LooseLeaf's reset drops the bullets from role="list" but keeps
        the browser's left padding, which indents every card and strip."""
        styles = ''.join(
            read_css(path) for path in re.findall(
                r'@import url\("([^"]+)"\) layer\(global\)',
                read_css('main.css'),
            )
        )
        self.assertIn('ul[role="list"]', styles)
        self.assertIn('padding-inline-start: 0', styles)
        # Nor the browser's margin, which pushed a list down inside a
        # table cell. Flow spacing still adds space between siblings.
        self.assertIn('margin-block: 0', styles)

    def test_printing_leaves_out_the_site_around_the_page(self):
        """A guest list goes to the door on paper (4.32), so printing
        drops the header, footer, skip link, messages and anything
        marked no-print, and prints dark text on white."""
        styles = ''.join(
            read_css(path) for path in re.findall(
                r'@import url\("([^"]+)"\) layer\(utilities\)',
                read_css('main.css'),
            )
        )
        self.assertIn('@media print', styles)
        for selector in ('.skip-link', '.navbar', 'footer', '.no-print',
                         '.alert'):
            with self.subTest(selector=selector):
                self.assertIn(selector, styles)
        self.assertIn('CanvasText', styles)
        # Without it the dark site would print black.
        self.assertIn('color-scheme: light', styles)

    def test_the_fonts_are_served_from_this_site(self):
        """Asking another company for them would hand it each visitor's
        address (4.30), so nothing in the styles may point elsewhere."""
        fonts = re.findall(r'url\("([^"]+\.woff2)"\)',
                           read_css('global/type.css'))
        self.assertEqual(len(fonts), 2)
        for font in fonts:
            with self.subTest(font=font):
                name = Path(font).name
                self.assertIsNotNone(finders.find(f'fonts/{name}'))
                # The Open Font License has to travel with the font.
                self.assertIsNotNone(finders.find(
                    f'fonts/{Path(font).stem}-OFL.txt'
                ))
        for folder in ('css', 'theme'):
            for path in Path(finders.find(folder)).rglob('*.css'):
                with self.subTest(file=path.name):
                    self.assertNotRegex(path.read_text(encoding='utf-8'),
                                        r'(https?:)?//[a-z]')

    def test_the_text_font_is_fetched_before_the_styles(self):
        """Arriving late, it made the menu jump on a narrow phone."""
        html = self.client.get('/').content.decode()
        preload = html.index('<link rel="preload" '
                             'href="/static/fonts/Jost.woff2" as="font"')
        self.assertLess(preload, html.index('looseleaf/looseleaf.css'))

    def test_every_token_used_is_defined(self):
        """A misspelt custom property fails silently in the browser."""
        defined = set()
        for name in ('looseleaf/looseleaf.css', 'theme/looseleaf-tokens.css'):
            css = Path(finders.find(name)).read_text(encoding='utf-8')
            defined |= set(re.findall(r'(--[\w-]+):', css))
        project = list(Path(finders.find('css')).rglob('*.css'))
        for path in project:
            # A block's own variables, declared with a default.
            defined |= set(re.findall(
                r'(--[\w-]+):', path.read_text(encoding='utf-8')
            ))
        for path in project:
            used = set(re.findall(
                r'var\((--[\w-]+)\)', path.read_text(encoding='utf-8')
            ))
            with self.subTest(file=path.name):
                self.assertEqual(used - defined, set())

    def test_the_palette_is_the_documented_one(self):
        """The colours named in docs/ux_design.md, the same whichever
        scheme the visitor's device asks for."""
        palette = {
            'color.surface': '#061f1a',
            'color.surface-raised': '#10342b',
            'color.text': '#f5e9d4',
            'color.link': '#e5c38a',
            'color.action': '#e5c38a',
        }
        for scheme in ('light', 'dark'):
            for name, colour in palette.items():
                with self.subTest(scheme=scheme, token=name):
                    self.assertEqual(tokens.get(name, scheme), colour)

    def test_text_colours_meet_wcag_aa_on_every_surface(self):
        text = ['color.text', 'color.text-muted', 'color.link']
        pairs = [
            (name, f'color.{surface}') for name in text
            for surface in ('surface', 'surface-raised', 'surface-sunken')
        ]
        pairs += [('color.action-text', 'color.action'),
                  ('color.action-text', 'color.action-hover'),
                  ('color.text-inverse', 'color.status-danger')]
        pairs += [
            (f'color.status-{status}-text', f'color.status-{status}-surface')
            for status in ('success', 'warning', 'danger', 'info')
        ]
        pairs += [
            (f'color.status-{status}-text', 'color.surface-raised')
            for status in ('success', 'warning', 'danger', 'info')
        ]
        pairs += [('color.text', 'color.masthead'),
                  ('color.text-muted', 'color.masthead'),
                  ('color.link', 'color.masthead')]
        self.assert_contrast(pairs, 4.5)

    def test_gold_button_text_is_readable_across_the_whole_gradient(self):
        stops = re.findall('#[0-9a-f]{6}', tokens.get('button.primary-fill'))
        self.assertGreater(len(stops), 1)
        for stop in stops:
            with self.subTest(stop=stop):
                self.assertGreaterEqual(contrast_ratio(
                    tokens.get('color.action-text'), stop
                ), 4.5)

    def test_text_stays_readable_on_every_stop_of_the_materials(self):
        """The page, header and panel gradients (docs/ux_design.md,
        Atmosphere) are only lighting, so text must pass on every colour
        they pass through."""
        css = read_css('global/material.css')
        for fill in ('page-fill', 'page-fill-compact', 'masthead-fill',
                     'panel-fill', 'control-fill', 'footer-fill'):
            value = re.search(rf'--regal-{fill}:(.*?);', css, re.S)[1]
            stops = re.findall('#[0-9a-f]{6}', value)
            self.assertGreater(len(stops), 1)
            for stop in stops:
                for text in ('color.text', 'color.text-muted', 'color.link'):
                    with self.subTest(fill=fill, stop=stop, text=text):
                        self.assertGreaterEqual(
                            contrast_ratio(tokens.get(text), stop), 4.5
                        )

    def test_a_phone_page_starts_closer_under_the_header(self):
        """The wordmark header is short, so the full region space under
        it left the heading adrift."""
        self.assertRegex(read_css('composition/region.css'), (
            r'@media \(width < 47\.5rem\) \{\s*'
            r'main > \.region:first-child \{\s*'
            r'padding-block-start: var\(--space-l\);'
        ))

    def test_public_pages_are_lit_and_staff_pages_stay_flat(self):
        """Staff work in the pages for a whole shift, so they keep the
        quieter, flat greens (docs/ux_design.md)."""
        css = read_css('global/page.css')
        for fill in ('page-fill', 'page-fill-compact'):
            with self.subTest(fill=fill):
                self.assertRegex(css, (
                    r':root:not\(\[data-area="staff"\]\) body \{\s*'
                    rf'background-image: var\(--regal-{fill}\);'
                ))

    def test_the_uplit_link_stays_readable_at_its_brightest(self):
        """REGAL-17: the light peaks at 35% gold just above the line,
        over its own dark backing, so it never depends on where the
        masthead's light falls.

        The backing fades out by 60% of the way to the light's edge, so
        it has no edges of its own. Every point along the light is
        checked over the masthead's lightest green."""
        material = read_css('global/material.css')
        backing = re.search(r'--regal-uplight-backing: (#[0-9a-f]{6})',
                            material)[1]
        masthead = re.search(r'--regal-masthead-fill:(.*?);', material,
                             re.S)[1]
        lightest = max(re.findall('#[0-9a-f]{6}', masthead),
                       key=lambda c: contrast_ratio(c, '#000000'))
        css = read_css('block/masthead.css')
        self.assertIn('65% 86% at 50% 100%', css)
        self.assertRegex(css, (
            r'radial-gradient\(\s*39% 51\.6% at 50% 100%,\s*'
            r'var\(--regal-uplight-backing\),\s*transparent\s*\)'
        ))

        gold = tokens.get('color.action')
        hover = tokens.get('color.action-hover')

        def mix(top, under, amount):
            return [amount * a + (1 - amount) * b for a, b in zip(top, under)]

        def rgb(colour):
            return [int(colour[i:i + 2], 16) for i in (1, 3, 5)]

        for step in range(101):
            out = step / 100
            if out <= 0.43:
                strength = 0.35 - 0.2 * out / 0.43
                light = mix(rgb(hover), rgb(gold), out / 0.43)
            else:
                strength = 0.15 * (1 - (out - 0.43) / 0.57)
                light = rgb(hover)
            under = mix(rgb(backing), rgb(lightest), max(0, 1 - out / 0.6))
            pixel = '#' + ''.join(
                f'{round(c):02x}' for c in mix(light, under, strength)
            )
            for text in ('color.link', 'color.focus'):
                with self.subTest(out=out, text=text):
                    self.assertGreaterEqual(
                        contrast_ratio(tokens.get(text), pixel), 4.5
                    )

    def test_the_menu_wraps_beside_the_logo_not_under_it(self):
        """More links later (membership, gift vouchers) wrap within the
        menu, so the header grows by a line rather than the menu
        dropping beneath the insignia."""
        self.assertRegex(read_css('block/masthead.css'), (
            r'@container navbar \(width >= 45rem\) \{\s*'
            r'\.navbar__menu \{\s*flex: 1 1 \d+rem;\s*'
            r'justify-content: flex-end;'
        ))

    def test_film_cards_and_dialogs_are_lit_panels(self):
        """Frame B on the public pages gets the panel gradient, whose
        stops are held to 4.5:1 above."""
        self.assertIn('background-image: var(--regal-panel-fill)',
                      read_css('block/frame-stepped.css'))

    def test_a_heading_too_long_for_its_rule_puts_the_rule_beneath(self):
        """The rule never narrows the heading: with less than 3rem to
        spare it moves to its own line under the heading."""
        css = read_css('block/heading-rule.css')
        self.assertRegex(css, (
            r'\.heading-rule \{\s*display: flex;\s*flex-wrap: wrap;'
        ))
        self.assertRegex(css, (
            r'\.heading-rule__line \{[^}]*flex: 1 0 3rem;'
        ))

    def test_every_public_page_heading_is_champagne(self):
        """One solid colour, as the approved designs set it, on every
        customer page; staff headings stay ivory."""
        self.assertRegex(read_css('global/type.css'), (
            r':root:not\(\[data-area="staff"\]\) h1 \{\s*'
            r'color: var\(--color-link\);'
        ))
        self.assertNotIn('.heading-rule h1',
                         read_css('block/heading-rule.css'))

    def test_a_heading_with_a_very_long_word_steps_down_on_a_phone(self):
        self.assertRegex(read_css('global/type.css'), (
            r'@media \(width < 47\.5rem\) \{\s*'
            r'h1\[data-fit="long"\] \{\s*'
            r'font-size: clamp\(1\.25rem, 6\.5vw, var\(--heading-1\)\);'
        ))

    def test_a_film_card_stacks_when_large_text_leaves_no_room(self):
        """At 150% or 200% text the poster, sized in rem, grows with the
        text and squeezed the details until words split. Measured in rem,
        the card stacks then, but not at normal size on a 320px phone,
        whose cards are 17rem."""
        css = read_css('block/film-card.css')
        self.assertIn('container: film-grid / inline-size;', css)
        self.assertRegex(css, (
            r'@container film-grid \(width < 16rem\) \{\s*'
            r'\.film-card \{\s*flex-direction: column;'
        ))

    def test_the_film_page_stacks_its_poster_when_large_text_needs_it(self):
        css = read_css('block/film-page.css')
        self.assertIn('container: film-page / inline-size;', css)
        self.assertRegex(css, (
            r'@container film-page \(width < 16rem\) \{\s*'
            r'\.film-page__intro \{\s*'
            r'grid-template-columns: minmax\(0, 1fr\);'
        ))

    def test_row_letters_stay_in_view_when_the_seats_scroll(self):
        """On a phone the room scrolls sideways, so each row's letter
        pins to the frame's edge, and the frame keeps a focused seat
        clear of it."""
        css = read_css('block/seat-map.css')
        self.assertRegex(css, (
            r'\.seat-map__row \{[^}]*'
            r'position: sticky;\s*inset-inline-start: 0;\s*z-index: 1;'
        ))
        self.assertRegex(css, (
            r'\.seat-map-frame \{[^}]*'
            r'scroll-padding-inline-start: '
            r'calc\(var\(--seat-size\) \+ var\(--space-3xs\)\);'
        ))

    def test_stepper_buttons_are_a_comfortable_target(self):
        """Well over the 24 pixel minimum (WCAG 2.2), as they're
        pressed again and again."""
        self.assertRegex(read_css('block/quantity-stepper.css'), (
            r'\.quantity-stepper__button \{[^}]*'
            r'min-inline-size: 2\.75rem;\s*min-block-size: 2\.75rem;'
        ))

    def test_the_steppers_box_drops_the_browsers_arrows_once_ready(self):
        """The browser's own arrows took the room the digit needed.
        Once the script adds its buttons they go. Without it they stay,
        as the only way to step with a mouse."""
        css = read_css('block/quantity-stepper.css')
        self.assertRegex(css, (
            r'\.quantity-stepper\[data-ready\] \.input \{[^}]*'
            r'appearance: textfield;'
        ))
        self.assertRegex(css, (
            r'\.quantity-stepper\[data-ready\] '
            r'\.input::-webkit-inner-spin-button[^{]*\{\s*'
            r'appearance: none;'
        ))

    def test_film_titles_are_never_hyphenated_by_the_browser(self):
        """A long title breaks between words, and a hyphen the title
        doesn't have would misspell it."""
        css = read_css('block/film-card.css')
        self.assertNotIn('hyphens', css)
        self.assertIn('overflow-wrap: break-word', css)

    def test_a_focused_title_rings_its_whole_card(self):
        """The card is the link, so focus rings the card in one clean
        rectangle rather than tracing a title over several lines. A
        browser without :has() keeps the ring on the title."""
        self.assertRegex(read_css('block/film-card.css'), (
            r'@supports selector\(:has\(a\)\) \{\s*'
            r'\.film-card:has\(\.film-card__link:focus-visible\) \{\s*'
            r'outline: 3px solid var\(--color-focus\);\s*'
            r'outline-offset: 3px;\s*\}\s*'
            r'\.film-card__link:focus-visible \{\s*outline: none;'
        ))

    def test_the_chosen_day_stands_out_in_high_contrast_mode(self):
        """High-contrast mode paints every day alike, so the chosen one
        takes the system's selection colours."""
        self.assertRegex(read_css('block/day-strip.css'), (
            r'@media \(forced-colors: active\) \{[^@]*'
            r'\.day-strip \.button\[aria-current="date"\] \{\s*'
            r'forced-color-adjust: none;\s*'
            r'background-color: Highlight;\s*'
            r'border-color: Highlight;\s*'
            r'color: HighlightText;'
        ))

    def test_a_closed_time_is_set_apart_by_more_than_colour(self):
        """A dashed edge marks a time that can't be booked online, as
        well as its words (4.17)."""
        css = read_css('block/showtime.css')
        self.assertIn('border: 1px dashed var(--color-border-strong)', css)
        self.assertIn('border-style: solid', css)

    def test_a_closed_showing_on_the_film_page_is_dashed(self):
        self.assertRegex(read_css('block/film-page.css'), (
            r'\.showing\[data-state="closed"\] \{\s*'
            r'border-style: dashed;'
        ))

    def test_controls_are_outlined_in_the_stronger_border(self):
        """The quiet border is for dividing lines. On a panel it's under
        the 3:1 that a text box or button needs (4.17)."""
        css = read_css('block/controls.css')
        for outline in ('--control-border', '--button-border'):
            with self.subTest(outline=outline):
                self.assertIn(
                    f'{outline}: var(--color-border-strong)', css
                )

    def test_notices_are_panels_with_a_line_in_their_status_colour(self):
        """Frame A (docs/ux_design.md, Surface): the same surface and
        edge as the panels around them, instead of a tinted fill."""
        css = read_css('block/alert.css')
        self.assertIn('--alert-bg: var(--color-surface-raised)', css)
        self.assertIn('--alert-border: var(--color-border)', css)
        for status in ('info', 'success', 'warning', 'danger'):
            with self.subTest(status=status):
                self.assertIn(
                    f'--alert-line: var(--color-status-{status}-text)', css
                )

    def test_edges_and_focus_stand_out_from_every_surface(self):
        """WCAG 2.1 asks 3:1 of whatever marks out a control (4.17)."""
        self.assert_contrast([
            (name, f'color.{surface}')
            for name in ('color.border-strong', 'color.focus')
            for surface in ('surface', 'surface-raised', 'surface-sunken')
        ], 3)

    def test_the_staff_colours_meet_wcag_aa(self):
        """The staff pages' own palette, held to the same contrast. A
        colour it doesn't change is the customer one."""
        staff = dict(re.findall(r'--color-([\w-]+): (#[0-9a-f]{6})',
                                read_css('global/staff.css')))
        surfaces = ('surface', 'surface-raised', 'surface-sunken',
                    'masthead')
        pairs = [(name, surface, 4.5) for surface in surfaces
                 for name in ('text', 'text-muted', 'link')]
        pairs += [(name, surface, 3) for surface in surfaces
                  for name in ('border-strong', 'focus')]
        pairs += [('action-text', 'action', 4.5),
                  ('action-text', 'action-hover', 4.5)]
        pairs += [(f'status-{status}-text', 'surface-raised', 4.5)
                  for status in ('info', 'success', 'warning', 'danger')]
        for first, second, minimum in pairs:
            with self.subTest(pair=(first, second)):
                colours = [staff.get(name) or tokens.get(f'color.{name}')
                           for name in (first, second)]
                self.assertGreaterEqual(contrast_ratio(*colours), minimum)

    def assert_contrast(self, pairs, minimum):
        for scheme in ('light', 'dark'):
            for first, second in pairs:
                with self.subTest(scheme=scheme, pair=(first, second)):
                    self.assertGreaterEqual(contrast_ratio(
                        tokens.get(first, scheme),
                        tokens.get(second, scheme),
                    ), minimum)


def read_css(path):
    return Path(finders.find(f'css/{path}')).read_text(encoding='utf-8')


def contrast_ratio(first, second):
    """WCAG 2.1 contrast ratio between two #rrggbb colours."""

    def luminance(colour):
        channels = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [
            c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
            for c in channels
        ]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    lighter, darker = sorted(
        (luminance(first), luminance(second)), reverse=True
    )
    return (lighter + 0.05) / (darker + 0.05)


class EmailSettingsTests(TestCase):
    """Email goes through Gmail only when its app password is set in the
    environment, and prints to the console otherwise, so nothing is sent
    by accident while building or testing."""

    def test_without_a_password_emails_print_to_the_console(self):
        mailer = email_settings({})['MAILERS']['default']
        self.assertEqual(
            mailer['BACKEND'],
            'django.core.mail.backends.console.EmailBackend',
        )

    def test_with_a_password_emails_go_through_gmail(self):
        mailer = email_settings({
            'EMAIL_HOST_USER': 'cinema@example.com',
            'EMAIL_HOST_PASSWORD': 'an-app-password',
        })['MAILERS']['default']
        self.assertEqual(
            mailer['BACKEND'], 'django.core.mail.backends.smtp.EmailBackend'
        )
        self.assertEqual(mailer['OPTIONS'], {
            'host': 'smtp.gmail.com',
            'port': 587,
            'use_tls': True,
            'username': 'cinema@example.com',
            'password': 'an-app-password',
        })

    def test_emails_come_from_the_cinema_by_name(self):
        settings = email_settings({'EMAIL_HOST_USER': 'cinema@example.com'})
        self.assertEqual(
            settings['DEFAULT_FROM_EMAIL'],
            'Regal Cinema <cinema@example.com>',
        )


class DatabaseSettingsTests(TestCase):
    """Neon's free plan suspends the database after a few idle minutes
    and drops open connections. A kept connection must be checked before
    reuse, or the first request after a quiet spell fails with a 500."""

    def test_kept_connections_are_checked_before_reuse(self):
        database = django_settings.DATABASES['default']
        self.assertGreater(database['CONN_MAX_AGE'], 0)
        self.assertTrue(database['CONN_HEALTH_CHECKS'])

    def test_an_unreachable_database_is_given_up_on_in_time(self):
        """The limit is for each address, and Neon gives three. All of them
        have to fail inside gunicorn's 30 seconds, or the error page never
        gets to show."""
        options = django_settings.DATABASES['default']['OPTIONS']
        self.assertLess(options['connect_timeout'] * 3, 30)


class CacheSettingsTests(TestCase):
    """Rate limits count in a cache both workers share; the layout and
    listing caches stay in each worker's memory (4.29, 4.34)."""

    def test_rate_limits_count_in_the_database(self):
        self.assertEqual(
            django_settings.CACHES['ratelimit']['BACKEND'],
            'django.core.cache.backends.db.DatabaseCache',
        )

    def test_everything_else_stays_in_each_workers_memory(self):
        self.assertEqual(
            django_settings.CACHES['default']['BACKEND'],
            'django.core.cache.backends.locmem.LocMemCache',
        )

    def test_the_deploy_makes_the_cache_table(self):
        build = (Path(django_settings.BASE_DIR) / 'build.sh').read_text()
        self.assertIn('python manage.py createcachetable', build)


@rate_limit('test', limit=2, window=60)
def limited_view(request):
    return HttpResponse('done')


class RateLimitTests(TestCase):
    """Repeated attempts are slowed with a plain 429 page, counted in
    the shared cache without keeping anyone's address (4.29)."""

    def setUp(self):
        caches['ratelimit'].clear()
        self.factory = RequestFactory()

    def post(self, address='203.0.113.7'):
        return limited_view(self.factory.post(
            '/', HTTP_X_FORWARDED_FOR=f'{address}, 10.0.0.1',
        ))

    def test_attempts_within_the_limit_go_through(self):
        self.assertEqual(self.post().status_code, 200)
        self.assertEqual(self.post().status_code, 200)

    def test_one_too_many_gets_a_plain_429_page(self):
        self.post()
        self.post()
        response = self.post()
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, 'Too many attempts', status_code=429)

    def test_each_visitor_has_their_own_count(self):
        self.post()
        self.post()
        self.assertEqual(self.post(address='198.51.100.2').status_code, 200)

    def test_only_sending_a_form_counts(self):
        for _ in range(3):
            response = limited_view(self.factory.get('/'))
        self.assertEqual(response.status_code, 200)

    def test_no_address_is_kept(self):
        self.post()
        with connection.cursor() as cursor:
            cursor.execute('SELECT cache_key FROM rate_limit_cache')
            keys = ' '.join(row[0] for row in cursor.fetchall())
        self.assertNotIn('203.0.113.7', keys)
