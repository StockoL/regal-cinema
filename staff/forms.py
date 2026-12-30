from django import forms

from accounts.forms import LoginForm


class StaffLoginForm(LoginForm):
    """The staff login refuses a customer account outright, rather than
    logging it in only to turn it away (4.9)."""

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_staff:
            raise forms.ValidationError(
                'This page is only for staff accounts. Customers log in '
                'from the main site.',
                code='not_staff',
            )


class ReportRangeForm(forms.Form):
    """The dates a report covers, both included (4.28)."""

    DATE_ERRORS = {'required': 'Enter a date, such as 1 December 2026.',
                   'invalid': 'Enter a date, such as 1 December 2026.'}

    start = forms.DateField(
        label='From', error_messages=DATE_ERRORS,
        widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'))
    end = forms.DateField(
        label='To', error_messages=DATE_ERRORS,
        widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'))

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('start'), cleaned.get('end')
        if start and end and end < start:
            self.add_error('end', 'The end has to be on or after the start.')
        return cleaned
