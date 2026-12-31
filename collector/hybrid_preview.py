"""Read-only district preview. All results live in memory until shutdown."""
import argparse
from collections import Counter
from http.client import HTTPException
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import re
import time
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET

from dev_server import Handler
from district_descriptions import publisher_rows
from summary_quality import candidate, candidates
from district_news import clean, merge_history, normalize, popup_rows
from district_publishers import (cards, dinamalar_cards, dinamalar_listing, district_cards,
                                 listing_url, page_data)
from feeds import DISTRICTS, ROOT, download, feed_url, load_feeds, published

PLACES = json.loads(Path(__file__).with_name("localities.json").read_text())
AMBIGUOUS = set("Mettupalayam Sulur Chidambaram Palani Bhavani Bargur Melur Thirumangalam "
                "Gudalur Attur Papanasam Cumbum Srirangam Arani".split())
PILOT = "chengalpattu,dindigul,nilgiris,tirunelveli"


def subscriptions(data):
    if len(data) > 2**20 or b"\0" in data or b"<!DOCTYPE" in data.upper():
        raise ValueError("Expected UTF-8 OPML up to 1 MiB without DTDs")
    root = ET.fromstring(data)
    if root.tag != "opml" or root.find("body") is None:
        raise ValueError("Expected an OPML body")
    urls = set()
    for node in root.find("body").iter("outline"):
        url = node.get("xmlUrl", "").strip()
        if url:
            try:
                feed_url(url)
            except ValueError:
                continue
            urls.add(url)
    return urls


def district_names(feeds):
    result = {}
    for f in feeds:
        if f["enabled"] and f["id"] in DISTRICTS:
            d = DISTRICTS[f["id"]]
            query = parse_qs(urlsplit(f["url"]).query)["q"][0]
            result[d["slug"]] = [d["name"], *query.removesuffix(" when:1d").split(" OR ")]
    return result


def locality(text, slug, names, scoped=False):
    text = re.sub(r"^\s*[஀-௿]+\s*[:：]\s*", "", text.replace("ா்", "ர்"))
    for name in set(names):
        if name.endswith("ம்"):
            pattern = re.escape(name[:-2]) + "(?:ம்|த்தி[லன]்|த்தை|த்திற்கு)"
        elif name.endswith(("ர்", "ல்")):
            pattern = re.escape(name[:-1]) + "(?:்|ில்|ின்|ுக்கு|ை)"
        elif name.endswith("டு"):
            pattern = re.escape(name[:-2]) + "(?:டு|ட்டில்|ட்டின்|ட்டுக்கு|ட்டை)"
        else:
            pattern = re.escape(name) + "(?:யில்|யின்|யை|க்கு|யிலிருந்து)?"
        if re.search(r"(?<![஀-௿])" + pattern + r"(?![஀-௿])", text):
            return slug
    for town, variants in PLACES.get(slug, {}).items():
        if town in AMBIGUOUS and not scoped:
            continue
        if re.search(r"(?<![஀-௿])(?:" + variants + r")(?:ம்|த்தி[லன]்?|த்தை|யில்|யை|ல்|லில்|ன்|னை|ட்டு|ில்|ிற்கு|ுக்கு|க்கு|லிருந்து|யிலிருந்து|ருக்கு|லுக்கு)?(?![஀-௿])", text):
            return town
    return None


def dinamani(html, path):
    decoder = json.JSONDecoder()
    for match in re.finditer(r'self\.__next_f\.push\(\[1,(")', html):
        try:
            chunk, _ = decoder.raw_decode(html, match.start(1))
        except ValueError:
            continue
        for marker in re.finditer(r'"_raw":', chunk):
            try:
                obj, _ = decoder.raw_decode(chunk, marker.end())
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            slug = "/" + str(obj.get("slug", ""))
            stamp = obj.get("first-published-at") or obj.get("last-published-at")
            if slug.startswith(path + "/") and isinstance(stamp, int):
                yield dict(title=obj.get("headline"), summary=obj.get("subheadline"),
                           stamp=stamp // 1000, link="https://www.dinamani.com" + slug)


def approved_sources(feeds, extra):
    allowed = {f["url"]: f["id"] for f in feeds if f["enabled"]
               and f["id"] not in DISTRICTS and urlsplit(f["url"]).hostname != "news.google.com"}
    configured = {f["url"] for f in feeds}
    for i, url in enumerate(extra):
        if url not in configured and feed_url(url).hostname != "news.google.com":
            allowed[url] = f"ReviewedRSS-{i + 1}"
    return allowed


def sources(allowed, selected, urls):
    for url in sorted(urls & allowed.keys()):
        name = allowed[url]
        yield name, url, None, lambda data, n=name: (
            dict(row, stamp=published(row)) for row in publisher_rows(data, n))
    yield "MaalaiMalar", listing_url("MaalaiMalar", ""), None, lambda data: cards(
        page_data(data.decode(), "static-page"))
    for district in DISTRICTS.values():
        slug, path = district["slug"], district["listing"]
        if slug not in selected:
            continue
        yield "Dinamani", "https://www.dinamani.com" + path, slug, lambda data, p=path: dinamani(data.decode(), p)
        yield "Dinamalar", dinamalar_listing(slug), slug, lambda data: dinamalar_cards(data.decode())
        if url := listing_url("Dinakaran", slug):
            yield "Dinakaran", url, slug, lambda data: district_cards(data.decode())


def collect(selected, feeds, urls, allowed):
    names = district_names(feeds)
    now = int(time.time())
    fresh = {s: {} for s in selected}
    stats, last = {}, {}
    for source, url, scope, parse in sources(allowed, selected, urls):
        key = source + (" / " + scope if scope else "")
        count = stats[key] = Counter(read=0, complete=0, matched=0)
        try:
            time.sleep(max(0, last.get(source, 0) + 2 - time.monotonic()))
            data, final = download(url, with_url=True)
            if scope and final.rstrip("/") != url.rstrip("/"):
                raise ValueError("Unexpected redirect")
            for story in candidates(parse(data), now):
                count["read"] += 1
                if not story:
                    continue
                count["complete"] += 1
                for slug in ([scope] if scope else selected):
                    scoped = bool(scope and (source != "Dinamani" or urlsplit(url).path.count("/") >= 3))
                    match = locality(story["title"], slug, names[slug], scoped)
                    if not match:
                        match = locality(story["summary"], slug, names[slug], scoped)
                    if not match:
                        continue
                    count["matched"] += 1
                    k = normalize(story["title"])
                    if k not in fresh[slug] or fresh[slug][k]["published"] < story["published"]:
                        fresh[slug][k] = story
        except (HTTPException, OSError, ValueError, ET.ParseError, KeyError, TypeError, AttributeError) as exc:
            count["error"] = type(exc).__name__
        last[source] = time.monotonic()
        print(key, dict(count), flush=True)
    return fresh, stats


def measure(rows):
    visible = popup_rows(rows)
    return dict(visible=len(visible), summaries=sum(bool(r.get("summary")) for r in visible))


def preview(selected, feeds, urls, allowed):
    fresh, stats = collect(selected, feeds, urls, allowed)
    results, report = {}, {}
    now = int(time.time())
    for slug in selected:
        path = "/tn-ta/district/" + slug + ".json"
        baseline = json.loads((ROOT / path[1:]).read_text())
        combined = merge_history(baseline, list(fresh[slug].values()), now, slug)
        results[path] = combined
        report[slug] = dict(before=measure(baseline), candidates=len(fresh[slug]), after=measure(combined))
    results["/report.json"] = dict(districts=report, sources=stats)
    return results


class Preview(Handler):
    def send_header(self, name, value):
        if name != "X-iNEWS-Editor":
            super().send_header(name, value)

    def do_POST(self):
        self.send_error(405)

    def do_GET(self):
        if self.headers.get("Host") != self.host:
            return self.send_error(403)
        path = urlsplit(self.path).path
        if path in self.server.results:
            return self.reply(200, self.server.results[path])
        super().do_GET()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--opml", type=Path)
    mode.add_argument("--admin-only", action="store_true", help="Serve local reports without collecting")
    parser.add_argument("--districts", default=PILOT)
    parser.add_argument("--approve-url", action="append", default=[], help="Additional reviewed public RSS URL")
    parser.add_argument("--port", type=int, default=8004)
    args = parser.parse_args()
    if args.admin_only:
        with ThreadingHTTPServer(("127.0.0.1", args.port), Preview) as server:
            server.results = {}
            server.serve_forever()
        raise SystemExit
    feeds = load_feeds()
    selected = list(district_names(feeds)) if args.districts == "all" else args.districts.split(",")
    if set(selected) - district_names(feeds).keys():
        parser.error("Unknown or disabled district")
    with args.opml.open("rb") as stream:
        urls = subscriptions(stream.read(2**20 + 1))
    approved = approved_sources(feeds, args.approve_url)
    print(len(urls & approved.keys()), "configured subscriptions selected,", len(urls - approved.keys()), "unapproved")
    with ThreadingHTTPServer(("127.0.0.1", args.port), Preview) as server:
        server.results = preview(selected, feeds, urls, approved)
        print(server.results["/report.json"]["districts"], flush=True)
        server.serve_forever()
