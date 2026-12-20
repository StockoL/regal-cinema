import re

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

from bookings.models import REFERENCE_CHARACTERS

register = template.Library()

# A booking reference such as RGL-7KQ4M, or a voucher code such as
# AB9G-GT9C-WPM8, made only of the characters they're generated from.
CHARACTER = f'[{REFERENCE_CHARACTERS}]'
CODE = re.compile(
    rf'\b(?:RGL-{CHARACTER}{{5}}|{CHARACTER}{{4}}(?:-{CHARACTER}{{4}}){{2}})\b'
)


@register.filter
def keep_codes_whole(text):
    """Text with each reference and voucher code kept on one line, so a
    phone never breaks one at its hyphen. Everything else is escaped."""
    return mark_safe(CODE.sub(
        lambda match: f'<span class="nowrap">{match.group()}</span>',
        escape(text),
    ))
