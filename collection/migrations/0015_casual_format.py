from django.db import migrations

# Casual: for kitchen-table paper decks that follow no tournament format, like most precons
# (theme decks, duel decks, Jumpstart halves). Vintage's card list is the loosest paper one.
PROFILE = {"slug": "casual", "name": "Casual", "deck_size": 40, "deck_size_exact": False, "copy_limit": 4,
           "has_commander": False, "uses_color_identity": False, "sideboard_size": 15, "legality_key": "vintage",
           "arena_only": False}


def create(apps, schema_editor):
    apps.get_model("collection", "FormatProfile").objects.update_or_create(slug=PROFILE["slug"], defaults=PROFILE)


def remove(apps, schema_editor):
    apps.get_model("collection", "FormatProfile").objects.filter(slug=PROFILE["slug"], decks__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [("collection", "0014_deckslot_finish")]
    operations = [migrations.RunPython(create, remove)]
