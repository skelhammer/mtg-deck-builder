"""What a player owns and how it is built into decks."""

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q


class FormatProfile(models.Model):
    """Deck-construction rules for one format. Standard is a profile, not a rewrite."""

    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=50)
    deck_size = models.PositiveSmallIntegerField()
    # Commander needs exactly deck_size cards; Standard needs at least deck_size.
    deck_size_exact = models.BooleanField(default=False)
    copy_limit = models.PositiveSmallIntegerField()
    has_commander = models.BooleanField(default=False)
    uses_color_identity = models.BooleanField(default=False)
    sideboard_size = models.PositiveSmallIntegerField(default=0)
    # Key into Card.legalities, e.g. "commander" or "standard".
    legality_key = models.CharField(max_length=30)
    # Played only on MTG Arena (Historic Brawl, Historic...): its decks are Arena decks.
    arena_only = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Condition(models.TextChoices):
    NM = "NM", "Near Mint"
    LP = "LP", "Lightly Played"
    MP = "MP", "Moderately Played"
    HP = "HP", "Heavily Played"
    DMG = "DMG", "Damaged"


class Finish(models.TextChoices):
    NONFOIL = "nonfoil", "Non-foil"
    FOIL = "foil", "Foil"
    ETCHED = "etched", "Etched"


class OwnedCopy(models.Model):
    """Copies of one printing an owner has, split by condition, finish, language and location."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="owned_copies")
    printing = models.ForeignKey("cards.Printing", on_delete=models.PROTECT, related_name="owned_copies")
    quantity = models.PositiveIntegerField(default=1)
    condition = models.CharField(max_length=3, choices=Condition.choices, default=Condition.NM)
    finish = models.CharField(max_length=10, choices=Finish.choices, default=Finish.NONFOIL)
    language = models.CharField(max_length=5, default="en")
    # Binder or box name, e.g. the ManaBox binder the copy was scanned into.
    location = models.CharField(max_length=100, blank=True)
    added_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "owned copies"
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "printing", "condition", "finish", "language", "location"],
                name="ownedcopy_unique",
            )
        ]

    def __str__(self):
        return f"{self.quantity}x {self.printing} [{self.condition}, {self.finish}]"


class Deck(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="decks")
    name = models.CharField(max_length=200)
    format = models.ForeignKey(FormatProfile, on_delete=models.PROTECT, related_name="decks")

    class Platform(models.TextChoices):
        PAPER = "paper", "Paper"
        ARENA = "arena", "MTG Arena"

    # Optional folder the deck list groups it under; decks without one group by format.
    folder = models.CharField(max_length=80, blank=True)
    # Paper decks use the cards in binders; Arena decks use the Arena collection.
    platform = models.CharField(max_length=10, choices=Platform.choices, default=Platform.PAPER)
    target_bracket = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    upgrade_budget = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    per_card_cap = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)
    # The ManaBox binder this deck is imported from, if any. Re-importing that
    # binder updates the deck's cards.
    source_binder = models.CharField(max_length=100, blank=True)
    # Set while the deck is shared: anyone with /s/<token>/ can see it, and it shows on
    # other players' Explore page. Turning sharing off clears it, so old links stop working.
    share_token = models.UUIDField(null=True, blank=True, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "name"], name="deck_unique_name"),
            models.UniqueConstraint(
                fields=["owner", "source_binder"], condition=~Q(source_binder=""), name="deck_unique_binder"
            ),
        ]

    def __str__(self):
        return self.name

    def commanders(self):
        return [s.card for s in self.slots.all() if s.board == DeckSlot.Board.COMMANDER]

    @property
    def on_arena(self):
        return self.platform == self.Platform.ARENA

    def card_count(self, board=None):
        return sum(s.quantity for s in self.slots.all() if board is None or s.board == board)


class PlayedSlots(models.Manager):
    """Deck cards that count: the maybeboard (cards being considered) is left out of every
    count, check, price and export. Use DeckSlot.all_objects to reach it."""

    def get_queryset(self):
        return super().get_queryset().exclude(board=DeckSlot.Board.MAYBE)


class DeckSlot(models.Model):
    """A card in a deck. It names the card, not a copy, so any owned printing can fill it."""

    class Board(models.TextChoices):
        COMMANDER = "commander", "Commander"
        MAIN = "main", "Main deck"
        SIDEBOARD = "sideboard", "Sideboard"
        MAYBE = "maybe", "Maybeboard"

    objects = PlayedSlots()
    all_objects = models.Manager()

    deck = models.ForeignKey(Deck, on_delete=models.CASCADE, related_name="slots")
    card = models.ForeignKey("cards.Card", on_delete=models.PROTECT, related_name="deck_slots")
    board = models.CharField(max_length=10, choices=Board.choices, default=Board.MAIN)
    quantity = models.PositiveSmallIntegerField(default=1)
    preferred_printing = models.ForeignKey(
        "cards.Printing", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # A slot shared with another deck on purpose; it does not count against owned copies.
    is_proxy = models.BooleanField(default=False)
    # A banned or not-legal card the playgroup allows anyway: kept, shown as allowed, not as a problem.
    house_rule = models.BooleanField(default=False)
    # Played as a foil (a precon's foil commander, say); shown with the foil look.
    finish = models.CharField(max_length=10, choices=Finish.choices, default=Finish.NONFOIL)
    # Your own labels for the card in this deck: "combo", "win con", "cut first"...
    tags = ArrayField(models.CharField(max_length=40), default=list, blank=True)

    class Meta:
        base_manager_name = "all_objects"
        constraints = [
            models.UniqueConstraint(fields=["deck", "card", "board"], name="deckslot_unique"),
            models.CheckConstraint(condition=Q(quantity__gte=1), name="deckslot_quantity_positive"),
        ]

    def __str__(self):
        return f"{self.quantity}x {self.card.name} in {self.deck.name}"


class ImportBatch(models.Model):
    """An uploaded collection file, parsed and matched, waiting for confirmation.

    ``rows`` holds one dict per CSV row (see collection.importing.ImportRow) so the
    preview can be recomputed against the current collection when it is applied.
    """

    class Status(models.TextChoices):
        PENDING = "pending"
        APPLIED = "applied"
        CANCELLED = "cancelled"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="imports")
    filename = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    has_binders = models.BooleanField(default=False)
    rows = models.JSONField(default=list)
    summary = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    # The newest scan date ("Added") in the file. The next import counts rows
    # scanned after this as new.
    scanned_through = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.filename or 'import'} ({self.status})"


class ImportAlias(models.Model):
    """A fix-up the owner made for a row the importer could not match, reused next time."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="import_aliases")
    name = models.CharField(max_length=300)
    set_code = models.CharField(max_length=20, blank=True)
    collector_number = models.CharField(max_length=20, blank=True)
    printing = models.ForeignKey("cards.Printing", on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "name", "set_code", "collector_number"], name="importalias_unique")
        ]


class DeckVersion(models.Model):
    """A saved list of a deck's cards. Saved automatically before a round of edits, or by hand with a name."""

    deck = models.ForeignKey(Deck, on_delete=models.CASCADE, related_name="versions")
    created_at = models.DateTimeField(auto_now_add=True)
    label = models.CharField(max_length=120, blank=True)
    # [{"c": card id, "b": board, "q": quantity, "p": printing id or null, "x": proxy, "h": house rule}]
    cards = models.JSONField(default=list)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"{self.deck.name} @ {self.created_at:%Y-%m-%d %H:%M}"

    @property
    def card_count(self):
        return sum(row["q"] for row in self.cards if row["b"] != DeckSlot.Board.SIDEBOARD)


class WishList(models.Model):
    """Cards wanted but not owned: ManaBox wish-list binders, a deck's buy list, or anything added by hand."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wishlists")
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["owner", "name"], name="wishlist_unique_name")]

    def __str__(self):
        return self.name


class WishItem(models.Model):
    wishlist = models.ForeignKey(WishList, on_delete=models.CASCADE, related_name="items")
    card = models.ForeignKey("cards.Card", on_delete=models.CASCADE, related_name="+")
    # A particular version, or any version when empty.
    printing = models.ForeignKey("cards.Printing", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    quantity = models.PositiveSmallIntegerField(default=1)
    foil = models.BooleanField(default=False)
    added_at = models.DateTimeField(auto_now_add=True)
    # Price alert: tell me when it costs this much or less. Set when a sync finds it there.
    alert_below = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    alert_hit_at = models.DateTimeField(null=True, blank=True)
    alert_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ["card__name"]
        constraints = [models.UniqueConstraint(fields=["wishlist", "card", "foil"], name="wishitem_unique")]

    def __str__(self):
        return f"{self.quantity}x {self.card.name}"


class ArenaCard(models.Model):
    """A card in a player's MTG Arena collection. Arena counts a card across all its printings, and one copy
    serves every deck, so this is just a count per card; each Arena import replaces the lot."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="arena_cards")
    card = models.ForeignKey("cards.Card", on_delete=models.CASCADE, related_name="+")
    count = models.PositiveSmallIntegerField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["card__name"]
        constraints = [models.UniqueConstraint(fields=["owner", "card"], name="arenacard_unique")]

    def __str__(self):
        return f"{self.count}x {self.card.name}"


class AiQuestion(models.Model):
    """A question put to the AI helper about a deck (or the whole collection when there's no deck), and its answer."""

    class Status(models.TextChoices):
        PENDING = "pending", "Thinking"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_questions")
    deck = models.ForeignKey(Deck, null=True, blank=True, on_delete=models.CASCADE, related_name="ai_questions")
    question = models.TextField()
    answer = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.question[:60]


class ValueSnapshot(models.Model):
    """What the collection (deck empty) or one deck was worth at a moment, taken after each card-data sync and import."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="value_snapshots")
    deck = models.ForeignKey(Deck, null=True, blank=True, on_delete=models.CASCADE, related_name="value_snapshots")
    taken_at = models.DateTimeField()
    value = models.DecimalField(max_digits=12, decimal_places=2)
    cards = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["taken_at"]
        indexes = [models.Index(fields=["owner", "deck", "taken_at"])]

    def __str__(self):
        return f"{self.taken_at:%Y-%m-%d} {self.value}"


class SavedSearch(models.Model):
    """A card search kept under a name, to run again in one click."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_searches")
    name = models.CharField(max_length=80)
    query = models.CharField(max_length=2000)  # the search page's query string
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["owner", "name"], name="savedsearch_unique_name")]

    def __str__(self):
        return self.name
