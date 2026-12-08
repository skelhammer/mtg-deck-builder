from django.core.management.base import BaseCommand

from cards.precons import sync_precons


class Command(BaseCommand):
    help = "Load every precon deck ever sold from MTGJSON (weekly; --force to load now)."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Load even if loaded in the last week")

    def handle(self, *args, force=False, **options):
        count = sync_precons(progress=lambda m: self.stdout.write(m), force=force)
        self.stdout.write("Precons are up to date." if count is None else f"Loaded {count:,} precon decks.")
