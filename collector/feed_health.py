"""Local, read-only sampling of Tamil RSS. Never writes to the live feed registry."""
import argparse
from collections import Counter
from http.client import HTTPException
import json
import re
import socket
import time
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from district_descriptions import publisher_rows
from district_news import normalize
from registry import read_registry
from feeds import Busy, ROOT, download, load_feeds, published, write_json
from hybrid_preview import district_names, locality
from summary_quality import candidates

REPORT = ROOT / "admin/feed-health.json"


def title_key(title):
    return normalize(re.split(r"\s+-\s+", title)[0].replace("ா்", "ர்"))


def history(names):
    result = {}
    for slug in names:
        path = ROOT / "tn-ta/district" / (slug + ".json")
        rows = json.loads(path.read_text()) if path.exists() else []
        result[slug] = {title_key(r["title"]) for r in rows}
    return result


def evaluate(feed, items, now, names, existing):
    fresh = matched = summaries = duplicates = new = 0
    seen = set()
    scope = feed["district"]
    districts = [scope] if scope else names
    stamped = [dict(item, stamp=published(item)) for item in items]
    for item, story in zip(stamped, candidates(stamped, now)):
        stamp = item["stamp"]
        if not 0 <= now - stamp < 86400:
            continue
        fresh += 1
        summaries += bool(story)
        title = item["title"]
        key = title_key(title)
        hits = [s for s in districts if s in names and
                (locality(title, s, names[s], bool(scope)) or
                 (story and locality(story["summary"], s, names[s], bool(scope))))]
        matched += bool(hits)
        if key and (key in seen or any(key in existing[s] for s in hits)):
            duplicates += 1
        elif hits and story and key:
            new += 1
        if key:
            seen.add(key)
    return dict(status="Fresh" if fresh else "Stale", items=len(items), fresh=fresh,
                latest=max(map(published, items)), matched=matched, summaries=summaries,
                duplicates=duplicates, new=new)


def sample(rows, names, existing, fetch=download):
    blocked, last, failures = {}, {}, Counter()
    results = {}
    for feed in rows:
        host = urlsplit(feed["url"]).hostname
        if host in blocked:
            results[feed["id"]] = dict(status="Deferred", reason=blocked[host])
            continue
        time.sleep(max(0, last.get(host, 0) + 2 - time.monotonic()))
        start = time.monotonic()
        try:
            data = fetch(feed["url"])
            elapsed = round((time.monotonic() - start) * 1000)
            items = publisher_rows(data, feed["id"])
            result = evaluate(feed, items, int(time.time()), names, existing)
            failures[host] = 0
        except (ValueError, HTTPException, OSError, ET.ParseError, LookupError) as error:
            elapsed = round((time.monotonic() - start) * 1000)
            reason = "DNS failure" if isinstance(error, socket.gaierror) else str(error)[:100]
            result = dict(status="Failed", reason=reason or type(error).__name__)
            failures[host] += 1
            if isinstance(error, (Busy, socket.gaierror)) or failures[host] >= 2:
                blocked[host] = "Host paused after " + result["reason"]
        last[host] = time.monotonic()
        results[feed["id"]] = dict(result, ms=elapsed, checked=int(time.time()))
        print(feed["id"], result, flush=True)
    return results


def run(only=None):
    feeds = load_feeds()
    names = district_names(feeds)
    inventory = read_registry()
    disabled = {r["url"] for r in inventory if r["configured"] and not r["enabled"]}
    eligible = [r for r in inventory if r["language"] == "ta" and r["url"] not in disabled]
    results = {}
    if only:
        chosen = [r for r in eligible if r["id"] in only and r["kind"] in ("rss", "search")]
        missing = set(only) - {r["id"] for r in chosen}
        if missing or len(chosen) > 10:
            raise SystemExit("Select up to 10 enabled Tamil RSS or search IDs. Invalid IDs: " +
                             ", ".join(sorted(missing)))
        if REPORT.exists():
            saved = json.loads(REPORT.read_text())["results"]
            results = {r["id"]: saved[r["id"]] for r in eligible if r["id"] in saved
                       and saved[r["id"]]["status"] != "Disabled"}
    else:
        chosen = [r for r in eligible if r["kind"] == "rss"]
    results.update(sample(chosen, names, history(names)))
    for r in inventory:
        if r["url"] in disabled:
            results[r["id"]] = dict(status="Disabled")
    write_json(REPORT, dict(generated=int(time.time()), results=results))
    print(Counter(v["status"] for v in results.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", help="Retest up to 10 Tamil feed IDs")
    run(parser.parse_args().only)
