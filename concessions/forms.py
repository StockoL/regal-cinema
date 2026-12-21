from django import forms

from .models import Product, StockMovement


class StockMovementForm(forms.Form):
    """A delivery, waste or a count of the shelf, from the Food and
    drink page (4.3)."""

    Reason = StockMovement.Reason

    product = forms.ModelChoiceField(
        Product.objects.filter(is_active=True),
        error_messages={'required': 'Choose an item.',
                        'invalid_choice': 'Choose an item.'},
    )
    reason = forms.ChoiceField(
        choices=[(Reason.RESTOCK, 'A delivery'), (Reason.WASTE, 'Waste'),
                 (Reason.COUNT, 'A count of the shelf')],
        error_messages={'required': 'Choose what happened.',
                        'invalid_choice': 'Choose what happened.'},
    )
    quantity = forms.IntegerField(
        error_messages={'required': 'Enter how many as a whole number.',
                        'invalid': 'Enter how many as a whole number.'},
    )

    def clean(self):
        cleaned = super().clean()
        reason, quantity = cleaned.get('reason'), cleaned.get('quantity')
        if quantity is None or reason is None:
            return cleaned
        if reason == self.Reason.COUNT and quantity < 0:
            self.add_error('quantity', 'Enter how many are on the shelf, '
                                       '0 or more.')
        elif reason != self.Reason.COUNT and quantity < 1:
            self.add_error('quantity', 'Enter how many, 1 or more.')
        return cleaned
