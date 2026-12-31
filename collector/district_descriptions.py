"""Optional publisher enrichment. Never add a headline from a publisher feed."""
from html import unescape
from html.parser import HTMLParser
from http.client import HTTPException
import re
import time
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from district_publishers import (cards, district_cards, page_data, listing_url,
                                 dinamalar_intro, dinamalar_listing, dinamalar_cards, DINAMALAR_TN)
from feeds import Busy, download, parse_rss, published
from website_reader import clean

PUBLISHERS = {
    "Dinamalar": ("dinamalar", "www.dinamalar.com"),
    "Dinakaran": ("dinakaran", "www.dinakaran.com"),
    "ThanthiTV": ("thanthi tv", "www.thanthitv.com"),
    "MaalaiMalar": ("maalai malar", "www.maalaimalar.com"),
    "DailyThanthiTN": ("daily thanthi", "www.dailythanthi.com"),
    "HinduTamilTN": ("hindu tamil thisai", "www.hindutamil.in"),
}
BY_NAME = {name: key for key, (name, _) in PUBLISHERS.items()}


def key_for(title, stamp):
    return clean(unescape(title)).replace("ா்", "ர்"), stamp


def introduction(html):
    # Skip short datelines, never cut a sentence at a character limit.
    html = re.sub(r"<(script|style|figure|aside)\b[^>]*>.*?</\1>", "", html, flags=re.S | re.I)
    for block in re.split(r"</p\s*>", html, flags=re.I)[:3]:
        text = clean(unescape(re.sub(r"<[^>]*>", " ", block)))
        text = text.split("|", 1)[0].strip().replace("\u200b", "")
        if len(re.findall("[\u0b80-\u0bff]", text)) < 20:
            continue
        match = re.match(r"(.{30,320}?(?<!\.)\.)(?:\s|$)", text)
        if match and not match[1].endswith(("ரூ.", "திரு.", "டாக்டர்.")):
            return match[1]
        if len(text) <= 320 and not re.search(r"[a-zA-Z]{3,} [a-zA-Z]{3,} [a-zA-Z]{3,}", text):
            return text
        break
    return ""


class Metadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields = {}

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            a = dict(attrs)
            self.fields[a.get("property") or a.get("name")] = clean(a.get("content"))


def publisher_rows(data, source):
    # Apply the existing XML checks before reading the optional content field.
    items = parse_rss(data, source)
    bodies = {clean(node.findtext("link")): node.findtext(
        "{http://purl.org/rss/1.0/modules/content/}encoded", "")
        for node in ET.fromstring(data).findall("channel/item")}
    for item in items:
        item["lead"] = bodies.get(item["link"], "")
    return items


class Descriptions:
    def __init__(self, feeds, usable, limit=2):
        self.feeds = {f["id"]: f for f in feeds if f["enabled"] and f["id"] in PUBLISHERS
                      and urlsplit(f["url"]).hostname == PUBLISHERS[f["id"]][1]}
        self.usable = usable
        self.limit = limit
        self.index = {}
        self.loaded = set()
        self.paused = set()
        self.cache = {}
        self.last = {}
        self.calls = {}
        self.links = {}
        self.retry_after = {}

    def add(self, source, items):
        index = self.index.setdefault(source, {})
        for item in items:
            key = key_for(item["title"], item.get("stamp") or published(item))
            matches = index.setdefault(key, {})
            matches.setdefault(item["link"], item)

    def request(self, source, url):
        if source in self.last:
            time.sleep(max(0, self.last[source] + 3 - time.monotonic()))
        try:
            data, final = download(url, with_url=True)
            if urlsplit(final).hostname != PUBLISHERS[source][1]:
                raise ValueError("Unexpected publisher redirect")
            return data
        except Busy as exc:
            self.retry_after[source] = max(900, exc.retry_after or 0)
            self.paused.add(source)
            self.calls[source] = self.limit
            raise
        finally:
            self.last[source] = time.monotonic()

    def load(self, source, url):
        if url in self.loaded or source in self.paused:
            return
        self.loaded.add(url)
        data = self.request(source, url)
        if source == "Dinamalar" and url != listing_url(source, None):
            self.add(url, dinamalar_cards(data.decode()))
            return
        if source in ("ThanthiTV", "MaalaiMalar"):
            items = cards(page_data(data.decode(), "static-page"))
        elif source == "Dinakaran":
            items = district_cards(data.decode())
        else:
            items = publisher_rows(data, source)
        self.add(url if source == "Dinakaran" else source, items)
        return items

    def matches(self, source, key):
        index = self.index.get(source, {})
        if source == "Dinamalar":
            # RSS timestamps precede Google by up to three whole minutes.
            return {url: item for lag in (0, 60, 120, 180)
                    for url, item in index.get((key[0], key[1] - lag), {}).items()}
        return index.get(key, {})

    def lookup(self, source, row, slug=None):
        url = listing_url(source, slug) or self.feeds.get(source, {}).get("url")
        if not url or row.get("summary") or source in self.paused:
            return
        key = key_for(row["title"], row["published"])
        cache_key = (url, key, slug if source == "Dinamalar" else None)
        if cache_key not in self.cache:
            self.cache[cache_key] = ""
            try:
                self.load(source, url)
                matches = self.matches(url if source == "Dinakaran" else source, key)
                if not matches and source == "Dinamalar" and slug:
                    district_url = dinamalar_listing(slug)
                    self.load(source, district_url)
                    matches = self.matches(district_url, key)
                if not matches and source == "Dinamalar":
                    self.load(source, DINAMALAR_TN)
                    matches = self.matches(DINAMALAR_TN, key)
                if len(matches) == 1:
                    item = next(iter(matches.values()))
                    self.links[source, key] = item["link"]
                    self.cache[cache_key] = self.extract(source, item)
            except (ValueError, OSError, HTTPException, ET.ParseError, AssertionError, RecursionError):
                pass  # Optional enrichment must never drop the Google News result.
        if self.cache[cache_key]:
            row["summary"] = self.cache[cache_key]

    def extract(self, source, item):
        title = item["title"]
        for field in ("summary", "lead"):
            text = introduction(item.get(field, ""))
            if self.usable(title, text):
                return text
        url = urlsplit(item["link"])
        if (not item["link"].isascii() or url.scheme != "https" or url.hostname != PUBLISHERS[source][1]
                or self.calls.get(source, 0) >= self.limit):
            return ""
        self.calls[source] = self.calls.get(source, 0) + 1
        parser = Metadata()
        html = self.request(source, item["link"]).decode("utf-8")
        if source == "Dinamalar":
            text = introduction(dinamalar_intro(html, title))
            if self.usable(title, text):
                return text
        parser.feed(html)
        parser.close()
        for field in ("og:description", "description"):
            text = introduction(parser.fields.get(field, ""))
            if self.usable(title, text):
                return text
        return ""
