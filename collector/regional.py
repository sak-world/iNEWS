"""Read publisher editions separately from the main news and Muse inputs."""
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from http.client import HTTPException
import time
from urllib.parse import urlsplit

from district_publishers import cards, dinamani, dinamalar_cards, district_cards, page_data
from feeds import Busy, download

HOSTS = {"Dinamani": "www.dinamani.com", "Dinamalar": "www.dinamalar.com",
         "Dinakaran": "www.dinakaran.com", "MaalaiMalar": "www.maalaimalar.com",
         "MaalaiMurasu": "www.malaimurasu.com"}


def parse(row, data):
    html = data.decode("utf-8")
    publisher = row["publisher"]
    if publisher == "Dinamani":
        items = dinamani(html, urlsplit(row["url"]).path)
    elif publisher == "Dinamalar":
        items = dinamalar_cards(html)
    elif publisher == "Dinakaran":
        items = district_cards(html)
    else:
        items = cards(page_data(html, "static-page"))
    # Navigation can repeat the same stories. Keep only the publisher's links.
    unique = {}
    for item in items:
        link = item["link"]
        if urlsplit(link).hostname == HOSTS[publisher]:
            unique.setdefault(link, item)
    return list(unique.values())


def fetch_group(rows, deadline, fetch=download):
    results = {}
    last = 0
    failures = 0
    paused = False
    for row in rows:
        key = row["id"]
        if paused or time.monotonic() >= deadline:
            results[key] = {"status": "Deferred"}
            continue
        time.sleep(max(0, last + 3 - time.monotonic()))
        start = time.monotonic()
        try:
            data, final = fetch(row["url"], with_url=True)
            if final.rstrip("/") != row["url"].rstrip("/"):
                raise ValueError("Unexpected redirect")
            items = parse(row, data)
            results[key] = {"status": "Parsed" if items else "Empty", "stories": items}
            failures = 0
        except (OSError, ValueError, HTTPException, TypeError, KeyError, AttributeError, RecursionError) as exc:
            results[key] = {"status": "Failed", "reason": str(exc)[:100]}
            failures += 1
            paused = isinstance(exc, Busy) or failures >= 2
            if isinstance(exc, Busy):
                results[key]["retry"] = int(time.time()) + max(900, exc.retry_after or 0)
        last = time.monotonic()
        results[key].update(ms=round(1000 * (last - start)), checked=int(time.time()))
    return results


def sample(rows, seconds=100):
    groups = defaultdict(list)
    for row in rows:
        groups[row["publisher"]].append(row)
    results = {}
    deadline = time.monotonic() + seconds
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = [pool.submit(fetch_group, group, deadline) for group in groups.values()]
        for job in jobs:
            results.update(job.result())
    return results


def selected_sources(rows, selected, pauses, now):
    if not selected:
        return []
    return [r for r in rows if r["route"] == "regional" and r["enabled"]
            and (not r["district"] or r["district"] in selected)
            and pauses.get(r["publisher"], 0) <= now]


def classify(rows, samples, names, selected, now):
    """Require local evidence even on district pages with mixed navigation cards."""
    from district_rss import locations
    from district_places import locality
    from summary_quality import candidates

    groups = defaultdict(lambda: defaultdict(list))
    checks = {}
    for row in rows:
        key, publisher, scope = row["id"], row["publisher"], row["district"]
        raw = samples[key]
        items = raw.get("stories", [])
        check = checks[key] = {k: v for k, v in raw.items() if k != "stories"}
        fresh = sum(0 <= now - item["stamp"] < 86400 for item in items)
        check.update(items=len(items), fresh=fresh, accepted=0, matched=0)
        if items:
            check["status"] = "Fresh" if fresh else "Stale"
            check["latest"] = max(item["stamp"] for item in items)
        for story in candidates(items, now):
            if not story:
                continue
            check["accepted"] += 1
            hits = locations(story, names)
            # Only a dedicated district page can corroborate an ambiguous town.
            dedicated = scope and (publisher != "Dinamani" or urlsplit(row["url"]).path.count("/") >= 3)
            if not hits and dedicated and locality(story["title"], scope, names[scope], True):
                hits = {scope}
            for slug in hits.intersection(selected):
                if scope and scope != slug:
                    continue
                groups[slug][publisher].append(story)
                check["matched"] += 1
    return groups, checks


def compare(previous, groups, now):
    """Re-run the popup merge omitting one publisher at a time to isolate its effect."""
    from district_news import merge_history, popup_rows, normalize

    def popup(rows):
        return popup_rows([r for r in rows if 0 <= now - r["published"] < 7 * 86400])

    def visible(rows):
        return {normalize(r["title"]) for r in popup(rows) if r.get("summary")}

    changes, districts = {}, {}
    publishers = defaultdict(lambda: dict(matched=0, unique=0, districts=0))
    for slug, before in previous.items():
        sources = groups.get(slug, {})

        def merge(exclude=None):
            stories = [story for source, items in sources.items() if source != exclude for story in items]
            return merge_history(before, stories, now, slug) if stories else before

        after = merge()
        old, new = visible(before), visible(after)
        districts[slug] = dict(before=len(old), after=len(new), visible=len(popup(after)),
                               beforeVisible=len(popup(before)), added=len(new - old), replaced=len(old - new))
        if after != before:
            changes[slug] = after
        for source, stories in sources.items():
            unique = (new - old) - visible(merge(source))
            metrics = publishers[source]
            metrics["matched"] += len(stories)
            metrics["unique"] += len(unique)
            metrics["districts"] += bool(unique)
    return changes, districts, dict(publishers)
