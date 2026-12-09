"""Give each deck's place in the collection (the binder it was made from) the deck's current name:
renaming a deck didn't rename it before."""

from django.db import migrations


def sync(apps, schema_editor):
    Deck = apps.get_model("collection", "Deck")
    OwnedCopy = apps.get_model("collection", "OwnedCopy")
    for deck in Deck.objects.exclude(source_binder=""):
        new = " ".join(deck.name.split())
        old = deck.source_binder
        if new == old or len(new) > 100:
            continue
        if OwnedCopy.objects.filter(owner_id=deck.owner_id, location=new).exists():
            continue  # another binder already has that name: leave both alone
        OwnedCopy.objects.filter(owner_id=deck.owner_id, location=old).update(location=new)
        deck.source_binder = new
        deck.save(update_fields=["source_binder"])


class Migration(migrations.Migration):
    dependencies = [("collection", "0018_price_alerts")]
    operations = [migrations.RunPython(sync, migrations.RunPython.noop)]
