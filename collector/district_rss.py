"""Supplement district snapshots with recent, locally matched Tamil publisher leads."""
import argparse
from collections import Counter
from pathlib import Path
from http.client import HTTPException
import json
import time
from xml.etree import ElementTree as ET

from district_descriptions import publisher_rows
from district_news import coverage, merge_history, popup_rows
from district_places import district_names, locality
from feeds import Busy, DISTRICTS, ROOT, download, load_feeds, published, write_json
from summary_quality import candidates

from registry import read_registry, samayam_urls

FAILURES = (ValueError, HTTPException, OSError, ET.ParseError, LookupError)


def match(items, names, now, scoped):
    rows = [dict(item, stamp=published(item)) for item in items]
    counts = Counter(items=len(rows), fresh=sum(0 <= now-r["stamp"] < 86400 for r in rows),
                     accepted=0, matched=0)
    found = {slug: [] for slug in names}
    for story in candidates(rows, now):
        if not story:
            continue
        counts["accepted"] += 1
        for slug, aliases in names.items():
            if any(locality(story[field], slug, aliases, scoped) for field in ("title", "summary")):
                found[slug].append(story)
                counts["matched"] += 1
    return found, counts


def samayam(slugs, names, fetch=download):
    urls = samayam_urls(read_registry())
    deadline = time.monotonic() + 180
    last = 0
    failures = 0
    for slug in slugs:
        if slug not in urls or slug not in names:
            continue
        if time.monotonic() >= deadline:
            print("Samayam time budget reached")
            break
        time.sleep(max(0, last + 3 - time.monotonic()))
        try:
            items = publisher_rows(fetch(urls[slug]), "Samayam")
            found, metrics = match(items, {slug: names[slug]}, time.time(), True)
        except FAILURES as exc:
            print("Samayam", slug, str(exc)[:90], flush=True)
            failures += 1
            if isinstance(exc, Busy) or failures >= 2:
                break
        else:
            failures = 0
            print("Samayam", slug, dict(metrics), flush=True)
            yield slug, found[slug]
        last = time.monotonic()


def supplement(selection, feeds, root=ROOT, *, dry_run=False):
    names = district_names(feeds)
    selected = {DISTRICTS[key]["slug"]: key for key in selection if key in DISTRICTS}
    status_path = root / "admin/district-status.json"
    status = json.loads(status_path.read_text())
    total = changed = 0
    for slug, stories in samayam(selected, names):
        total += 1
        if not stories:
            continue
        path = root / "tn-ta/district" / (slug + ".json")
        before = json.loads(path.read_text()) if path.exists() else []
        after = merge_history(before, stories, time.time(), slug)
        if before == after:
            continue
        changed += sum(row not in before for row in popup_rows(after))
        if not dry_run:
            entry = status.setdefault(selected[slug], {})
            entry.update(coverage(after, slug), count=len(after), newest=after[0]["published"])
            write_json(path, after)
            write_json(status_path, status)
    print("Publisher RSS:", total, "feeds read,", changed, "changed visible rows")
    return total, changed


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--selection", type=Path, help="District IDs attempted by the Google collector")
    args = parser.parse_args()
    selection = json.loads(args.selection.read_text()) if args.selection else list(DISTRICTS)
    supplement(selection, load_feeds(), dry_run=args.selection is None)
