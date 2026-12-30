from django import forms

from .models import Film
from .tmdb.review import KEEP_OURS, KEEP_TMDB, USE_NEW


class FilmSearchForm(forms.Form):
    title = forms.CharField(
        label='Title', max_length=100,
        error_messages={'required': 'Enter a title to search for.'})


RATING_SOURCE_HELP = ("A film the BBFC hasn't classified can go without a "
                      'rating.')


def check_rating(form, rating, source, certificates):
    """A rating is needed unless the BBFC hasn't classified the film, and
    one said to be from TMDb has to be one TMDb lists for the UK (4.15)."""
    if form.has_error('age_rating'):
        return
    if not rating and source != Film.RatingSource.UNCLASSIFIED:
        form.add_error('age_rating', 'Choose the UK age rating.')
    if (rating and source == Film.RatingSource.TMDB
            and rating not in certificates):
        form.add_error('age_rating_source', (
            f"TMDb doesn't list {rating} for the UK, so that rating "
            "can't be from TMDb."))


class FilmReviewForm(forms.Form):
    """A film from TMDb, checked by staff before it's saved. The rating
    and where it comes from have to be chosen, as TMDb's certificate is
    only advice. Only a film the BBFC hasn't classified can go without
    a rating (4.15)."""

    title = forms.CharField(max_length=200)
    synopsis = forms.CharField(widget=forms.Textarea, required=False)
    duration_minutes = forms.IntegerField(
        label='Runtime in minutes', min_value=1,
        error_messages={'required': 'Enter the runtime in minutes.'})
    age_rating = forms.ChoiceField(
        label='UK age rating', required=False,
        choices=[('', 'Choose a rating')] + Film.AgeRating.choices)
    age_rating_source = forms.ChoiceField(
        label='Where the rating comes from', widget=forms.RadioSelect,
        choices=Film.RatingSource.choices, help_text=RATING_SOURCE_HELP,
        error_messages={'required': 'Choose where the rating comes from.'})
    content_advice = forms.CharField(
        max_length=200, required=False,
        help_text='Shown with the rating, such as "Includes themes of '
                  'abuse". Leave it empty if there is none.')
    trailer_key = forms.ChoiceField(
        label='Trailer', widget=forms.RadioSelect, required=False)
    is_active = forms.BooleanField(label='On sale', required=False)

    def __init__(self, *args, trailers, rating_note, certificates,
                 **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['trailer_key'].choices = trailers
        self.fields['age_rating'].help_text = rating_note
        self.certificates = certificates

    def clean(self):
        cleaned = super().clean()
        check_rating(self, cleaned.get('age_rating'),
                     cleaned.get('age_rating_source'), self.certificates)
        return cleaned


class FilmRefreshForm(forms.Form):
    """What to keep of a film already saved, where TMDb's answer doesn't
    match it: TMDb's new version, the old one as TMDb's, or the old one
    as ours. Each starts on how it's recorded now, so saving without
    touching anything changes nothing, but one nobody knows about has to
    be chosen. So does where the rating comes from, for a new rating or
    if nobody knows (4.15)."""

    trailer_key = forms.ChoiceField(
        label='Trailer', widget=forms.RadioSelect,
        error_messages={'required': 'Choose a trailer, or no trailer.'})
    age_rating = forms.ChoiceField(
        label='UK age rating', required=False,
        choices=[('', 'Choose a rating')] + Film.AgeRating.choices)
    age_rating_source = forms.ChoiceField(
        label='Where the rating comes from', widget=forms.RadioSelect,
        help_text=RATING_SOURCE_HELP,
        error_messages={'required': 'Choose where the rating comes from.'})

    def __init__(self, *args, takeable, trailers, rating_note,
                 certificates, film, **kwargs):
        super().__init__(*args, **kwargs)
        taken = {
            f'take_{field}': forms.ChoiceField(
                label=label, widget=forms.RadioSelect,
                choices=([(USE_NEW, "Use TMDb's new version")]
                         if has_new else [])
                + ([(KEEP_TMDB, 'Keep the existing TMDb text'),
                    (KEEP_OURS, 'Keep ours: written by our staff')]
                   if has_now else [(KEEP_OURS, 'Leave it empty')]),
                error_messages={
                    'required': f'Choose which {label.lower()} to keep.'})
            for field, label, has_now, has_new in takeable
        }
        self.fields = {**taken, **self.fields}
        self.fields['trailer_key'].choices = trailers
        self.fields['age_rating'].help_text = rating_note
        self.certificates, self.film = certificates, film
        sources = Film.RatingSource.choices
        if film.age_rating_source:
            sources = [('keep', 'Keep as it is '
                        f'({film.get_age_rating_source_display()})')] + sources
        self.fields['age_rating_source'].choices = sources

    def clean(self):
        cleaned = super().clean()
        rating = cleaned.get('age_rating')
        source = cleaned.get('age_rating_source')
        if source == 'keep':
            if rating != self.film.age_rating:
                self.add_error('age_rating_source', 'The rating has '
                               'changed, so choose where it comes from.')
                return cleaned
            source = self.film.age_rating_source
        check_rating(self, rating, source, self.certificates)
        return cleaned
