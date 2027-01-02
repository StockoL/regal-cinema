from django import forms

from screenings.templatetags.screenings_extras import pounds


class CancellationRequestForm(forms.Form):
    """A customer's request to cancel. The reason is optional: staff
    decide either way (4.22)."""

    reason = forms.CharField(
        label='Reason (optional)', required=False, max_length=1000,
        widget=forms.Textarea(attrs={'rows': 4}),
    )


class CancelScreeningForm(forms.Form):
    """Why staff are cancelling a whole screening. It goes in the audit
    log and in every customer's email (4.11)."""

    reason = forms.CharField(
        label='Why (kept in the audit log and sent to customers)',
        max_length=1000, widget=forms.Textarea(attrs={'rows': 3}),
        error_messages={'required': 'Say why, so the log explains it later.'},
    )


GONE = 'Something chosen has been refunded already.'


class PartRefundForm(forms.Form):
    """The tickets and food lines a Manager refunds from a paid booking,
    each offered at what it sold for, and why (4.32). The reason stays
    in the audit log."""

    tickets = forms.TypedMultipleChoiceField(
        coerce=int, required=False, label='Tickets',
        widget=forms.CheckboxSelectMultiple,
        error_messages={'invalid_choice': GONE},
    )
    food = forms.TypedMultipleChoiceField(
        coerce=int, required=False, label='Food and drink',
        widget=forms.CheckboxSelectMultiple,
        error_messages={'invalid_choice': GONE},
    )
    reason = forms.CharField(
        label='Why (kept in the audit log, not sent to the customer)',
        max_length=1000, widget=forms.Textarea(attrs={'rows': 3}),
        error_messages={'required': 'Say why, so the log explains it later.'},
    )

    def __init__(self, *args, tickets=(), food=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['tickets'].choices = [
            (t.pk, f'{t.seat.label}, {t.ticket_type}, {pounds(t.price_pence)}')
            for t in tickets
        ]
        self.fields['food'].choices = [
            (item.pk, f'{item}, {pounds(item.charged_pence)}')
            for item in food
        ]

    def clean(self):
        cleaned = super().clean()
        if (not self.has_error('tickets') and not self.has_error('food')
                and not cleaned.get('tickets') and not cleaned.get('food')):
            raise forms.ValidationError(
                'Choose a ticket or food line to refund.')
        return cleaned
