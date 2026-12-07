"""Card images, cached on disk after the first view so they work offline."""

import logging

from django.conf import settings

from .scryfall import ScryfallClient, ScryfallError

log = logging.getLogger(__name__)


def cache_path(printing, size, face):
    sid = str(printing.scryfall_id)
    return settings.DATA_DIR / "images" / size / sid[:2] / f"{sid}-{face}.jpg"


def get_image(printing, size, face, client=None):
    """Return the cached image path, downloading it first if needed. None if unavailable."""
    path = cache_path(printing, size, face)
    if path.exists():
        return path
    url = printing.image_url(size, face)
    if not url:
        return None
    owns = client is None
    client = client or ScryfallClient(timeout=20)
    try:
        content = client.fetch_image(url)
    except (ScryfallError, OSError) as exc:
        log.warning("Could not fetch image for %s: %s", printing.pk, exc)
        return None
    finally:
        if owns:
            client.close()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(content)
    tmp.replace(path)
    return path
