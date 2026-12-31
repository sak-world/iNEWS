"""Extract dated stories from a public listing. No scripts or linked pages run."""
from datetime import datetime, timezone
from email.utils import format_datetime
import hashlib
from html.parser import HTMLParser
import json
from urllib.parse import urljoin, urlsplit, urldefrag


def clean(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def reference(value):
    if isinstance(value, dict):
        value = value.get("url") or value.get("@id")
    return clean(value)


def structured(node):
    if isinstance(node, list):
        for child in node:
            yield from structured(child)
    elif isinstance(node, dict):
        kinds = node.get("@type", [])
        if isinstance(kinds, str):
            kinds = [kinds]
        if isinstance(kinds, list) and any(clean(k).endswith(("Article", "BlogPosting")) for k in kinds):
            yield {"title": node.get("headline") or node.get("name"),
                   "link": reference(node.get("url")) or reference(node.get("mainEntityOfPage"))
                           or reference(node.get("@id")),
                   "date": node.get("datePublished"), "summary": node.get("description")}
        for key in ("@graph", "itemListElement", "item", "mainEntity", "hasPart"):
            yield from structured(node.get(key))


class Listing(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.card = self.field = self.script = None
        self.anchor = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and clean(attrs.get("type")).lower().split(";")[0] == "application/ld+json":
            self.script = []
        if tag == "article":
            self.card = {}
            self.field = None
            self.anchor = ""
        if self.card is None:
            return
        if tag == "a":
            self.anchor = clean(attrs.get("href"))
            if self.anchor:
                self.card.setdefault("link", self.anchor)
                if self.field == "title":
                    self.card["link"] = self.anchor
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6") and not self.card.get("title"):
            self.field = "title"
            if self.anchor:
                self.card["link"] = self.anchor
        elif tag == "p" and not self.card.get("summary"):
            self.field = "summary"
        if tag == "time" and attrs.get("datetime") and attrs.get("itemprop") != "dateModified":
            self.card.setdefault("date", attrs["datetime"])
        if attrs.get("itemprop") == "datePublished" and attrs.get("content"):
            self.card["date"] = attrs["content"]

    def handle_data(self, data):
        if self.script is not None:
            self.script.append(data)
        elif self.card is not None and self.field:
            self.card[self.field] = self.card.get(self.field, "") + data

    def handle_endtag(self, tag):
        if tag == "script" and self.script is not None:
            try:
                self.rows.extend(structured(json.loads("".join(self.script))))
            except (ValueError, RecursionError):
                pass  # A malformed metadata block need not hide usable article cards.
            self.script = None
        if tag == "a":
            self.anchor = ""
        if tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6"):
            self.field = None
        if tag == "article" and self.card is not None:
            self.rows.append(self.card)
            self.card = None


def parse_website(data, source, base):
    parser = Listing()
    parser.feed(data.decode("utf-8-sig"))
    parser.close()
    items, links, ids = [], set(), set()
    for row in parser.rows:
        title, href = clean(row.get("title")), clean(row.get("link"))
        if not title or not href or href.startswith("#"):
            continue
        try:
            link = urldefrag(urljoin(base, href)).url
            parts = urlsplit(link)
            if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                    or parts.port not in (None, 443) or link == base):
                continue
            date = datetime.fromisoformat(clean(row.get("date")).replace("Z", "+00:00"))
            if not date.tzinfo or date.timestamp() <= 0:
                continue
            stamp = format_datetime(date.astimezone(timezone.utc), usegmt=True)
            key = hashlib.md5(title.lower().encode()).hexdigest()
        except (ValueError, OverflowError, OSError):
            continue
        if link in links or key in ids:
            continue
        links.add(link)
        ids.add(key)
        items.append(dict(source=source, title=title, link=link, published=stamp,
                          summary=clean(row.get("summary")), id=key))
    if not items:
        raise ValueError("No dated stories found. Use a public listing with JSON-LD articles or article cards with a heading, link and time including timezone.")
    return items
