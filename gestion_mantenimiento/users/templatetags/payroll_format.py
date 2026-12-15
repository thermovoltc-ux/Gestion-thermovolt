from decimal import Decimal, ROUND_HALF_UP

from django import template
from django.contrib.humanize.templatetags.humanize import intcomma
from django.utils import translation

register = template.Library()


@register.filter
def currency_co(value):
    """Formats currency with Colombian separators and two decimal places."""
    amount = Decimal(str(value or 0)).quantize(
        Decimal('0.01'),
        rounding=ROUND_HALF_UP,
    )
    with translation.override('es-co'):
        return intcomma(amount)
