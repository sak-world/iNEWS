"""Independent district listings, collected before cross-feed deduplication."""
from difflib import SequenceMatcher
from html import unescape
import argparse
from pathlib import Path
import re
import json
import time
from urllib.parse import parse_qs, urlsplit

from http.client import HTTPException
from collect import Fetcher
from district_descriptions import BY_NAME, key_for
from district_queue import remember
from feeds import Busy, DISTRICTS, ROOT, download, load_feeds, published, write_json
from website_reader import Listing, clean


LISTINGS = {d["slug"]: d["listing"] for d in DISTRICTS.values()}


def publisher_descriptions(slug, *, report_busy=False):
    """One public listing request, only for exact matches from this publisher."""
    parser = Listing()
    try:
        parser.feed(download("https://www.dinamani.com" + LISTINGS[slug]).decode("utf-8"))
        parser.close()
    except Busy:
        if report_busy:
            raise
        return {}
    except (HTTPException, OSError, ValueError, AssertionError):
        return {}
    return index_descriptions(parser.rows)


def index_descriptions(rows):
    descriptions = {}
    for row in rows:
        title, body = clean(row.get("title")), clean(row.get("summary"))
        if title and body:
            descriptions.setdefault(title, set()).add(body)
    return {title: next(iter(values)) for title, values in descriptions.items() if len(values) == 1}



def normalize(text):
    return re.sub(r"[^\u0b80-\u0bff0-9]", "", text)


def usable_summary(title, text):
    return (20 <= len(normalize(text)) and len(text) <= 420 and text.endswith(".")
            and not text.endswith("...") and normalize(title) not in normalize(text))


def district_news(items, now, slug, places, enrich=None, previous=(), *, defer=False):
    saved = {key_for(r["title"], r["published"]): r["summary"] for r in previous if r.get("summary")}
    stories = []
    descriptions = None
    for item in sorted(items, key=published, reverse=True):
        stamp = published(item)
        if not 0 <= now - stamp < 86400:
            continue
        title = unescape(item["title"].rsplit(" - ", 1)[0]).strip()
        key = normalize(title)
        if len(re.findall(r"[\u0b80-\u0bff]", title)) < 12 or len(re.findall("[A-Za-z]", title)) > len(key):
            continue
        story = {"title": title, "published": stamp}
        # Google usually supplies a link to the same title followed by a credit.
        raw = re.sub(r"<(font|a|ol|script|style)\b[^>]*>.*?</\1>", " ", item.get("summary", ""), flags=re.I | re.S)
        text = " ".join(unescape(re.sub("<[^>]+>", " ", raw)).split())
        if not usable_summary(title, text):
            text = saved.get(key_for(title, stamp), "")
        if not defer and item["title"].casefold().endswith(" - dinamani") and not usable_summary(title, text):
            if descriptions is None:
                descriptions = publisher_descriptions(slug)
            text = descriptions.get(clean(title), "")
        if usable_summary(title, text):
            story["summary"] = text
        elif enrich is not None:
            source = BY_NAME.get(item["title"].rsplit(" - ", 1)[-1].strip().casefold())
            if source:
                enrich.lookup(source, story, slug)
        # Reject obvious cross-district search hits. Town-only headlines may
        # have no district name, so keep them unless a different place matches.
        body = title + " " + story.get("summary", "")
        if slug == "kanniyakumari":
            if not locally_relevant(story, slug):
                continue
        elif not any(term in body for term in places[slug]) and any(
                term in body for other in places if other != slug for term in places[other]):
            continue
        stories.append(story)
    return stories


def needs_summary(title):
    """Flag unanswered prompts and service announcements without usable details."""
    if re.search(r"[?？]|என்னென்ன|தெரியுமா|இதோ விவரம்|பட்டியல் உள்ளே", title):
        return True
    # A time alone doesn't identify the affected route. Also catch spoken
    # Tamil prompts that omit the actual advice and have no question mark.
    if re.search(r"(?:இந்த|இத்தனை)\s*(?:ரூட்|வழித்தட|சாலை|பாதை)|"
                 r"(?:இத(?:ை|ு|ைப்)?|கண்டிப்பா(?:க)?)\s*(?:தெரிஞ்|தெரிந்து|படிங்க|பாருங்க)|"
                 r"மக்களே\s*உஷார்[!…. ]+.{0,60}எச்சரிக்கை[!…. ]*$", title):
        return True
    if re.search(r"பெட்ரோல்|டீசல்|தங்க(?:ம்|த்|த்தின்)|சவரன்", title) and re.search(r"விலை|நிலவரம்|price|rate", title, re.I):
        return not re.search(r"(?:₹|ரூபாய்|ரூ\.?)\s*\d|\d\s*(?:ரூபாய்|காசு)", title)
    if re.search(r"மின்\s*(?:தடை|நிறுத்தம்|விநியோகம் நிறுத்தம்)", title):
        location = re.search(r"[\u0b80-\u0bff]{2,}(?:இல்|ில்|க்கு அருகே| பகுதியில்)(?:\s|$|[,.:])", title)
        timing = re.search(r"\d+\s*மணி|\d{1,2}[:.]\d{2}|காலை முதல்|மாலை வரை", title)
        return not (location and timing)
    if "கட்டுப்பாடு" in title and not re.search(r"தடை|அனுமதி|மட்டும்|வரை|மணி|வேக வரம்பு|கண்காணிப்பு|போலீசார் பாதுகாப்பு|பாதுகாப்பு பணியில்", title):
        return bool(re.search(r"கட்டுப்பாடு(?:கள்)?\s*(?:விதிப்பு|அறிவிப்பு|விவரம்|தீவிரம்|$)", title))
    return bool(re.search(r"வானிலை (?:நிலவரம்|அப்டேட்|முன்னறிவிப்பு)", title)
                and not re.search(r"மழை|வெயில்|பனி|புயல்|வெப்பம்|டிகிரி", title))


KUMARI_PLACES = (
    "கன்னியாகுமரி", "கன்னியகுமரி", "குமரி மாவட்ட", "குமரியில்", "குமரிக்கு",
    "நாகர்கோவி", "நாகர்கோயி", "மார்த்தாண்டம்", "மார்த்தாண்டத்த", "குழித்துறை",
    "தக்கலை", "குளச்சல்", "குளச்சல", "பத்மநாபபுர", "சுசீந்திர", "கொல்லங்கோடு",
    "திற்பரப்பு", "பேச்சிப்பாறை", "பெருஞ்சாணி", "முட்டம் கடற்கரை", "கோட்டாறு",
    "ஆரல்வாய்மொழி", "தோவாளை", "களியக்காவிளை", "திருவட்டார்", "தெங்கம்புதூர்",
    "kanniyakumari", "kanyakumari", "nagercoil",
)


def locally_relevant(row, slug):
    if slug != "kanniyakumari":
        # A newly supplied lead can identify a different venue for an old,
        # otherwise unlocated headline. Keep explicit multi-district stories.
        if slug and row.get("summary"):
            venue = row["summary"].split(" ", 1)[0]
            body = row["title"] + " " + row["summary"]
            if any(d["slug"] != slug and venue == d["name"] + "யில்" for d in DISTRICTS.values()):
                return any(d["slug"] == slug and d["name"] in body for d in DISTRICTS.values())
        return True
    # Some Tamil publishers encode the ர் in நாகர்கோவில் as ா்.
    text = (row["title"] + " " + row.get("summary", "")).replace("ா்", "ர்").casefold()
    return any(place in text for place in KUMARI_PLACES)


def incomplete_notice(row):
    title, text = row["title"], clean(row.get("summary"))
    if not text:
        return needs_summary(title)
    if re.search(r"இந்த\s*(?:ரூட்|வழித்தட|சாலை|பாதை)", title):
        return not re.search(r"வழியாக|மாற்றுப்பாதை|திருப்பி|அனுமதி இல்லை|மூடப்பட|செல்ல தடை", text)
    if "கட்டுப்பாடு" in title and needs_summary(title):
        return not re.search(r"தடை|அனுமதி|கூடாது|மட்டும்|\d+\s*மணி|வரை|கட்டுப்பாடு|வேண்டும்", text)
    return False


def mark_suppressed(rows, slug=None):
    # Recompute after merging so later descriptions can restore hidden stories.
    for row in rows:
        if not locally_relevant(row, slug) or incomplete_notice(row):
            row["suppressed"] = True
        else:
            row.pop("suppressed", None)
    return sum(bool(row.get("suppressed")) for row in rows)


DISPLAY_LIMIT = 50


def popup_rows(rows):
    eligible = (row for row in rows if not row.get("suppressed"))
    return sorted(eligible, key=lambda r: (not bool(clean(r.get("summary"))), -r["published"]))[:DISPLAY_LIMIT]


def coverage(rows, slug):
    hidden = mark_suppressed(rows, slug)
    visible = popup_rows(rows)
    return {"visibleCount": len(visible), "suppressed": hidden, "summaries": sum(bool(r.get("summary")) for r in rows),
            "visibleSummaries": sum(bool(clean(r.get("summary"))) for r in visible)}


def merge_history(previous, fresh, now, slug=None):
    """Prefer the newest occurrence and keep any useful summary for an exact repeat."""
    kept = []
    for story in sorted(previous + fresh, key=lambda x: x["published"], reverse=True):
        if not 0 <= now - story["published"] < 7 * 86400:
            continue
        key = normalize(story["title"])
        for old, row in kept:
            if key == old:
                if (story.get("summary") and not row.get("summary") and
                        key_for(story["title"], story["published"]) == key_for(row["title"], row["published"])):
                    row["summary"] = story["summary"]
                break
            if (re.findall(r"\d+", old) == re.findall(r"\d+", key)
                    and SequenceMatcher(None, old, key, autojunk=False).ratio() >= .78):
                break
        else:
            kept.append((key, dict(story)))
    rows = [row for _, row in kept]
    mark_suppressed(rows, slug)
    # Keep the newest candidates in the enrichment queue even when the
    # entire popup is filled by older summaries. Preserve chronological storage.
    selected = {id(row) for row in popup_rows(rows)}
    return [row for i, row in enumerate(rows) if i < DISPLAY_LIMIT or id(row) in selected]


DIRECTIONS = ("north", "south", "west", "east", "central")
RECENT_SECONDS = 300
OVERDUE_SECONDS = 15 * 60


def collect_districts(feeds, root=ROOT, *, target):
    if not isinstance(target, str) or target not in (*DIRECTIONS, "all", "overdue", "failed", *DISTRICTS):
        raise ValueError("Select a direction, district, failed feeds or all districts.")
    status_path = root / "admin/district-status.json"
    history = json.loads(status_path.read_text(encoding="utf-8")) if status_path.exists() else {}
    now = time.time()
    cutoff = now - OVERDUE_SECONDS
    paused_until = max((v.get("retry_until", 0) for v in history.values()), default=0)
    folder = root / "tn-ta/district"
    enabled = {f["id"]: f for f in feeds if f["id"] in DISTRICTS and f["enabled"]}
    places = {}
    for key, district in DISTRICTS.items():
        names = {district["name"]}
        if key in enabled:
            query = parse_qs(urlsplit(enabled[key]["url"]).query)["q"][0]
            names.update(query.removesuffix(" when:1d").split(" OR "))
        places[district["slug"]] = names
    fetcher = Fetcher()
    # Carry the per-host spacing across successive manual runs too.
    last = max((v.get("checked", 0) for v in history.values()), default=0)
    if last:
        fetcher.last["news.google.com"] = time.monotonic() - max(0, now - last)
    report = {}
    for key, feed in enabled.items():
        prior = history.get(key, {})
        if not (target in ("all", key, DISTRICTS[key]["direction"])
                or (target == "overdue" and (not prior.get("checked") or prior["checked"] <= cutoff))
                or (target == "failed" and prior.get("error"))):
            continue
        if paused_until > now:
            report[key] = {"skipped": "rate_limit", "retry_until": paused_until}
            continue
        if prior.get("checked") and not prior.get("error") and prior["checked"] > now - RECENT_SECONDS:
            report[key] = {"skipped": "recent"}
            continue
        slug = DISTRICTS[key]["slug"]
        path = folder / (slug + ".json")
        previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        try:
            items, _ = fetcher.fetch(feed)
            now = time.time()
            fresh = district_news(items, now, slug, places, previous=previous, defer=True)
            rows = merge_history(previous, fresh, now, slug)
            remember(root, slug, items, rows)
            metrics = coverage(rows, slug)
            if rows != previous or not path.exists():
                write_json(path, rows)
            report[key] = {"count": len(rows), "newest": rows[0]["published"] if rows else None,
                           **metrics}
        except ValueError as exc:
            report[key] = {"count": 0, "error": str(exc), "reused": len(previous)}
            if isinstance(exc, Busy):
                paused_until = int(time.time()) + max(exc.retry_after or 0, RECENT_SECONDS)
                report[key]["retry_until"] = paused_until
        report[key]["checked"] = int(time.time())
        history[key] = report[key]
        print(slug, report[key], flush=True)
    if any("skipped" not in row for row in report.values()):
        write_json(status_path, history)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True, choices=(*DIRECTIONS, "failed", "all", "overdue", *DISTRICTS))
    parser.add_argument("--selection", type=Path)
    args = parser.parse_args()
    results = collect_districts(load_feeds(), target=args.target)
    if args.selection:
        write_json(args.selection, [key for key, row in results.items() if "skipped" not in row])
    print("Selected", len(results), "skipped", sum("skipped" in r for r in results.values()))
