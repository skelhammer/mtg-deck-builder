import re

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()

SYMBOL = re.compile(r"\{([^}]+)\}")
REMINDER = re.compile(r"\(([^()]*)\)")
PIP = {c: f"var(--{c})" for c in "WUBRGC"}
SPECIAL = {"T": "↷", "Q": "↶", "S": "❄", "E": "⚡", "C": "◇"}


def _symbol(match):
    """One mana symbol as a coloured pip: colours as plain circles, hybrids split diagonally, generic as a number."""
    raw = match.group(1)
    sym = raw.upper()
    background, text, css = PIP["C"], sym, "pp"
    if sym in ("W", "U", "B", "R", "G"):
        background, text, css = PIP[sym], "", f"pp c{sym}"
    elif m := re.fullmatch(r"([WUBRGC])/([WUBRGC])", sym):
        background, text = f"linear-gradient(135deg,{PIP[m[1]]} 50%,{PIP[m[2]]} 50%)", ""
    elif m := re.fullmatch(r"(\d+)/([WUBRG])", sym):
        background, text = f"linear-gradient(135deg,{PIP['C']} 50%,{PIP[m[2]]} 50%)", m[1]
    elif m := re.fullmatch(r"([WUBRG])(?:/[WUBRG])?/P", sym):
        background, text = PIP[m[1]], "ϕ"
    elif sym in SPECIAL:
        text = SPECIAL[sym]
    return f'<i class="{css}" style="background:{background}" title="{{{raw}}}" role="img" aria-label="{raw}">{text}</i>'


@register.filter
def mana(text):
    """Render {W}{U}{2} style symbols as small coloured pips. Input is escaped first."""
    if not text:
        return ""
    return mark_safe(SYMBOL.sub(_symbol, escape(text)))


@register.filter
def rules(text):
    """Oracle text: symbols as pips, reminder text in italics, one paragraph per line."""
    if not text:
        return ""
    html = SYMBOL.sub(_symbol, REMINDER.sub(r'<i class="rem">(\1)</i>', escape(text)))
    paragraphs = [p for p in html.split("\n") if p.strip()]
    return mark_safe("".join(f"<p>{p}</p>" if p != "//" else '<hr class="face-break">' for p in paragraphs))


LEGALITY_LABELS = {"legal": "Legal", "not_legal": "Not legal", "banned": "Banned", "restricted": "Restricted"}


@register.filter
def legality_label(status):
    return LEGALITY_LABELS.get(status, str(status).replace("_", " ").capitalize())


@register.filter
def pip(color):
    """A single colour dot, e.g. for a deck's colour identity."""
    return mark_safe(f'<i class="dot-pip" style="background:var(--{escape(color)})" title="{escape(color)}"></i>')


@register.filter
def usd(value):
    return "—" if value is None else f"${value:,.2f}"


@register.filter
def price_tag(value, finish="nonfoil"):
    """The price label on a card picture: a dimmed $, and a class for how pricey it is
    (pt-low under $1, pt-mid under $10, pt-high under $50, pt-top from $50) and for foil."""
    if value is None:
        return ""
    tier = "low" if value < 1 else "mid" if value < 10 else "high" if value < 50 else "top"
    foil = finish and finish != "nonfoil"
    chip = f'<i class="fchip" title="{escape(finish.capitalize())}">F</i>' if foil else ""
    return mark_safe(f'{chip}<span class="ptag pt-{tier}{" foil" if foil else ""}"><i class="cur">$</i>{value:,.2f}</span>')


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


@register.filter
def absval(value):
    try:
        return abs(value)
    except TypeError:
        return value
