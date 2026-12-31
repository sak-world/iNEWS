"""Local preview and feed editor. Only the loopback server supports writes."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Lock
from urllib.parse import urlsplit

from collect import collect_pool
from feeds import CONFIG, ROOT, fetch_feed, load_feeds, validate, write_json
from livewire import publish

FILES = {
    "/": "index.html",
    "/admin/": "admin/index.html",
    "/admin/index.html": "admin/index.html",
    "/admin/feeds.js": "admin/feeds.js",
    "/admin/feeds.css": "admin/feeds.css",
    "/admin/snapshot.json": "admin/snapshot.json",
    "/collector/feeds.json": "collector/feeds.json",
    "/tn-ta/": "tn-ta/index.html",
    "/tn-ta/index.html": "tn-ta/index.html",
    "/tn-ta/livewire.json": "tn-ta/livewire.json",
    "/tn-ta/district/": "tn-ta/district/index.html",
    "/tn-ta/district/index.html": "tn-ta/district/index.html",
    "/tn-ta/district-livewire.json": "tn-ta/district-livewire.json",
    "/tn-ta/panchangam/": "tn-ta/panchangam/index.html",
}
TYPES = {"html": "text/html", "js": "text/javascript", "css": "text/css", "json": "application/json"}
SAVE_LOCK = Lock()
COLLECTION_LOCK = Lock()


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
        if self.path not in ("/admin/api/test", "/admin/api/save", "/admin/api/collect"):
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 1024 * 1024:
                return self.send_error(413)
            request = json.loads(self.rfile.read(size))
            if not isinstance(request, dict):
                raise ValueError("Expected a JSON object.")
            if self.path.endswith("/test"):
                _, stats = fetch_feed({"id": "Test", "url": request.get("url")})
                return self.reply(200, stats)
            if self.path.endswith("/collect"):
                if not COLLECTION_LOCK.acquire(blocking=False):
                    return self.reply(409, {"error": "A collection is already running."})
                try:
                    pool = collect_pool()
                    candidates = publish(pool)
                    return self.reply(200, {"stories": pool["count"], "candidates": candidates})
                finally:
                    COLLECTION_LOCK.release()

            feeds = validate(request.get("feeds"))
            current = load_feeds()
            if current != request.get("original"):
                return self.reply(409, {"error": "Feeds changed elsewhere. Reload before editing."})
            active = {(f["id"], f["url"]) for f in current if f["enabled"]}
            for feed in feeds:
                if feed["enabled"] and (feed["id"], feed["url"]) not in active:
                    fetch_feed(feed)
            with SAVE_LOCK:
                if current != load_feeds():
                    return self.reply(409, {"error": "Feeds changed elsewhere. Reload before editing."})
                write_json(CONFIG, feeds)
            self.reply(200, feeds)
        except ValueError as exc:
            self.reply(400, {"error": str(exc)})
        except OSError:
            self.reply(500, {"error": "Could not read or save collector/feeds.json."})


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 8001), Handler) as server:
        print("Local feed editor at http://127.0.0.1:8001/admin/", flush=True)
        server.serve_forever()
