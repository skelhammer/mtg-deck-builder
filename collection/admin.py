from django.contrib import admin

from .models import Deck, DeckSlot, FormatProfile, OwnedCopy


@admin.register(FormatProfile)
class FormatProfileAdmin(admin.ModelAdmin):
    list_display = ("name", "deck_size", "copy_limit", "has_commander", "legality_key")


@admin.register(OwnedCopy)
class OwnedCopyAdmin(admin.ModelAdmin):
    list_display = ("printing", "owner", "quantity", "condition", "finish", "location")
    raw_id_fields = ("printing",)
    list_filter = ("condition", "finish")


class DeckSlotInline(admin.TabularInline):
    model = DeckSlot
    raw_id_fields = ("card", "preferred_printing")
    extra = 0


@admin.register(Deck)
class DeckAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "format", "target_bracket")
    inlines = [DeckSlotInline]
