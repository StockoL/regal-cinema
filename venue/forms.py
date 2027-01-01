from decimal import Decimal

from django import forms

from .models import VenueSettings
from .services import SETTINGS

# The page's groups, as in wireframe 17 (4.23).
GROUPS = [
    ('Booking', ['seat_hold_minutes', 'online_sales_close_minutes',
                 'trailer_minutes', 'turnaround_minutes',
                 'max_tickets_per_booking']),
    ('Cancellations and refunds', ['cancellation_cutoff_hours',
                                   'cancellation_fee', 'withdrawal_days']),
    ('Gift vouchers', ['gift_voucher_min_pounds', 'gift_voucher_max_pounds']),
    ('Food and drink', ['food_order_cutoff_minutes',
                        'bar_collection_minutes_before',
                        'table_service_default']),
    ('Venue details', ['phone', 'address', 'opening_hours']),
]

FEE_ERROR = 'Enter an amount in pounds, such as 1.50.'


class VenueSettingsForm(forms.ModelForm):
    """The venue settings as a Manager changes them, with the reason
    the audit log keeps (4.9, 4.23). The fee is typed in pounds and
    stored in pence. Saving goes through change_venue_settings."""

    cancellation_fee = forms.DecimalField(
        min_value=0, max_digits=6, decimal_places=2,
        label=SETTINGS['cancellation_fee_pence'][0],
        help_text='In pounds, taken off the voucher when a customer '
                  'cancels. Never taken when the venue cancels.',
        error_messages={'invalid': FEE_ERROR, 'max_decimal_places': FEE_ERROR,
                        'max_digits': FEE_ERROR, 'required': FEE_ERROR,
                        'min_value': "The fee can't be below £0.00."},
    )
    reason = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 3}),
        label='Why (kept in the audit log)',
        error_messages={'required': 'Say why, so the log explains it later.'},
    )

    class Meta:
        model = VenueSettings
        fields = [field for field in SETTINGS
                  if field != 'cancellation_fee_pence']
        labels = {field: name for field, (name, _) in SETTINGS.items()}
        help_texts = {
            'seat_hold_minutes': 'Minutes. How long chosen seats are kept, '
                                 'from 1 to 30.',
            'online_sales_close_minutes': 'Minutes before the start. 0 '
                                          'closes them at the listed start.',
            'trailer_minutes': "Minutes, added to the film's length for the "
                               'end time. The till sells until they end.',
            'turnaround_minutes': 'Minutes, added after the end time before '
                                  'the next screening can start.',
            'max_tickets_per_booking': 'Online and at the till.',
            'cancellation_cutoff_hours': 'Hours before the start. After '
                                         'that, customers phone instead.',
            'withdrawal_days': 'Days after buying an unused gift voucher or '
                               'membership that it can be refunded.',
            'gift_voucher_min_pounds': 'Whole pounds.',
            'gift_voucher_max_pounds': 'Whole pounds.',
            'food_order_cutoff_minutes': 'Minutes before the start, online '
                                         'and at the till.',
            'bar_collection_minutes_before': 'Minutes before the start that '
                                             'a bar order is ready.',
            'table_service_default': 'A screening can override it.',
            'phone': 'Shown in the footer and on the cancellation page.',
            'address': 'Shown in the footer once set. Leave it blank while '
                       'the venue is fictional.',
            'opening_hours': 'Shown in the footer and on the cancellation '
                             'page.',
        }
        error_messages = {
            field: {'required': 'Enter a whole number, 0 or more.',
                    'invalid': 'Enter a whole number, 0 or more.',
                    'min_value': 'Enter a whole number, 0 or more.'}
            for field in SETTINGS if field.endswith(
                ('_minutes', '_hours', '_days', '_pounds', '_booking',
                 '_before'))
        } | {'phone': {'required': 'Enter the box office phone number.'}}
        widgets = {
            'address': forms.Textarea(attrs={'rows': 3}),
            'opening_hours': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        pence = self.instance.cancellation_fee_pence
        self.initial['cancellation_fee'] = f'{Decimal(pence) / 100:.2f}'

    def groups(self):
        return [(heading, [self[field] for field in fields])
                for heading, fields in GROUPS]

    def changes(self):
        """The values to save, a new value for each field name."""
        changes = {field: self.cleaned_data[field]
                   for field in self.Meta.fields}
        changes['cancellation_fee_pence'] = int(
            self.cleaned_data['cancellation_fee'] * 100
        )
        return changes
