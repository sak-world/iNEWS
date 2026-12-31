"""Local preview and feed editor. Only the loopback server supports writes."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import time
from threading import Event, Lock, Thread
import traceback
from urllib.parse import urlsplit

from collect import collect_pool
from district_news import collect_districts
from district_worker import run as enrich_districts
from feeds import DISTRICTS
from feeds import ROOT, fetch_feed, load_feeds, source_type, validate
from regional import fetch_group
from registry import EDITOR_LIMIT, apply_edits, configured, read_registry, save_registry
from livewire import publish

FILES = {
    "/": "index.html",
    "/admin/": "admin/index.html",
    "/admin/index.html": "admin/index.html",
    "/admin/directory.js": "admin/directory.js",
    "/admin/regional-health.json": "admin/regional-health.json",
    "/admin/feed-health.json": "admin/feed-health.json",
    "/collector/feed-directory.json": "collector/feed-directory.json",
    "/admin/feeds.js": "admin/feeds.js",
    "/admin/feeds.css": "admin/feeds.css",
    "/admin/snapshot.json": "admin/snapshot.json",
    "/collector/feeds.json": "collector/feeds.json",
    "/tn-ta/": "tn-ta/index.html",
    "/tn-ta/index.html": "tn-ta/index.html",
    "/tn-ta/livewire.json": "tn-ta/livewire.json",
    "/admin/district-status.json": "admin/district-status.json",
    "/collector/districts.json": "collector/districts.json",
    "/tn-ta/district/": "tn-ta/district/index.html",
    "/tn-ta/district/index.html": "tn-ta/district/index.html",
    "/tn-ta/district-livewire.json": "tn-ta/district-livewire.json",
    "/tn-ta/panchangam/": "tn-ta/panchangam/index.html",
}
for district in DISTRICTS.values():
    route = "tn-ta/district/" + district["slug"] + ".json"
    FILES["/" + route] = route
TYPES = {"html": "text/html", "js": "text/javascript", "css": "text/css", "json": "application/json"}
SAVE_LOCK = Lock()
COLLECTION_LOCK = Lock()
ENRICH_WAKE = Event()
ENRICH_LOCK = Lock()


def background_enrichment():
    while True:
        ENRICH_WAKE.wait(900)
        ENRICH_WAKE.clear()
        try:
            print("District summaries", enrich_districts(lock=COLLECTION_LOCK), flush=True)
        except Exception:
            traceback.print_exc()  # Keep the local editor and future retries available.


def schedule_enrichment(*, immediate=True):
    if ENRICH_LOCK.acquire(blocking=False):
        Thread(target=background_enrichment, daemon=True, name="district-enrichment").start()
    if immediate:
        ENRICH_WAKE.set()


class Handler(BaseHTTPRequestHandler):
    @property
    def host(self):
        return "127.0.0.1:" + str(self.server.server_port)

    def reply(self, status, data, kind="json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", TYPES[kind] + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-iNEWS-Editor", "local")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Host") != self.host:
            return self.send_error(403)
        path = urlsplit(self.path).path
        if path and path + "/" in FILES:
            self.send_response(302)
            self.send_header("Location", path + "/")
            self.end_headers()
            return
        if path not in FILES:
            return self.send_error(404)
        file = ROOT / FILES[path]
        if not file.is_file():
            return self.send_error(404)
        self.reply(200, file.read_bytes(), file.suffix[1:])

    def do_POST(self):
        if (self.headers.get("Host") != self.host
                or self.headers.get("Origin") != "http://" + self.host
                or self.headers.get_content_type() != "application/json"):
            return self.send_error(403)
        if self.path not in ("/admin/api/test", "/admin/api/save", "/admin/api/collect", "/admin/api/district-batch"):
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 1024 * 1024:
                return self.send_error(413)
            request = json.loads(self.rfile.read(size))
            if not isinstance(request, dict):
                raise ValueError("Expected a JSON object.")
            if self.path.endswith("/test"):
                if request.get("edition"):
                    row = next((r for r in read_registry() if r["route"] == "regional"
                                and r["configured"] == request["edition"]), None)
                    if row is None:
                        raise ValueError("Unknown edition.")
                    result = fetch_group([row], time.monotonic()+30)[row["id"]]
                    stories = result.get("stories")
                    if not stories:
                        raise ValueError(result.get("reason", "No dated stories on this edition."))
                    return self.reply(200, dict(count=len(stories), newest=max(r["stamp"] for r in stories),
                                                sample=stories[0]["title"][:180]))
                items, stats = fetch_feed({"id": "Test", "url": request.get("url"),
                                           "type": source_type(request)})
                stats["sample"] = items[0]["title"][:180]
                return self.reply(200, stats)
            if self.path.endswith(("/collect", "/district-batch")):
                if not COLLECTION_LOCK.acquire(blocking=False):
                    return self.reply(409, {"error": "A collection is already running."})
                try:
                    if self.path.endswith("/district-batch"):
                        results = collect_districts(load_feeds(), target=request.get("target"))
                        if any("checked" in r and "error" not in r for r in results.values()):
                            schedule_enrichment()
                        return self.reply(200, {
                            "total": len(results),
                            "updated": sum("checked" in r and "error" not in r for r in results.values()),
                            "failed": sum("error" in r for r in results.values()),
                            "suppressed": sum(r.get("suppressed", 0) for r in results.values()),
                            "recent": sum(r.get("skipped") == "recent" for r in results.values()),
                            "retry_until": max((r.get("retry_until", 0) for r in results.values()), default=0),
                        })
                    pool = collect_pool()
                    candidates = publish(pool)
                    return self.reply(200, {"stories": pool["count"], "candidates": candidates})
                finally:
                    COLLECTION_LOCK.release()

            feeds = validate(request.get("feeds"), limit=EDITOR_LIMIT)
            rows = read_registry()
            current = configured(rows, editor=True)
            if current != request.get("original"):
                return self.reply(409, {"error": "Feeds changed elsewhere. Reload before editing."})
            updated = apply_edits(rows, feeds)
            active = {(f["id"], f["url"], source_type(f)) for f in current if f["enabled"]}
            # Existing Samayam URLs can be region-blocked on an editor's network.
            # Re-enabling one still requires its validated district mapping.
            active.update((r["configured"], r["url"], "rss") for r in rows if r["route"] == "samayam")
            active.update((r["configured"], r["url"], "website") for r in rows if r["route"] == "regional")
            for feed in feeds:
                if feed["enabled"] and (feed["id"], feed["url"], source_type(feed)) not in active:
                    fetch_feed(feed)
            with SAVE_LOCK:
                if rows != read_registry():
                    return self.reply(409, {"error": "Feeds changed elsewhere. Reload before editing."})
                save_registry(updated)
            self.reply(200, feeds)
        except ValueError as exc:
            self.reply(400, {"error": str(exc)})
        except OSError:
            self.reply(500, {"error": "Could not read or save the feed registry."})


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 8001), Handler) as server:
        print("Local feed editor at http://127.0.0.1:8001/admin/", flush=True)
        schedule_enrichment(immediate=False)
        server.serve_forever()
