from django.contrib import messages
from django.contrib.messages.storage.base import Message
from django.template.loader import render_to_string
from django.test import SimpleTestCase

from bookings.templatetags.bookings_extras import keep_codes_whole


class KeepCodesWholeTests(SimpleTestCase):
    """References and voucher codes are read out or typed in, so a
    message never breaks one at its hyphen on a phone."""

    def test_a_reference_and_a_voucher_code_stay_on_one_line(self):
        self.assertEqual(
            keep_codes_whole('Approved RGL-7KQ4M. Voucher AB9G-GT9C-WPM8.'),
            'Approved <span class="nowrap">RGL-7KQ4M</span>. Voucher '
            '<span class="nowrap">AB9G-GT9C-WPM8</span>.',
        )

    def test_the_rest_of_the_message_is_escaped(self):
        self.assertEqual(
            keep_codes_whole('<b>RGL-7KQ4M</b> & co'),
            '&lt;b&gt;<span class="nowrap">RGL-7KQ4M</span>&lt;/b&gt; '
            '&amp; co',
        )

    def test_other_hyphenated_words_are_left_alone(self):
        self.assertEqual(keep_codes_whole('A drop-in, RGL-12345 and RGL-'),
                         'A drop-in, RGL-12345 and RGL-')

    def test_messages_after_an_action_use_it(self):
        html = render_to_string('_messages.html', {
            'messages': [Message(messages.SUCCESS, 'Approved RGL-7KQ4M.')],
        })
        self.assertIn('<span class="nowrap">RGL-7KQ4M</span>', html)
