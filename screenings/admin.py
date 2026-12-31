from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.forms import BaseInlineFormSet
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils.html import format_html, format_html_join

from .models import (
    Film,
    Screen,
    Screening,
    ScreeningClosedArea,
    ScreeningPrice,
    Seat,
    SeatingLayout,
    TicketClass,
    TicketType,
)
from .services import RuntimeClash, fill_prices, runtime_clashes, save_film


def screening_link(screening):
    return format_html('<a href="{}">{}</a>', reverse(
        'admin:screenings_screening_change', args=[screening.pk]), screening)


def clash_message(runtime, clashes):
    """Which showings a new runtime would make overlap, each linking
    to its own page so staff can move it (4.1)."""
    pairs = format_html_join('', '<li>{} would run into {}</li>', (
        (screening_link(screening), screening_link(other))
        for screening, other in clashes))
    return format_html(
        'With {} minutes, these showings would overlap:<ul>{}</ul>'
        'Move them, then save again.', runtime, pairs)


LATE_CLASH = ('Not saved. Another showing was scheduled while this was '
              'being saved, and the new runtime would overlap it. Check '
              'the screenings and save again.')


class FilmAdminForm(forms.ModelForm):
    # The rating the source was chosen for. A new rating needs its source
    # chosen again, so a BBFC check of the old one can't carry over (4.15).
    source_for = forms.CharField(widget=forms.HiddenInput, required=False)

    class Meta:
        model = Film
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial.setdefault('source_for', self.instance.age_rating)

    def clean(self):
        cleaned = super().clean()
        rating = cleaned.get('age_rating')
        source = cleaned.get('age_rating_source')
        if (self.instance.pk and source
                and rating != self.instance.age_rating
                and source == self.instance.age_rating_source
                and cleaned.get('source_for') != rating):
            self.data = self.data.copy()
            self.data['source_for'] = rating
            self.data['age_rating_source'] = ''
            self.add_error('age_rating_source', 'The rating has changed, '
                           'so choose where it comes from again.')
        return cleaned

    def clean_duration_minutes(self):
        runtime = self.cleaned_data['duration_minutes']
        if self.instance.pk and 'duration_minutes' in self.changed_data:
            clashes = runtime_clashes(self.instance, runtime)
            if clashes:
                raise ValidationError(clash_message(runtime, clashes))
        return runtime


@admin.register(Film)
class FilmAdmin(admin.ModelAdmin):
    form = FilmAdminForm
    list_display = ('title', 'age_rating', 'content_advice',
                    'duration_minutes', 'is_active')
    list_filter = ('is_active', 'age_rating')
    search_fields = ('title',)
    # Set by importing and refreshing from TMDb, never typed (4.15).
    readonly_fields = ('tmdb_fetched_at', 'tmdb_fields')

    def save_model(self, request, obj, form, change):
        save_film(obj)

    def changeform_view(self, request, *args, **kwargs):
        # A clash only the database caught undoes the whole save,
        # including the admin's own log entry.
        try:
            return super().changeform_view(request, *args, **kwargs)
        except RuntimeClash:
            self.message_user(request, LATE_CLASH, messages.ERROR)
            return HttpResponseRedirect(request.get_full_path())


SEAT_FIELDS = (
    'area', 'row_label', 'number', 'table_number', 'row_index',
    'column_index', 'is_wheelchair_space', 'is_companion_seat', 'is_active',
    'label_override',
)


class FixedSeatInline(admin.TabularInline):
    """Seats that appear in every layout, which is the whole circle.
    Stalls seats are edited on their layout's page."""

    model = Seat
    fields = SEAT_FIELDS
    extra = 0
    verbose_name = 'fixed seat'

    def get_queryset(self, request):
        return super().get_queryset(request).filter(layout__isnull=True)


class SeatingLayoutInline(admin.TabularInline):
    model = SeatingLayout
    fields = ('name', 'is_default')
    extra = 0
    show_change_link = True


@admin.register(Screen)
class ScreenAdmin(admin.ModelAdmin):
    list_display = ('name', 'capacity', 'is_active')
    inlines = [SeatingLayoutInline, FixedSeatInline]


class LayoutSeatFormSet(BaseInlineFormSet):
    """A seat belongs to its layout's screen, so the form doesn't ask."""

    def save_new(self, form, commit=True):
        form.instance.screen = self.instance.screen
        return super().save_new(form, commit=commit)

    def clean(self):
        super().clean()
        # Every stalls layout needs a wheelchair space (4.1). The circle
        # can't have one, so a layout is the only place to check.
        seats = [
            form.cleaned_data for form in self.forms
            if form.cleaned_data and not form.cleaned_data.get('DELETE')
        ]
        if seats and not any(
            seat['is_wheelchair_space'] and seat['is_active']
            for seat in seats
        ):
            raise ValidationError(
                'A layout needs at least one wheelchair space in use.'
            )


class LayoutSeatInline(admin.TabularInline):
    model = Seat
    formset = LayoutSeatFormSet
    fields = SEAT_FIELDS
    extra = 0


@admin.register(SeatingLayout)
class SeatingLayoutAdmin(admin.ModelAdmin):
    list_display = ('screen', 'name', 'is_default')
    list_filter = ('screen',)
    inlines = [LayoutSeatInline]


@admin.register(TicketClass)
class TicketClassAdmin(admin.ModelAdmin):
    list_display = ('name', 'default_price_pence', 'is_active')


@admin.register(TicketType)
class TicketTypeAdmin(admin.ModelAdmin):
    list_display = ('name', 'description', 'max_age', 'requires_adult',
                    'requires_proof', 'is_companion', 'vat_rate_percent',
                    'is_active')


class ScreeningPriceInline(admin.TabularInline):
    model = ScreeningPrice
    extra = 0


class ClosedAreaInline(admin.TabularInline):
    model = ScreeningClosedArea
    extra = 0


@admin.register(Screening)
class ScreeningAdmin(admin.ModelAdmin):
    list_display = ('film', 'date_time', 'screen', 'ticket_class',
                    'is_private', 'is_cancelled')
    list_filter = ('screen', 'is_private', 'ticket_class')
    date_hierarchy = 'date_time'
    readonly_fields = ('ends_at',)
    inlines = [ScreeningPriceInline, ClosedAreaInline]

    def save_related(self, request, form, formsets, change):
        # After any prices staff typed are saved, so theirs are kept.
        super().save_related(request, form, formsets, change)
        if not change:
            fill_prices(form.instance)

    @admin.display(boolean=True, description='Cancelled')
    def is_cancelled(self, screening):
        return screening.is_cancelled
