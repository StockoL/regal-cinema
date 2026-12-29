"""Spending a voucher at checkout (architecture 4.10, journey 5). Kept
apart from services.py, which imports from bookings, so that bookings
can use it."""
import re

from django.utils import timezone

from .models import Voucher


class VoucherRefused(Exception):
    """A code that can't be spent now, with the reason in words."""


def tidy_code(code):
    """The code as stored, from however it was typed: case, spaces and
    dashes don't matter."""
    letters = re.sub(r'[^A-Z0-9]', '', code.upper())
    return '-'.join(letters[i:i + 4] for i in range(0, len(letters), 4))


def find_voucher(code):
    """The voucher with this code if it can be spent now. Raises
    VoucherRefused saying why not."""
    code = tidy_code(code)
    if not code:
        raise VoucherRefused('Enter a voucher code.')
    voucher = Voucher.objects.filter(code=code).first()
    if voucher is None:
        raise VoucherRefused(
            "There's no voucher with that code. Check it and try again.")
    if not voucher.is_active:
        raise VoucherRefused("That voucher can't be used yet.")
    if voucher.expires_at <= timezone.now():
        when = timezone.localtime(voucher.expires_at)
        raise VoucherRefused(
            f'That voucher expired on {when.day} {when:%B %Y}.')
    if voucher.remaining_value_pence == 0:
        raise VoucherRefused('That voucher has nothing left on it.')
    return voucher
