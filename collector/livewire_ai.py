"""PARKED (feature branch only): approval-free Live Wire builder.

Rules (Elite, 2026-12-31 / 2027-01-01) enforced here, in code:
- Read Admin snapshot first; if `collected` >30 min old, also use own
  feeds / RSS pool (collector/pool.json) for fresher candidates.
- Tamil Nadu stories only, Tamil only. Skip astrology, cinema,
  duplicates, English duplicates, trivia/evergreen, no-TN-signal, and
  petrol/diesel/gold/silver price stories.
- Prefer under 3h; 3-6h only to fill 10; never over 6h (publish fewer).
- Original published times preserved, newest first, never faked newer.
- Short Tamil title + crisp 3-5 line Tamil summary, no source shown,
  summary must not repeat the title, facts only from the source.
- District feed independent of direction selector, district-specific,
  deduplicated against main (zero overlap), district field preserved.
- One batched AI request per run (Gemini Flash-Lite -> Groq ->
  OpenRouter). No key / all providers fail => keep previous feeds
  untouched and exit non-zero loudly. Never headline-repeat summaries.
Output format is the current livewire.json / district-livewire.json
format: [{source,title,link,published,summary,id[,district]}].
"""
import hashlib
import json
import re
import sys
import time
import urllib.request
from email.utils import format_datetime
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_URL = "https://sak-world.github.io/iNEWS/admin/snapshot.json"
MAIN_OUT = ROOT / "tn-ta/livewire.json"
DISTRICT_OUT = ROOT / "tn-ta/district-livewire.json"
POOL = ROOT / "collector/pool.json"

try:  # reuse the live filter's place list when running in the repo
    from livewire import PLACES, TN_ONLY, place_pattern
except Exception:  # offline / standalone fallback (subset)
    PLACES = "சென்னை மதுரை கோயம்புத்தூர் திருச்சி சேலம் ஈரோடு தஞ்சாவூர் நெல்லை".split()
    TN_ONLY = {"DailyThanthiTN", "HinduTamilTN"}
    def place_pattern(name):
        return name.removesuffix("்")

BLOCKED = re.compile(
    r"வாஸ்து|ஜோதிட|ராசி\s*பலன்|horoscope|astrology"          # astrology
    r"|trailer|box office|வசூல்|திரைப்பட|cinema|movie|படத்தில்"  # cinema
    r"|பெட்ரோல்|டீசல்|petrol|diesel|தங்கம்.*விலை|வெள்ளி.*விலை|gold price|silver price"  # prices
    r"|recipe|சமையல்|சிபில்|CIBIL|history|வரலாறு(?! காணாத)", re.I)  # trivia/evergreen
TN = re.compile(
    r"தமிழ்|தமிழக|Tamil|Chennai|Madurai|விஜய்|ஸ்டாலின்|உதயநிதி|TVK|DMK|AIADMK"
    r"|மாவட்ட|district|அரசு|நீதிமன்றம்|சட்டப்பேரவை|திமுக|அதிமுக|தவெக|டிஎன்பிஎஸ்சி"
    r"|(?<![\u0b80-\u0bff])(?:" + "|".join(map(place_pattern, PLACES)) + ")", re.I)
TAMIL = re.compile(r"[\u0b80-\u0bff]")
DISTRICT_OF = {p: p for p in PLACES}


def headline(title, link):
    if link.startswith("https://news.google.com/"):
        return title.rsplit(" - ", 1)[0]
    return title


def relevant(title, source=None):
    return bool(TAMIL.search(title) and not BLOCKED.search(title)
                and (source in TN_ONLY or TN.search(title)))


def _key(title):
    return re.sub(r"\W", "", title.casefold())


def dedupe(items):
    seen, out = set(), []
    for it in items:  # newest-first input: first copy wins
        k = _key(it["title"])
        if k not in seen:
            seen.add(k)
            out.append(it)
    return out


def select(candidates, now, limit=10, exclude_keys=frozenset()):
    """Freshness contract: <3h preferred, 3-6h fill only, >6h never."""
    fresh, fill = [], []
    for it in sorted(candidates, key=lambda x: x["published_ts"], reverse=True):
        age_h = (now - it["published_ts"]) / 3600
        if age_h < 0 or age_h > 6 or _key(it["title"]) in exclude_keys:
            continue
        (fresh if age_h < 3 else fill).append(it)
    picked = dedupe(fresh)[:limit]
    if len(picked) < limit:  # older band only fills empty places
        picked += [x for x in dedupe(fill)
                   if _key(x["title"]) not in {_key(p["title"]) for p in picked}][:limit - len(picked)]
    return sorted(picked, key=lambda x: x["published_ts"], reverse=True)


def district_of(title):
    for place in PLACES:
        if re.search(place_pattern(place), title):
            return DISTRICT_OF[place]
    return None


def candidates_from_snapshot(snapshot):
    wire = set(snapshot.get("wire", []))
    rows = snapshot.get("rows", [])
    # wire candidates first (newest first), then all rows as backfill pool
    ordered = [rows[i] for i in sorted(wire) if i < len(rows)] + \
              [r for i, r in enumerate(rows) if i not in wire]
    out = []
    for source, ts, title, link in ordered:
        t = headline(title, link)
        if relevant(t, source):
            out.append({"source": source, "title": t, "link": link,
                        "published_ts": int(ts)})
    return out


def candidates_from_pool(pool):
    from email.utils import parsedate_to_datetime
    out = []
    for it in pool.get("items", []):
        t = headline(it["title"], it["link"])
        if relevant(t, it.get("source")):
            ts = int(parsedate_to_datetime(it["published"]).timestamp())
            out.append({"source": it["source"], "title": t,
                        "link": it["link"], "published_ts": ts})
    return out


def load_candidates(now, snapshot=None, pool=None, fetch=urllib.request.urlopen):
    if snapshot is None:
        with fetch(SNAPSHOT_URL, timeout=30) as resp:
            snapshot = json.loads(resp.read().decode("utf-8"))
    cands = candidates_from_snapshot(snapshot)
    age_min = (now - snapshot.get("collected", 0)) / 60
    if age_min > 30:  # Elite's rule: also search own feeds / RSS pool
        print(f"snapshot {age_min:.0f} min old (>30): also using RSS pool")
        if pool is None and POOL.exists():
            pool = json.loads(POOL.read_text(encoding="utf-8"))
        if pool:
            cands = dedupe(sorted(cands + candidates_from_pool(pool),
                                  key=lambda x: x["published_ts"], reverse=True))
    return cands


PROMPT = """You write iNEWS Live Wire bubbles in Tamil.
For EACH numbered story return a short Tamil title and a crisp 3-5 line
Tamil summary. Rules: facts ONLY from the given headline; invent nothing;
summary must NOT repeat the title; no source name; no English.
Reply ONLY as JSON: {{"items":[{{"n":1,"title":"...","summary":"..."}}]}}
Stories:
{stories}"""


def summarise(items, generate):
    """One batched AI request for main+district. Validates every bubble."""
    stories = "\n".join(f"{i+1}. {x['title']}" for i, x in enumerate(items))
    _provider, text = generate("livewire", PROMPT.format(stories=stories))
    data = json.loads(text[text.index("{"):text.rindex("}") + 1])
    by_n = {int(d["n"]): d for d in data["items"]}
    out = []
    for i, it in enumerate(items):
        d = by_n.get(i + 1)
        if not d:
            raise ValueError(f"AI omitted story {i+1}; keeping previous feed")
        title, summary = d["title"].strip(), d["summary"].strip()
        if not TAMIL.search(title) or not TAMIL.search(summary):
            raise ValueError("non-Tamil AI output; keeping previous feed")
        if _key(summary) == _key(title) or summary.startswith(title):
            raise ValueError("summary repeats title; keeping previous feed")
        if BLOCKED.search(title):
            raise ValueError("blocked topic in AI title; keeping previous feed")
        out.append({**it, "title": title, "summary": summary})
    return out


def to_feed(items, district=False):
    feed = []
    for it in items:
        row = {"source": it["source"], "title": it["title"]}
        if district:
            row["district"] = it.get("district") or district_of(it["title"]) or ""
        row.update({
            "link": it["link"],
            # original published time, preserved exactly
            "published": format_datetime(
                datetime.fromtimestamp(it["published_ts"], timezone.utc), usegmt=True),
            "summary": it["summary"],
            "id": hashlib.md5(it["title"].lower().encode()).hexdigest(),
        })
        feed.append(row)
    return feed


def build(now=None, snapshot=None, pool=None, generate=None):
    now = now or time.time()
    cands = load_candidates(now, snapshot=snapshot, pool=pool)
    main = select(cands, now)
    main_keys = {_key(x["title"]) for x in main}
    district_pool = [x for x in cands if district_of(x["title"])]
    district = select(district_pool, now, exclude_keys=main_keys)
    for x in district:
        x["district"] = district_of(x["title"])
    if generate is None:
        from ai_providers import generate as generate  # noqa: F811
    done = summarise(main + district, generate)  # raises => keep previous
    return to_feed(done[:len(main)]), to_feed(done[len(main):], district=True)


def main():
    try:
        main_feed, district_feed = build()
    except Exception as exc:
        print(f"LIVEWIRE NOT UPDATED, previous feed kept: {exc}", file=sys.stderr)
        return 1
    MAIN_OUT.write_text(json.dumps(main_feed, ensure_ascii=False, indent=1) + "\n",
                        encoding="utf-8")
    DISTRICT_OUT.write_text(json.dumps(district_feed, ensure_ascii=False, indent=1) + "\n",
                            encoding="utf-8")
    print(f"livewire: {len(main_feed)} main + {len(district_feed)} district")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
