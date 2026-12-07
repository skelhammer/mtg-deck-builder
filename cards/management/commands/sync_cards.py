from django.core.management.base import BaseCommand, CommandError

from cards.models import SyncLog
from cards.sync import SOURCE, run_sync, running_sync


class Command(BaseCommand):
    help = "Download Scryfall bulk data (cards, printings, prices, tags) and load it."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Re-import even if Scryfall's files are unchanged.")

    def handle(self, *args, force=False, **options):
        if running_sync():
            raise CommandError("A sync is already running.")
        sync_log = SyncLog.objects.create(source=SOURCE)
        try:
            run_sync(sync_log, force=force)
        except Exception as exc:
            raise CommandError(f"Sync failed: {exc}") from exc
        self.stdout.write(self.style.SUCCESS(sync_log.message))
