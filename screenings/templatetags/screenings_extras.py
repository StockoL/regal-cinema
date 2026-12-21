from django import template

register = template.Library()


@register.filter
def runtime(minutes):
    """132 minutes reads as "2 hours 12 minutes"."""
    hours, minutes = divmod(int(minutes), 60)
    parts = []
    if hours:
        parts.append(f'{hours} hour{"s" if hours != 1 else ""}')
    if minutes or not hours:
        parts.append(f'{minutes} minute{"s" if minutes != 1 else ""}')
    return ' '.join(parts)


@register.filter
def pounds(pence):
    """650 pence reads as "£6.50". Money is always whole pence."""
    whole, rest = divmod(int(pence), 100)
    return f'£{whole}.{rest:02d}'


@register.filter
def why_not_online(screening, venue):
    """Why this screening can't be booked online now, in the fewest
    words, or nothing if it can. The seat page explains in full."""
    if screening.online_sales_closed_under(venue):
        return 'Sales closed'
    if venue.online_sales_paused:
        return 'Sales paused'
    return ''


@register.filter
def get_item(mapping, key):
    """Look a key up in a dict from a template."""
    return mapping.get(key, '')


@register.filter
def has_long_word(text):
    """Whether a word in the text runs past 12 letters, too long for a
    page heading's capitals to fit across a phone."""
    return any(len(word) > 12 for word in str(text).split())
