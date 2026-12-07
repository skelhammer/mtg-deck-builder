import re

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()

SYMBOL = re.compile(r"\{([^}]+)\}")
COLOR_CLASS = {"W": "w", "U": "u", "B": "b", "R": "r", "G": "g", "C": "c"}


def _symbol(match):
    raw = match.group(1)
    code = raw.upper()
    parts = code.split("/")
    css = COLOR_CLASS.get(parts[0], "n")
    if len(parts) > 1 and parts[1] in COLOR_CLASS:
        css = f"{css} hy-{COLOR_CLASS[parts[1]]}"
    label = {"T": "↷", "Q": "↶"}.get(code, raw)
    return f'<abbr class="ms ms-{css}" title="{{{raw}}}">{label}</abbr>'


@register.filter
def mana(text):
    """Render {W}{U}{2} style symbols as small coloured pips. Input is escaped first."""
    if not text:
        return ""
    return mark_safe(SYMBOL.sub(_symbol, escape(text)))


@register.filter
def rules(text):
    """Oracle text with symbols rendered and line breaks kept."""
    if not text:
        return ""
    html = SYMBOL.sub(_symbol, escape(text))
    paragraphs = [p for p in html.split("\n") if p.strip()]
    return mark_safe("".join(f"<p>{p}</p>" if p != "//" else '<hr class="face-break">' for p in paragraphs))


@register.filter
def usd(value):
    return "—" if value is None else f"${value:,.2f}"


@register.simple_tag
def card_img(printing, size="normal", face=0):
    from django.urls import reverse

    if printing is None or not printing.images:
        return ""
    return reverse("cards:image", args=[printing.pk, size, face])


@register.filter
def getlist(querydict, key):
    return querydict.getlist(key) if hasattr(querydict, "getlist") else []


@register.filter
def price_for(printing, finish):
    return printing.price_for(finish) if printing else None


@register.filter
def get_item(mapping, key):
    try:
        return mapping.get(key)
    except AttributeError:
        return None
