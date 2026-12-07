from django.contrib import admin

from .models import Card, OracleTag, Printing, SyncLog


@admin.register(Card)
class CardAdmin(admin.ModelAdmin):
    list_display = ("name", "type_line", "mana_value", "is_game_changer")
    search_fields = ("name",)
    list_filter = ("is_game_changer",)
    raw_id_fields = ("default_printing",)


@admin.register(Printing)
class PrintingAdmin(admin.ModelAdmin):
    list_display = ("card", "set_code", "collector_number", "rarity", "price_retail")
    search_fields = ("card__name", "set_code")
    raw_id_fields = ("card",)


@admin.register(OracleTag)
class OracleTagAdmin(admin.ModelAdmin):
    list_display = ("slug", "label")
    search_fields = ("slug", "aliases")


@admin.register(SyncLog)
class SyncLogAdmin(admin.ModelAdmin):
    list_display = ("source", "status", "started_at", "finished_at", "rows_changed", "message")
