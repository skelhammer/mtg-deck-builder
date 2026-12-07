"""What a player owns and how it is built into decks."""

from django.conf import settings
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
    target_bracket = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    upgrade_budget = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    per_card_cap = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["owner", "name"], name="deck_unique_name")]

    def __str__(self):
        return self.name


class DeckSlot(models.Model):
    """A card in a deck. It names the card, not a copy, so any owned printing can fill it."""

    class Board(models.TextChoices):
        COMMANDER = "commander", "Commander"
        MAIN = "main", "Main deck"
        SIDEBOARD = "sideboard", "Sideboard"

    deck = models.ForeignKey(Deck, on_delete=models.CASCADE, related_name="slots")
    card = models.ForeignKey("cards.Card", on_delete=models.PROTECT, related_name="deck_slots")
    board = models.CharField(max_length=10, choices=Board.choices, default=Board.MAIN)
    quantity = models.PositiveSmallIntegerField(default=1)
    preferred_printing = models.ForeignKey(
        "cards.Printing", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # A slot shared with another deck on purpose; it does not count against owned copies.
    is_proxy = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["deck", "card", "board"], name="deckslot_unique"),
            models.CheckConstraint(condition=Q(quantity__gte=1), name="deckslot_quantity_positive"),
        ]

    def __str__(self):
        return f"{self.quantity}x {self.card.name} in {self.deck.name}"
