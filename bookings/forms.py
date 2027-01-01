from django import forms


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
