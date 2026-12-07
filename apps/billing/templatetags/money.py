from decimal import Decimal, InvalidOperation

from django import template
from django.utils import formats, translation
from django.template.defaultfilters import date, time

register = template.Library()


@register.filter(expects_localtime=True)
def regional_date(value, original='M j, Y'):
    # ISO values used in controls/URLs are deliberately not passed to this filter.
    selected = ('d/m/Y H:i' if any(c in original for c in ('H', 'g', 'h', 'i')) else 'd/m/Y') if translation.get_language() == 'es' else original
    return date(value, selected)


@register.filter(expects_localtime=True)
def regional_time(value, original='g:i A'):
    return time(value, 'H:i' if translation.get_language() == 'es' else original)


@register.filter
def money(value, currency='USD'):
    """Format the recorded denomination; never convert an amount."""
    if value is None or value == '':
        return ''
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return ''
    if not amount.is_finite() or currency not in {'USD', 'EUR', 'GBP'}:
        return ''
    number = formats.number_format(amount, decimal_pos=2, use_l10n=True)
    spanish = translation.get_language() == 'es'
    if currency == 'EUR':
        return f'{number} €' if spanish else f'€{number}'
    if currency == 'GBP':
        return f'{number} £' if spanish else f'£{number}'
    return f'US$ {number}' if spanish else f'${number}'
