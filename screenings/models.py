import calendar
from datetime import timedelta

from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import (
    ArrayField,
    DateTimeRangeField,
    RangeBoundary,
    RangeOperators,
)
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.text import slugify

from venue.models import get_settings

TMDB_IMAGES = 'https://image.tmdb.org/t/p'

# The fields a film can take from TMDb, whose age counts towards TMDb's
# six-month limit. The rating is tracked apart, by its source (4.15).
TMDB_TRACKED = ('title', 'synopsis', 'duration_minutes', 'poster_path',
                'trailer_key')
# TMDb's terms allow its data to be kept for six months. Staff are told
# when a refresh is due a month before that (4.15).
TMDB_DUE_MONTHS = 5
TMDB_LIMIT_MONTHS = 6


def add_months(moment, months):
    """The same time a number of calendar months later, on the month's
    last day when it's too short for the day."""
    moment = timezone.localtime(moment)
    month = moment.month - 1 + months
    year, month = moment.year + month // 12, month % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def validate_tmdb_fields(fields):
    if len(set(fields)) != len(fields):
        raise ValidationError('A field can only be listed once.')


class Film(models.Model):
    """A film or event in the local catalogue, filled from TMDb or by hand
    (architecture 4.1, 4.15)."""

    class AgeRating(models.TextChoices):
        U = 'U', 'U'
        PG = 'PG', 'PG'
        TWELVE_A = '12A', '12A'
        TWELVE = '12', '12'
        FIFTEEN = '15', '15'
        EIGHTEEN = '18', '18'

    class RatingSource(models.TextChoices):
        """Where the confirmed rating comes from. Staff confirming a
        rating shows it was reviewed, not that it was checked (4.15)."""
        BBFC = 'bbfc', 'Checked against the BBFC'
        TMDB = 'tmdb', 'From TMDb only, not yet checked'
        UNCLASSIFIED = 'unclassified', 'Not classified by the BBFC'

    tmdb_id = models.PositiveIntegerField(null=True, blank=True, unique=True)
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    synopsis = models.TextField(blank=True)
    poster_path = models.CharField(max_length=200, blank=True)
    trailer_key = models.CharField(max_length=50, blank=True)
    age_rating = models.CharField(
        max_length=3, choices=AgeRating.choices, blank=True
    )
    # Shown with the rating, such as "Includes themes of abuse".
    content_advice = models.CharField(max_length=200, blank=True)
    duration_minutes = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)]
    )
    is_active = models.BooleanField(default=True)
    # When TMDb was last fetched for the content the film still holds.
    tmdb_fetched_at = models.DateTimeField(null=True, blank=True)
    # Which of TMDB_TRACKED hold TMDb's content. Null means nobody knows,
    # as for films imported before this was kept, and empty means none.
    tmdb_fields = ArrayField(
        models.CharField(max_length=20,
                         choices=[(name, name) for name in TMDB_TRACKED]),
        null=True, blank=True, validators=[validate_tmdb_fields])
    age_rating_source = models.CharField(
        max_length=12, choices=RatingSource.choices, blank=True)

    class Meta:
        ordering = ['title']
        permissions = [('manage_films', 'Can add and edit films')]
        constraints = [
            models.CheckConstraint(
                name='film_tmdb_fields_are_tracked',
                condition=models.Q(tmdb_fields__isnull=True)
                | models.Q(tmdb_fields__contained_by=list(TMDB_TRACKED))),
            models.CheckConstraint(
                name='film_sourced_rating_exists',
                condition=~models.Q(age_rating='', age_rating_source__in=[
                    'bbfc', 'tmdb'])),
        ]

    def __str__(self):
        return self.title

    @property
    def poster_url(self):
        """Posters stay on TMDb's own server, 342px wide (4.15)."""
        if not self.poster_path:
            return ''
        return f'{TMDB_IMAGES}/w342/{self.poster_path.lstrip("/")}'

    @property
    def minimum_age(self):
        """The youngest age the rating admits on its own. U, PG and 12A
        count as 0, since 12A admits under-12s with an adult (4.1)."""
        return {self.AgeRating.TWELVE: 12, self.AgeRating.FIFTEEN: 15,
                self.AgeRating.EIGHTEEN: 18}.get(self.age_rating, 0)

    @property
    def is_age_restricted(self):
        """12A and above, where staff may check age at the door (4.1)."""
        return self.age_rating in (
            self.AgeRating.TWELVE_A, self.AgeRating.TWELVE,
            self.AgeRating.FIFTEEN, self.AgeRating.EIGHTEEN,
        )

    @property
    def allows_infants(self):
        """Infants, under 2 and on a lap, are only allowed on U, PG and
        12A films (4.2)."""
        return self.age_rating in (
            self.AgeRating.U, self.AgeRating.PG, self.AgeRating.TWELVE_A
        )

    def tmdb_status(self, now=None):
        """How old the film's TMDb content is, in words for staff, who
        refresh or remove it within six months (4.15). A rating from TMDb
        alone counts as TMDb content."""
        if self.tmdb_id is None:
            return 'Not applicable'
        if self.tmdb_fields is None:
            return 'Refresh required'
        if (not self.tmdb_fields
                and self.age_rating_source != self.RatingSource.TMDB):
            return 'No TMDb content'
        if self.tmdb_fetched_at is None:
            return 'Refresh required'
        now = now or timezone.now()
        if now >= add_months(self.tmdb_fetched_at, TMDB_LIMIT_MONTHS):
            return 'Refresh overdue'
        if now >= add_months(self.tmdb_fetched_at, TMDB_DUE_MONTHS):
            return 'Refresh due'
        return 'Up to date'

    @property
    def rating_unchecked(self):
        """A rating nobody has said was checked against the BBFC. A film
        the BBFC hasn't classified has nothing to check (4.15)."""
        return bool(self.age_rating) and self.age_rating_source not in (
            self.RatingSource.BBFC, self.RatingSource.UNCLASSIFIED)

    def ticket_types(self):
        """The active ticket types this film can be booked with. A type is
        left out when its maximum age is below the film's minimum age, so
        Child drops out of 15 and 18 films and Young person out of 18."""
        return TicketType.objects.filter(is_active=True).filter(
            models.Q(max_age__isnull=True)
            | models.Q(max_age__gte=self.minimum_age)
        )

    def save(self, *args, **kwargs):
        # Set once, so the film's address doesn't change if the title does.
        if not self.slug:
            self.slug = self._unique_slug()
        super().save(*args, **kwargs)

    def _unique_slug(self):
        base = slugify(self.title) or 'film'
        slug, number = base, 2
        while Film.objects.filter(slug=slug).exists():
            slug = f'{base}-{number}'
            number += 1
        return slug


class Screen(models.Model):
    """An auditorium. Retired by marking inactive, never deleted once it
    has history (architecture 4.21)."""

    name = models.CharField(max_length=50, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def capacity(self):
        """The screen as normally laid out: fixed seats plus the default
        layout's, in use. Counted from the seat plan, so staff change it
        by editing the seats. A screening's own capacity is on the
        screening, since it may use another layout or close an area."""
        default = self.layouts.filter(is_default=True).values('pk')
        return self.seats.filter(
            models.Q(layout__isnull=True) | models.Q(layout__in=default),
            is_active=True,
        ).count()


class SeatingLayout(models.Model):
    """One arrangement of a screen's stalls, such as standard rows or
    tables. The circle is fixed and appears in every layout (4.1)."""

    screen = models.ForeignKey(
        Screen, on_delete=models.CASCADE, related_name='layouts'
    )
    name = models.CharField(max_length=50)
    is_default = models.BooleanField(default=False)

    class Meta:
        ordering = ['screen', 'name']
        constraints = [
            models.UniqueConstraint(
                fields=['screen', 'name'],
                name='unique_layout_name_per_screen',
            ),
            models.UniqueConstraint(
                fields=['screen'],
                condition=models.Q(is_default=True),
                name='one_default_layout_per_screen',
            ),
        ]

    def __str__(self):
        return f'{self.screen}: {self.name}'


class Seat(models.Model):
    """One seat in a screen. With no layout it's fixed and appears in
    every layout, which is how the circle works. With a layout it belongs
    to that stalls arrangement only. Area describes where it is; it
    doesn't change the price (architecture 4.1)."""

    class Area(models.TextChoices):
        STALLS = 'stalls', 'Stalls'
        CIRCLE = 'circle', 'Circle'

    screen = models.ForeignKey(
        Screen, on_delete=models.CASCADE, related_name='seats'
    )
    layout = models.ForeignKey(
        SeatingLayout, on_delete=models.CASCADE, related_name='seats',
        null=True, blank=True,
    )
    row_label = models.CharField(max_length=3, blank=True)
    number = models.PositiveSmallIntegerField()
    table_number = models.PositiveSmallIntegerField(null=True, blank=True)
    area = models.CharField(max_length=10, choices=Area.choices)
    # Where the seat sits on the map. Empty columns are aisles and gaps.
    row_index = models.PositiveSmallIntegerField()
    column_index = models.PositiveSmallIntegerField()
    is_wheelchair_space = models.BooleanField(default=False)
    # Beside a wheelchair space, offered first to a companion (4.17).
    is_companion_seat = models.BooleanField(default=False)
    # False for a seat out of use. It stays in the plan but can't be sold.
    is_active = models.BooleanField(default=True)
    # For the few seats whose name isn't row and number, such as "Box C".
    label_override = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ['screen', 'row_label', 'number']
        constraints = [
            models.UniqueConstraint(
                fields=['screen', 'layout', 'area', 'row_label', 'number'],
                name='unique_seat_per_layout',
            ),
            # PostgreSQL treats empty layouts as different from each
            # other, so fixed seats need their own rule.
            models.UniqueConstraint(
                fields=['screen', 'area', 'row_label', 'number'],
                condition=models.Q(layout__isnull=True),
                name='unique_fixed_seat_per_screen',
            ),
        ]

    def __str__(self):
        return self.label

    @property
    def label(self):
        """Built from the fields, not stored, so it can't disagree with
        them: "Stalls, seat 20" or "Circle, row B, seat 14". The boxes
        are the exception and carry their own label."""
        if self.label_override:
            return self.label_override
        parts = [self.get_area_display()]
        if self.row_label:
            parts.append(f'row {self.row_label}')
        parts.append(f'seat {self.number}')
        return ', '.join(parts)

    def clean(self):
        super().clean()
        if (self.layout_id and self.screen_id
                and self.layout.screen_id != self.screen_id):
            raise ValidationError({
                'layout': 'Choose a layout that belongs to this screen.',
            })
        # The circle is reached by stairs only (4.1, 4.17).
        if self.is_wheelchair_space and self.area == self.Area.CIRCLE:
            raise ValidationError({
                'is_wheelchair_space': (
                    'A wheelchair space can only be in the stalls. The '
                    'circle is reached by stairs only.'
                ),
            })


class TicketClass(models.Model):
    """How a whole showing is priced, such as Silver Screen. Its default
    price is a suggestion staff can change per screening (4.1, 4.18)."""

    name = models.CharField(max_length=50, unique=True)
    description = models.TextField(blank=True)
    default_price_pence = models.PositiveIntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'ticket classes'

    def __str__(self):
        return self.name


class TicketType(models.Model):
    """Who a seated ticket is for, such as Adult, Student or Child. The
    rules come from these fields, not from the name, so a venue can add
    its own types in the admin. Infants are a headcount on the booking,
    not a ticket type (4.1, 4.2)."""

    name = models.CharField(max_length=30, unique=True)
    # Shown on the booking page, and carries the age band.
    description = models.CharField(max_length=200, blank=True)
    # Can't be booked without a ticket that doesn't need an adult.
    requires_adult = models.BooleanField(default=False)
    # A reminder to bring proof at the door. It never blocks a booking.
    requires_proof = models.BooleanField(default=False)
    # The free ticket for someone accompanying a disabled customer.
    is_companion = models.BooleanField(default=False)
    # Not offered for a film whose minimum age is above this.
    max_age = models.PositiveSmallIntegerField(null=True, blank=True)
    # Prices include VAT. The rate is data, snapshotted on each sale.
    vat_rate_percent = models.PositiveSmallIntegerField(
        default=20, validators=[MaxValueValidator(100)]
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def proof_reminder(self):
        """What to bring to the door, shown at checkout and on the
        confirmation (4.2). The Companion ticket asks for the CEA Card."""
        if not self.requires_proof:
            return ''
        if self.is_companion:
            return 'Bring your CEA Card'
        return 'Bring proof of age or status'


class TsTzRange(models.Func):
    """PostgreSQL's timestamp range, built from two datetime columns."""

    function = 'TSTZRANGE'
    output_field = DateTimeRangeField()


class ScreeningQuerySet(models.QuerySet):

    def public(self):
        """What the public can see: never a cancelled or private
        screening, nor one of a retired film (4.11, 4.19)."""
        return self.filter(
            cancelled_at__isnull=True, is_private=False, film__is_active=True,
        )

    def on_date(self, day):
        """Screenings starting on a calendar day in the venue's time."""
        return self.filter(date_time__date=day)


class Screening(models.Model):
    """A film on a screen at a time. It holds the screen from date_time to
    ends_at, and no two screenings on a screen may overlap (4.1)."""

    film = models.ForeignKey(
        Film, on_delete=models.PROTECT, related_name='screenings'
    )
    screen = models.ForeignKey(
        Screen, on_delete=models.PROTECT, related_name='screenings'
    )
    layout = models.ForeignKey(
        SeatingLayout, on_delete=models.PROTECT, related_name='screenings'
    )
    ticket_class = models.ForeignKey(
        TicketClass, on_delete=models.PROTECT, related_name='screenings'
    )
    date_time = models.DateTimeField()
    ends_at = models.DateTimeField(blank=True, editable=False)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    # When the public can book. Members book earlier by their tier's
    # priority hours, and blank means Friends only (4.18).
    public_onsale_at = models.DateTimeField(null=True, blank=True,
                                            default=timezone.now)
    is_private = models.BooleanField(default=False)
    has_captions = models.BooleanField(default=False)
    has_audio_description = models.BooleanField(default=False)
    # Empty uses the venue's default. Off for one screening, such as a
    # live event with no table service, leaves bar collection only.
    table_service_enabled = models.BooleanField(null=True, blank=True)

    objects = ScreeningQuerySet.as_manager()

    class Meta:
        ordering = ['date_time']
        permissions = [
            ('manage_screenings', 'Can schedule and edit screenings'),
            ('cancel_screening', 'Can cancel a screening'),
        ]
        constraints = [
            # Half-open ranges, so one screening may start at the moment
            # the previous one ends. Cancelled screenings are kept, hidden
            # from public listings, and no longer hold the screen (4.11).
            ExclusionConstraint(
                name='no_overlapping_screenings',
                expressions=[
                    (
                        TsTzRange('date_time', 'ends_at', RangeBoundary()),
                        RangeOperators.OVERLAPS,
                    ),
                    ('screen', RangeOperators.EQUAL),
                ],
                condition=models.Q(cancelled_at__isnull=True),
                violation_error_message=(
                    'This screening overlaps another screening on the same '
                    'screen, including trailer and turnaround time.'
                ),
            ),
        ]

    def __str__(self):
        when = timezone.localtime(self.date_time)
        return f'{self.film}, {when:%a %d %b %Y %H:%M}, {self.screen}'

    @property
    def is_cancelled(self):
        return self.cancelled_at is not None

    @property
    def online_sales_closed(self):
        """Online booking stops this long before the listed start
        (4.23). Staff can still sell at the till (4.14)."""
        return self.online_sales_closed_under(get_settings())

    def online_sales_closed_under(self, venue):
        """The same, with settings already read for the page."""
        cutoff = self.date_time - timedelta(
            minutes=venue.online_sales_close_minutes
        )
        return timezone.now() >= cutoff

    def till_open_under(self, venue, now=None):
        """Whether staff can still sell at the till: until the film
        itself starts, after the venue's trailer time, so someone
        arriving during the adverts can buy. The online cut-off and a
        pause on online sales don't apply (4.14)."""
        if self.is_cancelled:
            return False
        starts = self.date_time + timedelta(minutes=venue.trailer_minutes)
        return (now or timezone.now()) < starts

    def seat_delivery_on_under(self, venue):
        """Whether food can be brought to the seats (4.3): this
        screening's own choice, or the venue's default when it has
        none."""
        if self.table_service_enabled is None:
            return venue.table_service_default
        return self.table_service_enabled

    def seats(self):
        """The screen's fixed seats plus this screening's layout, leaving
        out seats out of use. Capacity comes from this set, worked out
        when needed, so it can't disagree with the seat plan (4.1)."""
        return self.screen.seats.filter(
            models.Q(layout__isnull=True) | models.Q(layout=self.layout_id),
            is_active=True,
        ).exclude(area__in=self.closed_areas.values('area'))

    @property
    def capacity(self):
        return self.seats().count()

    def calculate_ends_at(self, runtime=None):
        """When the screen is free again, with the film's runtime or
        one proposed for it."""
        venue = get_settings()
        minutes = (
            venue.trailer_minutes
            + (runtime or self.film.duration_minutes)
            + venue.turnaround_minutes
        )
        return self.date_time + timedelta(minutes=minutes)

    def clean(self):
        # Set before Django validates the constraint, so a staff form
        # gets the overlap message instead of a database error.
        if self.film_id and self.date_time:
            self.ends_at = self.calculate_ends_at()
        if (self.layout_id and self.screen_id
                and self.layout.screen_id != self.screen_id):
            raise ValidationError({
                'layout': 'Choose a layout that belongs to this screen.',
            })
        super().clean()

    def validate_constraints(self, exclude=None):
        # Forms leave out fields they don't show, and Django skips any
        # constraint that uses a left-out field. The overlap check uses
        # ends_at, which clean() has just set, and cancelled_at, which
        # holds its saved value, so both are safe to keep in.
        if exclude:
            exclude = set(exclude) - {'ends_at', 'cancelled_at'}
        super().validate_constraints(exclude=exclude)

    def save(self, *args, **kwargs):
        self.ends_at = self.calculate_ends_at()
        super().save(*args, **kwargs)


class ScreeningClosedArea(models.Model):
    """An area shut for one screening, such as the circle for a quiet
    showing. Its seats show as outside section and don't count towards
    capacity (4.1)."""

    screening = models.ForeignKey(
        Screening, on_delete=models.CASCADE, related_name='closed_areas'
    )
    area = models.CharField(max_length=10, choices=Seat.Area.choices)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['screening', 'area'],
                name='one_closure_per_area_per_screening',
            ),
        ]

    def __str__(self):
        return f'{self.get_area_display()} closed for {self.screening}'


class ScreeningPrice(models.Model):
    """What one ticket type costs at one screening. Staff start from the
    ticket class's default and can change any line (4.1)."""

    screening = models.ForeignKey(
        Screening, on_delete=models.CASCADE, related_name='prices'
    )
    ticket_type = models.ForeignKey(
        TicketType, on_delete=models.PROTECT, related_name='prices'
    )
    price_pence = models.PositiveIntegerField()

    class Meta:
        ordering = ['screening', 'ticket_type']
        constraints = [
            models.UniqueConstraint(
                fields=['screening', 'ticket_type'],
                name='one_price_per_ticket_type',
            ),
        ]

    def __str__(self):
        pounds, pence = divmod(self.price_pence, 100)
        return f'{self.ticket_type}: £{pounds}.{pence:02d}'
