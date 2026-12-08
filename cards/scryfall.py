"""Small Scryfall client: the bulk-data index, streamed downloads and image fetches.

Scryfall asks clients to send a User-Agent and Accept header and to stay under
10 requests per second (2 per second on search). Bulk downloads come from their
CDN and are not rate limited, but we still make only a handful of calls per sync.
https://scryfall.com/docs/api/rate-limits
"""

import gzip
import json
import time
from pathlib import Path

import httpx
from django.conf import settings

API_ROOT = "https://api.scryfall.com"
ALLOWED_IMAGE_HOSTS = ("cards.scryfall.io", "svgs.scryfall.io")
MIN_INTERVAL = 0.11  # seconds between API calls, just under 10/sec


class ScryfallError(RuntimeError):
    pass


class ScryfallClient:
    def __init__(self, transport=None, timeout=60.0):
        self._last_call = 0.0
        self.http = httpx.Client(
            headers={
                "User-Agent": settings.SCRYFALL_USER_AGENT,
                "Accept": "application/json;q=0.9,*/*;q=0.8",
            },
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )

    def close(self):
        self.http.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _throttle(self):
        wait = MIN_INTERVAL - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    def bulk_index(self):
        """Return {type: entry} for every bulk file Scryfall publishes."""
        self._throttle()
        response = self.http.get(f"{API_ROOT}/bulk-data")
        if response.status_code != 200:
            raise ScryfallError(f"Scryfall bulk-data index returned HTTP {response.status_code}")
        return {entry["type"]: entry for entry in response.json()["data"]}

    def sets(self):
        """Every set Scryfall knows (one request: the list isn't paged)."""
        self._throttle()
        response = self.http.get(f"{API_ROOT}/sets")
        if response.status_code != 200:
            raise ScryfallError(f"Scryfall set list returned HTTP {response.status_code}")
        return response.json()["data"]

    def download(self, url, dest: Path, progress=None):
        """Stream a file to disk (atomically, via a .part file). Returns the path."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        with self.http.stream("GET", url) as response:
            if response.status_code != 200:
                raise ScryfallError(f"Download of {url} returned HTTP {response.status_code}")
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            last_report = 0.0
            with part.open("wb") as fh:
                # If the CDN ever sends Content-Encoding: gzip, httpx decodes it and we
                # store plain JSONL; iter_jsonl reads either form.
                for chunk in response.iter_bytes(chunk_size=1 << 20):
                    fh.write(chunk)
                    done += len(chunk)
                    if progress and time.monotonic() - last_report > 1:
                        progress(done, total)
                        last_report = time.monotonic()
        part.replace(dest)
        return dest

    def fetch_image(self, url):
        host = httpx.URL(url).host
        if host not in ALLOWED_IMAGE_HOSTS:
            raise ScryfallError(f"Refusing to fetch image from unexpected host {host!r}")
        response = self.http.get(url, headers={"Accept": "image/*"})
        if response.status_code != 200:
            raise ScryfallError(f"Image fetch returned HTTP {response.status_code}")
        return response.content


def iter_jsonl(path: Path):
    """Yield one object per line of a (possibly gzipped) JSON Lines file."""
    with path.open("rb") as probe:
        is_gzip = probe.read(2) == b"\x1f\x8b"
    opener = gzip.open if is_gzip else open
    with opener(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)
