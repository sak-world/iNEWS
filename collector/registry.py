"""One editable source list. feeds.json is an output for existing clients."""
import argparse
import json
import re
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from regional import HOSTS
from feeds import DISTRICTS, ROOT, feed_url, source_type, validate, write_json

DIRECTORY = ROOT / "collector/feed-directory.json"
EXPORT = ROOT / "collector/feeds.json"
SLUGS = {d["slug"] for d in DISTRICTS.values()}
COLLECTED = ("main", "district", "samayam", "regional")
EDITOR_LIMIT = 250


def canonical(url):
    parts = urlsplit(url)
    query = urlencode(sorted(parse_qsl(parts.query, keep_blank_values=True)), safe=":")
    path = quote(parts.path or "/", safe="/%-._~")
    result = urlunsplit((parts.scheme, parts.netloc.lower(), path, query, ""))
    feed_url(result)
    return result


def configured(rows, *, editor=False):
    """Preserve input order and the exact shape consumed by the main collector."""
    result = []
    for row in rows:
        if row["route"] not in (COLLECTED if editor else ("main", "district")):
            continue
        feed = dict(id=row["configured"], name=row["name"], url=row["url"],
                    enabled=row["enabled"], livewire=row["livewire"])
        if "type" in row:
            feed["type"] = row["type"]
        result.append(feed)
    return result


def samayam_urls(rows):
    return {r["district"]: r["url"] for r in rows if r["route"] == "samayam" and r["enabled"]}


def check(rows):
    ids, urls, slugs = set(), set(), set()
    for row in rows:
        key, route, source = row["id"], row["route"], row["configured"]
        url = feed_url(row["url"])
        normalized = canonical(row["url"])
        if key.lower() in ids or normalized in urls:
            raise ValueError(f"Duplicate directory ID or URL for {key}.")
        ids.add(key.lower())
        urls.add(normalized)
        if route in ("review", "reference"):
            if source is not None or row["enabled"] is not False or row["livewire"] is not False:
                raise ValueError("Review and reference entries must stay inactive.")
            continue
        if route not in COLLECTED or not isinstance(source, str):
            raise ValueError(f"Invalid collection route for {key}.")
        if (source in DISTRICTS) != (route == "district"):
            raise ValueError("District search IDs are reserved.")
        if route == "district" and row["district"] != DISTRICTS[source]["slug"]:
            raise ValueError("District mapping does not match the feed ID.")
        if route == "regional":
            publisher, slug = row["publisher"], row["district"]
            statewide = publisher in ("MaalaiMalar", "MaalaiMurasu")
            valid_scope = slug is None if statewide else slug in SLUGS
            if (HOSTS.get(publisher) != url.hostname or row["livewire"] or row["language"] != "ta"
                    or source_type(row) != "website" or row["kind"] != "website"
                    or not valid_scope):
                raise ValueError(f"Invalid regional edition for {key}.")
        if route == "samayam":
            slug = row["district"]
            if (slug not in SLUGS or slug in slugs or row["livewire"] or source_type(row) != "rss"
                    or url.hostname != "tamil.samayam.com" or url.query
                    or not re.fullmatch(r"/tamil-nadu/[a-z-]+/rssfeed/\d+\.xml", url.path)):
                raise ValueError("Samayam requires a unique district, Tamil RSS URL and Live Wire off.")
            slugs.add(slug)
    validate(configured(rows, editor=True), limit=EDITOR_LIMIT)
    validate(configured(rows))
    return rows


def read_registry():
    return check(json.loads(DIRECTORY.read_text(encoding="utf-8")))


def apply_edits(rows, feeds):
    """Only change configured entries. Review metadata is never supplied by the browser."""
    validate(feeds, limit=EDITOR_LIMIT)
    old = {r["configured"]: r for r in rows if r["configured"]}
    inactive = {canonical(r["url"]): r for r in rows if not r["configured"]}
    result = []
    for feed in feeds:
        key = feed["id"]
        prior = old.get(key)
        if prior is None:
            prior = inactive.pop(canonical(feed["url"]), None)
            if prior and prior["route"] == "reference":
                raise ValueError("Reference websites cannot be enabled as news feeds.")
            slug = DISTRICTS.get(key, {}).get("slug")
            prior = dict(prior or dict(id=key, category="Main sources", district=slug,
                                       language="und", repaired=False),
                         configured=key, route="district" if slug else "main")
        if prior["route"] == "regional" and prior["url"] != feed["url"]:
            raise ValueError("Edition URLs must be verified before changing the district mapping.")
        row = dict(prior)
        if "type" not in feed:
            row.pop("type", None)
        row.update({k: v for k, v in feed.items() if k != "id"})
        if prior.get("url") != row["url"] or source_type(prior) != source_type(row):
            host = urlsplit(row["url"]).hostname
            row.update(publisher=host.removeprefix("www."), repaired=False,
                       kind="search" if host == "news.google.com" else source_type(row))
        result.append(row)
    retained = {f["id"] for f in feeds}
    for key, row in old.items():
        if key not in retained and row["route"] != "main":
            raise ValueError("Disable district sources instead of deleting their mappings.")
    return check(result + list(inactive.values()))


def save_registry(rows):
    check(rows)
    previous = read_registry()
    write_json(DIRECTORY, rows)
    try:
        if configured(previous) != configured(rows):
            write_json(EXPORT, configured(rows))
    except OSError:
        write_json(DIRECTORY, previous)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", action="store_true", help="Refresh the compatibility file")
    args = parser.parse_args()
    rows = read_registry()
    if args.export:
        write_json(EXPORT, configured(rows))
    if json.loads(EXPORT.read_text()) != configured(rows):
        raise SystemExit("Stale feeds.json. Run python3 collector/registry.py --export")
    print(len(rows), "entries,", len(configured(rows)), "legacy feeds,", len(samayam_urls(rows)), "Samayam")
