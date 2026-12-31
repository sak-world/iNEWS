"""Rotating newspaper discovery and an optional read-only comparison server."""
import argparse
from collections import Counter
from http.server import ThreadingHTTPServer
from pathlib import Path
import time

from district_descriptions import Descriptions
from district_news import coverage, merge_history, usable_summary
from district_places import district_names
from district_queue import STATE, read
from district_rss import discover
from feeds import DISTRICTS, ROOT, load_feeds, write_json
from regional import classify, compare, sample, selected_sources
from registry import read_registry


def evaluate(rows, samples, names, previous, now):
    groups, checks = classify(rows, samples, names, previous, now)
    changes, districts, publishers = compare(previous, groups, now)
    for row in rows:
        stats = publishers.setdefault(row["publisher"], dict(matched=0, unique=0, districts=0))
        check = checks[row["id"]]
        stats["pages"] = stats.get("pages", 0) + 1
        stats["read"] = stats.get("read", 0) + int(bool(check["items"]))
        for field in ("items", "fresh", "accepted"):
            stats[field] = stats.get(field, 0) + check[field]
    return changes, dict(generated=now, districts=districts, publishers=publishers, results=checks)


def collect(selection, *, preview=False, root=ROOT, sampler=sample):
    feeds = load_feeds()
    enabled = district_names(feeds)
    names = district_names(feeds, include_disabled=True)
    selected = {DISTRICTS[k]["slug"]: k for k in selection
                if k in DISTRICTS and DISTRICTS[k]["slug"] in enabled}
    if not selected:
        return {}, {}
    state = root / STATE / "jobs.json"
    jobs = read(state, {})
    pauses = jobs.setdefault("pauses", {})
    rows = selected_sources(read_registry(), selected, pauses, int(time.time()))
    if not rows:
        return {}, {}
    budget = 180 if len(selected) > 10 else 90
    samples = sampler(rows, seconds=360 if preview else budget)
    now = int(time.time())
    folder = root / "tn-ta/district"
    baseline = {slug: read(folder / (slug+".json"), []) for slug in selected}
    direct = {}
    if preview:
        # Mirror the preceding worker step without rewriting its files or queue.
        extra, direct = discover(Descriptions(feeds, usable_summary), feeds, selection, pauses, now)
        for slug, stories in extra.items():
            if stories:
                baseline[slug] = merge_history(baseline[slug], stories, now, slug)
    changes, report = evaluate(rows, samples, names, baseline, now)
    print("Regional listings", Counter(v["status"] for v in report["results"].values()), flush=True)
    print(report["publishers"], flush=True)
    if preview:
        report["direct"] = direct
        return {**baseline, **changes}, report
    for row in rows:
        retry = samples[row["id"]].get("retry")
        if retry:
            pauses[row["publisher"]] = retry
    if any("retry" in result for result in samples.values()):
        state.parent.mkdir(exist_ok=True, parents=True)
        write_json(state, jobs)
    status_path = root / "admin/district-status.json"
    status = read(status_path, {})
    for slug, stories in changes.items():
        entry = status.setdefault(selected[slug], {})
        entry.update(coverage(stories, slug), count=len(stories),
                     newest=stories[0]["published"] if stories else None)
        write_json(folder / (slug+".json"), stories)
    if changes:
        write_json(status_path, status)
    # Keep the last measurement per edition across direction rotations.
    path = root / "admin/regional-health.json"
    prior = read(path, {}).get("results", {})
    report["results"] = {**prior, **report["results"]}
    write_json(path, report)
    return changes, report


def serve(snapshots, report, port):
    from hybrid_preview import Preview
    with ThreadingHTTPServer(("127.0.0.1", port), Preview) as server:
        server.results = {"/tn-ta/district/"+slug+".json": rows for slug, rows in snapshots.items()}
        server.results["/admin/regional-health.json"] = report
        server.results["/report.json"] = report
        print(f"http://127.0.0.1:{port}/admin/#directory", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--selection", type=Path)
    mode.add_argument("--preview", action="store_true")
    parser.add_argument("--port", type=int, default=8009)
    args = parser.parse_args()
    if args.preview:
        serve(*collect(list(DISTRICTS), preview=True), args.port)
    else:
        collect(read(args.selection, []))
