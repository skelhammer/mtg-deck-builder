"""Local card search over synced data, so it works offline."""

import re

from django import forms
from django.contrib.postgres.search import TrigramSimilarity
from django.core.cache import cache
from django.db.models import Case, Count, F, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Least

from .models import Card, CardTag, OracleTag, Printing, SyncLog

COLOR_CHOICES = [("W", "White"), ("U", "Blue"), ("B", "Black"), ("R", "Red"), ("G", "Green")]
FORMAT_CHOICES = [("", "Any format"), ("commander", "Commander legal"), ("standard", "Standard legal")]
SORT_CHOICES = [
    ("", "Best match"),
    ("name", "Name"),
    ("mv", "Mana value"),
    ("price", "Cheapest price"),
    ("popular", "EDHREC popularity"),
    ("newest", "Newest"),
]


class CardSearchForm(forms.Form):
    q = forms.CharField(label="Name", required=False)
    text = forms.CharField(label="Rules text", required=False)
    type = forms.CharField(label="Type", required=False)
    colors = forms.MultipleChoiceField(
        label="Color identity within", choices=COLOR_CHOICES, required=False, widget=forms.CheckboxSelectMultiple
    )
    mv_min = forms.DecimalField(label="MV from", required=False, min_value=0, max_digits=4, decimal_places=1)
    mv_max = forms.DecimalField(label="MV to", required=False, min_value=0, max_digits=4, decimal_places=1)
    format = forms.ChoiceField(choices=FORMAT_CHOICES, required=False)
    tag = forms.CharField(label="Tag", required=False)
    max_price = forms.DecimalField(label="Max price ($)", required=False, min_value=0, max_digits=8, decimal_places=2)
    commander = forms.BooleanField(label="Can be a commander", required=False)
    game_changer = forms.BooleanField(label="Game Changers only", required=False)
    sort = forms.ChoiceField(choices=SORT_CHOICES, required=False)

    def clean_tag(self):
        value = self.cleaned_data["tag"].strip().lower().replace(" ", "-")
        if value and not find_tag(value):
            raise forms.ValidationError(f"No tag called {value!r}. Pick one from the list.")
        return value

    def has_criteria(self):
        data = self.cleaned_data
        return any(data.get(k) not in (None, "", [], False) for k in self.fields if k != "sort")


def _sync_version():
    last = SyncLog.objects.filter(status=SyncLog.Status.SUCCESS).values_list("pk", flat=True).first()
    return last or 0


def _tag_key(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def tag_lookup():
    """{normalized name: tag id} over every slug and alias, cached until the next sync.

    Normalizing drops spaces and dashes, so "board-wipe", "board wipe" and the
    alias "boardwipe" all find the same tag. Slugs win over aliases.
    """
    key = f"tag-lookup-{_sync_version()}"
    lookup = cache.get(key)
    if lookup is None:
        lookup = {}
        rows = list(OracleTag.objects.values_list("pk", "slug", "aliases"))
        for pk, _slug, aliases in rows:
            for alias in aliases:
                lookup.setdefault(_tag_key(alias), pk)
        for pk, slug, _aliases in rows:
            lookup[_tag_key(slug)] = pk
        cache.set(key, lookup, 60 * 60 * 24)
    return lookup


def find_tag(name):
    if not name:
        return None
    tag = OracleTag.objects.filter(slug=name).first()
    if tag:
        return tag
    pk = tag_lookup().get(_tag_key(name))
    return OracleTag.objects.filter(pk=pk).first() if pk else None


def tag_tree():
    """{tag_id: [child_ids]} for every tag, cached until the next sync."""
    key = f"tag-tree-{_sync_version()}"
    tree = cache.get(key)
    if tree is None:
        tree = {}
        for child, parent in OracleTag.parents.through.objects.values_list("from_oracletag_id", "to_oracletag_id"):
            tree.setdefault(parent, []).append(child)
        cache.set(key, tree, 60 * 60 * 24)
    return tree


def tag_with_descendants(tag):
    """The tag's id plus every sub-tag's id: "ramp" includes "mana-rock" and so on."""
    tree, seen, stack = tag_tree(), set(), [tag.pk]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(tree.get(current, []))
    return seen


def cards_with_tag(tag):
    return CardTag.objects.filter(tag_id__in=tag_with_descendants(tag)).values("card_id")


def popular_tags(limit=400):
    """Most-used tags, for the tag picker. Cached until the next sync."""
    key = f"popular-tags-{_sync_version()}-{limit}"
    tags = cache.get(key)
    if tags is None:
        tags = list(
            OracleTag.objects.annotate(n=Count("cardtag")).filter(n__gte=20).order_by("-n").values_list("slug", flat=True)[:limit]
        )
        tags.sort()
        cache.set(key, tags, 60 * 60 * 24)
    return tags


def cheapest_price_expr():
    """Lowest retail price across a card's printings and finishes (Postgres LEAST skips NULLs)."""
    prices = (
        Printing.objects.filter(card=OuterRef("pk"))
        .annotate(p=Least("price_retail", "price_retail_foil", "price_retail_etched"))
        .filter(p__isnull=False)
        .order_by("p")
        .values("p")[:1]
    )
    return Subquery(prices)


def _words(text):
    """A Postgres regex matching the text as whole words: "one ring" matches "The One Ring", not "Ondu Rising"."""
    return r"\m" + re.escape(text) + r"\M"


def rank_by_name(qs, name):
    """Annotate name_rank: the exact name, then whole-word matches, then any card holding every word,
    then names merely containing the text. Ties go to the more played card (EDHREC rank)."""
    all_words, every_word = Q(), Q()
    for word in name.split():
        all_words &= Q(name__iregex=_words(word))
        every_word &= Q(name__icontains=word)
    return qs.annotate(
        name_rank=Case(
            When(name__iexact=name, then=Value(0)),
            # "atraxa" -> both Atraxas before "Atraxa's Fall".
            When(name__istartswith=f"{name},", then=Value(1)),
            When(name__iregex=_words(name), then=Value(2)),
            When(all_words, then=Value(3)),
            When(name__icontains=name, then=Value(4)),
            When(every_word, then=Value(5)),
            default=Value(6),
        )
    )


def search_cards(data):
    qs = Card.objects.select_related("default_printing")
    name = (data.get("q") or "").strip()
    if name:
        every_word = Q()
        for word in name.split():
            every_word &= Q(name__icontains=word)
        qs = rank_by_name(
            qs.filter(every_word | Q(name__trigram_similar=name)).annotate(similarity=TrigramSimilarity("name", name)),
            name,
        )
    for word in (data.get("text") or "").split():
        qs = qs.filter(oracle_text__icontains=word)
    for word in (data.get("type") or "").split():
        qs = qs.filter(type_line__icontains=word)
    colors = data.get("colors")
    if colors:
        qs = qs.filter(color_identity__contained_by=list(colors))
    if data.get("mv_min") is not None:
        qs = qs.filter(mana_value__gte=data["mv_min"])
    if data.get("mv_max") is not None:
        qs = qs.filter(mana_value__lte=data["mv_max"])
    if data.get("format"):
        qs = qs.filter(legalities__contains={data["format"]: "legal"})
    if data.get("tag"):
        tag = find_tag(data["tag"])
        if tag:
            qs = qs.filter(oracle_id__in=cards_with_tag(tag))
    if data.get("commander"):
        qs = qs.filter(
            Q(type_line__contains="Legendary", type_line__icontains="creature")
            | Q(oracle_text__icontains="can be your commander")
        )
    if data.get("game_changer"):
        qs = qs.filter(is_game_changer=True)

    qs = qs.annotate(cheapest=cheapest_price_expr())
    if data.get("max_price") is not None:
        qs = qs.filter(cheapest__lte=data["max_price"])

    sort = data.get("sort") or ("relevance" if name else "name")
    order = {
        "relevance": ["name_rank", F("edhrec_rank").asc(nulls_last=True), F("similarity").desc(nulls_last=True), "name"],
        "name": ["name"],
        "mv": ["mana_value", "name"],
        "price": [F("cheapest").asc(nulls_last=True), "name"],
        "popular": [F("edhrec_rank").asc(nulls_last=True), "name"],
        "newest": [F("first_released_at").desc(nulls_last=True), "name"],
    }[sort]
    return qs.order_by(*order)
