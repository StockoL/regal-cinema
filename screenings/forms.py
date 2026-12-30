from django import forms


class FilmSearchForm(forms.Form):
    title = forms.CharField(
        label='Title', max_length=100,
        error_messages={'required': 'Enter a title to search for.'})
