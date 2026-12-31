"""Shared RSS configuration, download and parsing for the collector and local editor."""
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import tempfile
from datetime import timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, urljoin, urlsplit
import xml.etree.ElementTree as ET

from website_reader import parse_website

ROOT = Path(__file__).resolve().parents[1]
DISTRICTS = json.loads((ROOT / "collector/districts.json").read_text(encoding="utf-8"))
POOL = ROOT / "collector/pool.json"
MAX_BYTES = 5 * 1024 * 1024
# Publishers challenge clients that pretend to be a browser. Say what this is.
USER_AGENT = "iNEWS-RSS-Reader/1.0"


class Busy(ValueError):
    """The server asked for fewer requests. retry_after is in seconds, if given."""

    def __init__(self, status, retry_after):
        super().__init__(f"HTTP {status}")
        self.retry_after = int(retry_after) if (retry_after or "").isdigit() else None


def write_json(path, data, *, indent=2):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8",
                                     delete=False) as tmp:
        try:
            json.dump(data, tmp, ensure_ascii=False, indent=indent)
            tmp.write("\n")
            tmp.close()
            os.chmod(tmp.name, 0o644)
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def feed_url(url):
    if (not isinstance(url, str) or len(url) > 4096 or not url.isascii()
            or re.search(r"[\s\x00-\x1f\\#]", url)):
        raise ValueError("Enter an HTTPS feed URL. Encode spaces and non-ASCII characters.")
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (parts.scheme != "https" or parts.port not in (443, None) or parts.username is not None
            or "." not in host or host.endswith((".local", ".localhost", ".internal"))
            or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", host)):
        raise ValueError("Use a public HTTPS domain without credentials or a custom port.")
    return parts


def validate(feeds, *, limit=100):
    if not isinstance(feeds, list) or not 1 <= len(feeds) <= limit:
        raise ValueError(f"Configure between 1 and {limit} feeds.")
    ids, urls = set(), set()
    for f in feeds:
        if not isinstance(f, dict) or set(f) - {"type"} != {"id", "name", "url", "enabled", "livewire"}:
            raise ValueError("Expected an ID, name, URL, enabled and livewire for every feed.")
        if not isinstance(f["id"], str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", f["id"]):
            raise ValueError("Start the ID with a letter. Use letters, digits, - or _ (48 max).")
        if not isinstance(f["name"], str) or not 1 <= len(f["name"].strip()) <= 60:
            raise ValueError("Provide a feed name of up to 60 characters.")
        if not all(isinstance(f[key], bool) for key in ("enabled", "livewire")):
            raise ValueError("Enabled and Live Wire must be true or false.")
        source_type(f)
        url = feed_url(f["url"])
        if f["id"] in DISTRICTS:
            params = parse_qs(url.query)
            if (source_type(f) != "rss" or f["livewire"] or url.hostname != "news.google.com"
                    or url.path != "/rss/search" or params.get("hl") != ["ta"]
                    or params.get("ceid") != ["IN:ta"] or params.get("gl") != ["IN"]
                    or not params.get("q", [""])[0].endswith(" when:1d")):
                raise ValueError("District feeds require a Tamil Google News 24-hour search and Live Wire off.")
        key = (url.hostname, url.path or "/", url.query)
        if f["id"].lower() in ids or key in urls:
            raise ValueError("This feed ID or URL is already in use.")
        ids.add(f["id"].lower())
        urls.add(key)
    if not any(f["enabled"] and f["livewire"] for f in feeds):
        raise ValueError("Keep at least one enabled feed on Live Wire.")
    return feeds


def load_feeds():
    from registry import configured, read_registry
    return configured(read_registry())


def source_type(feed):
    kind = feed.get("type", "rss")
    if kind not in ("rss", "website"):
        raise ValueError("Choose RSS or Website.")
    return kind


def download(url, *, with_url=False):
    # Connect to the checked address, keeping the DNS name for TLS and HTTP.
    # A redirect must pass the same checks as the initial URL.
    for _ in range(4):
        parts = feed_url(url)
        addresses = socket.getaddrinfo(parts.hostname, 443, type=socket.SOCK_STREAM)
        ips = [ipaddress.ip_address(a[4][0]) for a in addresses]
        if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
            raise ValueError("Feed must resolve to a public address.")
        ip = next((a for a in ips if a.version == 4), ips[0])
        context = ssl.create_default_context()
        conn = http.client.HTTPSConnection(parts.hostname, timeout=20, context=context)
        try:
            with socket.create_connection((str(ip), 443), timeout=20) as sock:
                conn.sock = context.wrap_socket(sock, server_hostname=parts.hostname)
                target = parts.path or "/"
                if parts.query:
                    target += "?" + parts.query
                conn.request("GET", target, headers={"User-Agent": USER_AGENT})
                with conn.getresponse() as response:
                    if response.status in (301, 302, 303, 307, 308) and response.getheader("Location"):
                        url = urljoin(url, response.getheader("Location"))
                        continue
                    if response.status in (429, 503):
                        raise Busy(response.status, response.getheader("Retry-After"))
                    if response.status != 200:
                        raise ValueError(f"HTTP {response.status}")
                    data = response.read(MAX_BYTES + 1)
                    if len(data) > MAX_BYTES:
                        raise ValueError("Source response exceeds 5 MB.")
                    return (data, url) if with_url else data
        finally:
            conn.close()
    raise ValueError("Too many redirects.")


def published(item):
    try:
        date = parsedate_to_datetime(item["published"])
        if not date.tzinfo:
            date = date.replace(tzinfo=timezone.utc)
        return int(date.timestamp())
    except (ValueError, TypeError, OverflowError):
        return 0


def parse_rss(data, source):
    if b"<!DOCTYPE" in data.upper() or b"\x00" in data:
        raise ValueError("Unsupported XML declaration or encoding.")
    root = ET.fromstring(data)
    if root.tag != "rss" or root.find("channel") is None:
        raise ValueError("Expected an RSS channel.")
    items = []
    for node in root.findall("channel/item"):
        title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        if not title or not re.match(r"^https?://[^/\s]", link, re.I):
            continue
        item = dict(source=source, title=title, link=link,
                    published=(node.findtext("pubDate") or "").strip(),
                    summary=(node.findtext("description") or "").strip(),
                    id=hashlib.md5(title.lower().encode()).hexdigest())
        if published(item) > 0:
            items.append(item)
    if not items:
        raise ValueError("No RSS items with a headline, link and valid pubDate.")
    return items


def fetch_feed(feed):
    try:
        if source_type(feed) == "website":
            data, base = download(feed["url"], with_url=True)
            items = parse_website(data, feed["id"], base)
        else:
            items = parse_rss(download(feed["url"]), feed["id"])
    except ET.ParseError:
        raise ValueError("Invalid XML.") from None
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError(f"Connection failed ({type(exc).__name__}).") from None
    except (LookupError, UnicodeError):
        raise ValueError("Unsupported feed encoding.") from None
    return items, {"count": len(items), "newest": max(map(published, items))}
