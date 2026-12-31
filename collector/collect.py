from datetime import datetime, timezone
from email.utils import format_datetime
import hashlib
import json
import time
from urllib.parse import urlsplit

from feeds import DISTRICTS, POOL, ROOT, Busy, fetch_feed, load_feeds, write_json

SNAPSHOT = ROOT / "admin/snapshot.json"
PAUSE = 3            # Seconds between requests to the same site.
RETRY_WAIT = 20      # Default wait before the single retry.
MAX_WAIT = 60        # Give up instead if the site asks for longer.
REUSE_HOURS = 6


class Fetcher:
    """Space out requests to each site and retry once when it is busy."""

    def __init__(self):
        self.last, self.refused = {}, set()

    def request(self, feed, host):
        if host in self.last:
            time.sleep(max(0, self.last[host] + PAUSE - time.monotonic()))
        try:
            return fetch_feed(feed)
        finally:
            self.last[host] = time.monotonic()

    def fetch(self, feed):
        host = urlsplit(feed["url"]).hostname
        try:
            return self.request(feed, host)
        except Busy as exc:
            wait = RETRY_WAIT if exc.retry_after is None else exc.retry_after
            # After a failed retry, do not keep pressing the same site.
            if host in self.refused or wait > MAX_WAIT:
                raise
            print(feed["id"], exc, f"Retrying in {wait}s")
            time.sleep(wait)
            try:
                return self.request(feed, host)
            except Busy:
                self.refused.add(host)
                raise


def recent_stories(source, now):
    """Stories this feed delivered to the last snapshot, up to six hours old."""
    try:
        rows = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["rows"]
    except (OSError, ValueError, KeyError):
        return []
    return [dict(source=source, title=title, link=link, summary="",
                 published=format_datetime(datetime.fromtimestamp(stamp, timezone.utc), usegmt=True),
                 id=hashlib.md5(title.lower().encode()).hexdigest())
            for origin, stamp, title, link in rows
            if origin == source and now - stamp <= REUSE_HOURS * 3600]


def collect(feeds):
    seen, report = {}, []
    wire = {f["id"] for f in feeds if f["livewire"]}
    fetcher, now = Fetcher(), time.time()
    for feed in feeds:
        if not feed["enabled"] or feed["id"] in DISTRICTS:
            continue
        source = feed["id"]
        status = {key: feed[key] for key in ("id", "name", "livewire")}
        report.append(status)
        try:
            items, stats = fetcher.fetch(feed)
            status.update(stats)
            print(source, stats["count"], "items")
        except ValueError as exc:
            items = recent_stories(source, now)
            status.update(count=0, error=str(exc), reused=len(items))
            print(source, "ERR", exc, f"Reusing {len(items)} recent stories")
        for item in items:
            # A copy from a general feed must not hide a Live Wire source.
            old = seen.get(item["id"])
            if not old or (old["source"] not in wire and source in wire):
                seen[item["id"]] = item

    return {"collected_at": datetime.now(timezone.utc).isoformat(),
            "feeds": report, "count": len(seen), "items": list(seen.values())}


def collect_pool():
    pool = collect(load_feeds())
    # Reused stories alone must not make an old snapshot look new.
    if not any(feed["count"] for feed in pool["feeds"]):
        raise ValueError("No feeds delivered stories. Keeping the previous publication.")
    write_json(POOL, pool, indent=1)
    print("pool", pool["count"], POOL)
    return pool


if __name__ == "__main__":
    try:
        collect_pool()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
