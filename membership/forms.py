from django import forms
from django.db.models import Q
from django.utils import timezone

from screenings.models import Film, Screening, TicketType

from .models import PromoCode


class PromoCodeForm(forms.ModelForm):
    """A promo code as staff add or change it, with the reason the
    audit log keeps (4.2, 4.9). The checks here give a plain message
    before the database constraints are ever reached."""

    weekdays = forms.TypedMultipleChoiceField(
        choices=PromoCode.Weekday.choices, coerce=int, required=False,
        widget=forms.CheckboxSelectMultiple, label='Days',
        help_text='Leave them all clear for every day.',
    )
    reason = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 3}),
        label='Why (kept in the audit log)',
        error_messages={'required': 'Say why, so the log explains it later.'},
    )

    class Meta:
        model = PromoCode
        fields = ['code', 'kind', 'amount', 'valid_from', 'valid_until',
                  'max_uses', 'max_uses_per_user', 'film', 'screening',
                  'ticket_types', 'weekdays', 'members_only', 'is_active']
        labels = {
            'kind': 'Takes off',
            'valid_from': 'Starts',
            'valid_until': 'Ends',
            'max_uses': 'Uses in all',
            'max_uses_per_user': 'Uses per customer',
            'film': 'Only for this film',
            'screening': 'Only for this showing',
            'ticket_types': 'Only for these tickets',
            'members_only': 'Members only',
            'is_active': 'On, so customers can use it',
        }
        help_texts = {
            'code': 'Letters and numbers. Customers can type it in any '
                    'case.',
            'amount': 'A percentage, or pence off each ticket, so 150 is '
                      '£1.50.',
            'valid_from': 'Leave it empty to start now.',
            'valid_until': 'Leave it empty to run until it is switched off.',
            'max_uses': 'Leave it empty for no limit.',
            'max_uses_per_user': 'Leave it empty for no limit.',
            'ticket_types': 'Leave them all clear for every ticket.',
        }
        error_messages = {
            'code': {'required': 'Enter the code customers will type.'},
            'amount': {'required': 'Enter an amount of 1 or more.'},
        }
        widgets = {
            'kind': forms.RadioSelect,
            'valid_from': forms.DateTimeInput(attrs={'type': 'datetime-local'},
                                              format='%Y-%m-%dT%H:%M'),
            'valid_until': forms.DateTimeInput(
                attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
            'ticket_types': forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # A code keeps its film or showing when it's changed, even once
        # the film is retired or the showing has passed.
        self.fields['film'].queryset = Film.objects.filter(
            Q(is_active=True) | Q(pk=self.instance.film_id))
        self.fields['film'].empty_label = 'Any film'
        self.fields['screening'].empty_label = 'Any showing'
        self.fields['screening'].queryset = (
            Screening.objects.filter(Q(date_time__gte=timezone.now())
                                     | Q(pk=self.instance.screening_id))
            .select_related('film', 'screen').order_by('date_time'))
        self.fields['ticket_types'].queryset = TicketType.objects.all()

    def clean_code(self):
        code = ''.join(self.cleaned_data['code'].split()).upper()
        if not code:
            raise forms.ValidationError(
                'Enter the code customers will type.')
        taken = PromoCode.objects.filter(code=code).exclude(
            pk=self.instance.pk)
        if taken.exists():
            raise forms.ValidationError(
                f"There's already a code called {code}.")
        return code

    def clean_amount(self):
        amount = self.cleaned_data['amount']
        if amount < 1:
            raise forms.ValidationError('Enter an amount of 1 or more.')
        return amount

    def clean(self):
        cleaned = super().clean()
        if (cleaned.get('kind') == PromoCode.Kind.PERCENT
                and (cleaned.get('amount') or 0) > 100):
            self.add_error('amount', "A percentage can't be over 100.")
        starts, ends = cleaned.get('valid_from'), cleaned.get('valid_until')
        if starts and ends and ends <= starts:
            self.add_error('valid_until',
                           'The end has to be after the start.')
        return cleaned

    def validate_unique(self):
        """The code's uniqueness is checked in clean_code, with a
        plainer message."""
