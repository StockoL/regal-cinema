from django import forms

from .models import Film


class FilmSearchForm(forms.Form):
    title = forms.CharField(
        label='Title', max_length=100,
        error_messages={'required': 'Enter a title to search for.'})


class FilmReviewForm(forms.Form):
    """A film from TMDb, checked by staff before it's saved. The rating
    has to be chosen, as TMDb's certificate is only advice (4.15)."""

    title = forms.CharField(max_length=200)
    synopsis = forms.CharField(widget=forms.Textarea, required=False)
    duration_minutes = forms.IntegerField(
        label='Runtime in minutes', min_value=1,
        error_messages={'required': 'Enter the runtime in minutes.'})
    age_rating = forms.ChoiceField(
        label='UK age rating',
        choices=[('', 'Choose a rating')] + Film.AgeRating.choices,
        error_messages={'required': 'Choose the UK age rating.'})
    content_advice = forms.CharField(
        max_length=200, required=False,
        help_text='Shown with the rating, such as "Includes themes of '
                  'abuse". Leave it empty if there is none.')
    trailer_key = forms.ChoiceField(
        label='Trailer', widget=forms.RadioSelect, required=False)
    is_active = forms.BooleanField(label='On sale', required=False)

    def __init__(self, *args, trailers, rating_note, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['trailer_key'].choices = trailers
        self.fields['age_rating'].help_text = rating_note


class FilmRefreshForm(forms.Form):
    """Which of TMDb's changes to take for a film already saved. Nothing
    is ticked, the trailer is kept, and the confirmed rating stays chosen,
    so saving without touching anything changes nothing (4.15)."""

    trailer_key = forms.ChoiceField(
        label='Trailer', widget=forms.RadioSelect, required=False)
    age_rating = forms.ChoiceField(
        label='UK age rating',
        choices=[('', 'Choose a rating')] + Film.AgeRating.choices,
        error_messages={'required': 'Choose the UK age rating.'})

    def __init__(self, *args, takeable, trailers, keep_label, rating_note,
                 **kwargs):
        super().__init__(*args, **kwargs)
        taken = {
            f'use_{field}': forms.BooleanField(
                label=f"Use TMDb's {label.lower()}", required=False)
            for field, label in takeable
        }
        self.fields = {**taken, **self.fields}
        self.fields['trailer_key'].choices = [('keep', keep_label)] + trailers
        self.fields['age_rating'].help_text = rating_note
