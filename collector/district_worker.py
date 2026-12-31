"""Bounded district enrichment. Only the final merge locks local collection."""
import argparse
from pathlib import Path
from contextlib import nullcontext
from copy import deepcopy
from http.client import HTTPException
import time

from district_descriptions import BY_NAME, Descriptions
from district_news import coverage, merge_history, publisher_descriptions, usable_summary
from district_rss import discover
from district_publishers import listing_url
from district_queue import STATE, WEEK, identity, job_id, read
from feeds import Busy, DISTRICTS, ROOT, load_feeds, write_json
from website_reader import clean

DELAYS = (900, 3600, 14400, 43200)


def linked_rows(root, slug, rows, now):
    refs = read(root / STATE / (slug + ".json"), [])
    refs = {identity(ref): ref for ref in refs if 0 <= now - ref["published"] < WEEK}
    for row in rows:
        ref = refs.get(identity(row))
        if ref:
            yield job_id(ref), ref, row


def district_files(root, include=()):
    for key, district in DISTRICTS.items():
        slug = district["slug"]
        path = root / "tn-ta/district" / (slug + ".json")
        if path.exists() or slug in include:
            yield key, slug, path


def source_for(ref):
    name = ref["publisher"].casefold()
    return "Dinamani" if name == "dinamani" else BY_NAME.get(name)


def run(root=ROOT, *, lock=None, now=None, limit=80, seconds=60, selection=()):
    now = int(time.time()) if now is None else now
    folder = root / STATE
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "jobs.json"
    state = read(path, {})
    jobs = {k: v for k, v in state.get("jobs", {}).items() if 0 <= now-v["published"] < WEEK}
    pauses = {k: v for k, v in state.get("pauses", {}).items() if v > now}
    feeds = load_feeds()
    reader = Descriptions(feeds, usable_summary, limit=3)
    discovered, stats = discover(reader, feeds, selection, pauses, now)
    if stats:
        print("Direct district RSS", stats, flush=True)
    deadline = time.monotonic() + seconds
    pending = {}
    saved = {}
    stamps = {}
    for _, slug, file in district_files(root):
        for key, ref, row in linked_rows(root, slug, read(file, []), now):
            stamps[key] = ref["published"]
            if row.get("summary"):
                if usable_summary(row["title"], row["summary"]):
                    saved.setdefault(key, set()).add(row["summary"])
                continue
            source = source_for(ref)
            if source and (source == "Dinamani" or source in reader.feeds or listing_url(source, slug)):
                pending.setdefault(key, (ref, slug, source))
    for key, values in saved.items():
        if len(values) == 1:
            # A stored summary can be shared only with the same Google article.
            job = jobs.setdefault(key, {"published": stamps[key]})
            job["summary"] = next(iter(values))
            job.pop("next", None)
        else:
            jobs.pop(key, None)
            pending.pop(key, None)

    listings = {}
    attempts = 0
    last_listing = 0

    def priority(key):
        job = jobs.get(key, {})
        due = job.get("next", 0)
        return (0 if job.get("article") and due <= now else 1, due, -pending[key][0]["published"])

    for key in sorted(pending, key=priority):
        if attempts >= limit or time.monotonic() >= deadline:
            break
        ref, slug, source = pending[key]
        job = jobs.setdefault(key, {"published": ref["published"]})
        if job.get("summary") or job.get("next", 0) > now or source in pauses:
            continue
        if job.get("article") and reader.calls.get(source, 0) >= reader.limit:
            continue
        row = dict(ref)
        attempts += 1
        if source == "Dinamani":
            if slug not in listings:
                time.sleep(max(0, last_listing + 3 - time.monotonic()))
                try:
                    listings[slug] = publisher_descriptions(slug, report_busy=True)
                except Busy as exc:
                    listings[slug] = {}
                    pauses[source] = now + max(900, exc.retry_after or 0)
                last_listing = time.monotonic()
            text = listings[slug].get(clean(ref["title"]), "")
            if usable_summary(ref["title"], text):
                row["summary"] = text
        else:
            if job.get("article"):
                # Resolved URLs remain useful after a story leaves the listing.
                try:
                    row["summary"] = reader.extract(source, dict(title=ref["title"], link=job["article"]))
                except (ValueError, OSError, HTTPException, AssertionError, RecursionError):
                    pass
            else:
                reader.lookup(source, row, slug)
                link = reader.links.get((source, identity(ref)))
                if link:
                    job["article"] = link
            if source in reader.paused:
                pauses[source] = now + reader.retry_after[source]
        if row.get("summary"):
            job["summary"] = row["summary"]
            job.pop("next", None)
        else:
            count = job.get("attempts", 0)
            job.update(attempts=count+1, next=now+DELAYS[min(count, len(DELAYS)-1)])
    write_json(path, dict(jobs=jobs, pauses=pauses))
    added = 0
    with lock if lock is not None else nullcontext():
        status_path = root / "admin/district-status.json"
        status = read(status_path, {})
        original = deepcopy(status)
        for district, slug, file in district_files(root, {s for s, rows in discovered.items() if rows}):
            rows = read(file, [])
            changed = False
            if discovered.get(slug):
                merged = merge_history(rows, discovered[slug], now, slug)
                changed = merged != rows
                rows = merged
            waiting = 0
            for key, ref, row in linked_rows(root, slug, rows, now):
                text = jobs.get(key, {}).get("summary")
                if not row.get("summary") and text and usable_summary(row["title"], text):
                    row["summary"] = text
                    added += 1
                    changed = True
                if not row.get("summary") and key in pending:
                    waiting += 1
            if district in status and "error" not in status[district]:
                status[district]["queued"] = waiting
            if changed:
                metrics = coverage(rows, slug)
                metrics.update(count=len(rows), newest=rows[0]["published"] if rows else None)
                write_json(file, rows)
                if district in status:
                    status[district].update(metrics)
        if original != status:
            write_json(status_path, status)
    return dict(attempted=attempts, added=added, pending=sum(
        not jobs.get(k, {}).get("summary") for k in pending))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--selection", type=Path, help="District IDs selected for direct publisher discovery")
    args = parser.parse_args()
    print(run(selection=read(args.selection, []) if args.selection else ()))
