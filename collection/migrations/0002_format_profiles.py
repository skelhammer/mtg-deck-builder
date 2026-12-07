from django.db import migrations

PROFILES = [
    {
        "slug": "commander",
        "name": "Commander",
        "deck_size": 100,
        "deck_size_exact": True,
        "copy_limit": 1,
        "has_commander": True,
        "uses_color_identity": True,
        "sideboard_size": 0,
        "legality_key": "commander",
    },
    {
        "slug": "standard",
        "name": "Standard",
        "deck_size": 60,
        "deck_size_exact": False,
        "copy_limit": 4,
        "has_commander": False,
        "uses_color_identity": False,
        "sideboard_size": 15,
        "legality_key": "standard",
    },
]


def create_profiles(apps, schema_editor):
    FormatProfile = apps.get_model("collection", "FormatProfile")
    for profile in PROFILES:
        FormatProfile.objects.update_or_create(slug=profile["slug"], defaults=profile)


def remove_profiles(apps, schema_editor):
    apps.get_model("collection", "FormatProfile").objects.filter(slug__in=[p["slug"] for p in PROFILES]).delete()


class Migration(migrations.Migration):
    dependencies = [("collection", "0001_initial")]
    operations = [migrations.RunPython(create_profiles, remove_profiles)]
