from .models import SyncLog


def last_sync(request):
    """Expose the last successful sync time so every price can show its age."""
    if not request.user.is_authenticated:
        return {}
    last = SyncLog.objects.filter(status=SyncLog.Status.SUCCESS).only("finished_at").first()
    return {"last_sync_at": last.finished_at if last else None}
