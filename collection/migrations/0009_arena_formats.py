from django.db import migrations

# MTG Arena's constructed formats. Brawl decks are singleton with a commander, like Commander,
# but use Arena's own ban lists (Scryfall's "brawl" is Historic Brawl).
PROFILES = [
    {"slug": "historic-brawl", "name": "Historic Brawl", "deck_size": 100, "deck_size_exact": True, "copy_limit": 1,
     "has_commander": True, "uses_color_identity": True, "sideboard_size": 0, "legality_key": "brawl", "arena_only": True},
    {"slug": "standard-brawl", "name": "Standard Brawl", "deck_size": 60, "deck_size_exact": True, "copy_limit": 1,
     "has_commander": True, "uses_color_identity": True, "sideboard_size": 0, "legality_key": "standardbrawl", "arena_only": True},
    {"slug": "historic", "name": "Historic", "deck_size": 60, "deck_size_exact": False, "copy_limit": 4,
     "has_commander": False, "uses_color_identity": False, "sideboard_size": 15, "legality_key": "historic", "arena_only": True},
    {"slug": "timeless", "name": "Timeless", "deck_size": 60, "deck_size_exact": False, "copy_limit": 4,
     "has_commander": False, "uses_color_identity": False, "sideboard_size": 15, "legality_key": "timeless", "arena_only": True},
    {"slug": "alchemy", "name": "Alchemy", "deck_size": 60, "deck_size_exact": False, "copy_limit": 4,
     "has_commander": False, "uses_color_identity": False, "sideboard_size": 15, "legality_key": "alchemy", "arena_only": True},
]


def create_profiles(apps, schema_editor):
    FormatProfile = apps.get_model("collection", "FormatProfile")
    for profile in PROFILES:
        FormatProfile.objects.update_or_create(slug=profile["slug"], defaults=profile)


def remove_profiles(apps, schema_editor):
    apps.get_model("collection", "FormatProfile").objects.filter(slug__in=[p["slug"] for p in PROFILES]).delete()


class Migration(migrations.Migration):
    dependencies = [("collection", "0008_arena")]
    operations = [migrations.RunPython(create_profiles, remove_profiles)]
