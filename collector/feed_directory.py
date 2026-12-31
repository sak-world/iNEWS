"""Compare the original Markdown against the registry. Never overwrite Admin edits."""
from collections import Counter
import re
from urllib.parse import parse_qsl, urlsplit

from feeds import DISTRICTS, ROOT, load_feeds
from registry import DIRECTORY, canonical, read_registry

MASTER = ROOT / "tamil-nadu-master-rss-feeds.md"
GROUPS = {
    3: ("Samayam", 32), 4: ("District search", 76), 5: ("State search", 5),
    6: ("Tamil press", 12), 7: ("Regional", 8), 8: ("Hyperlocal", 2),
    9: ("English press", 9), 10: ("Video", 1), 11: ("Publisher search", 22),
    12: ("Topic search", 24), 13: ("Power references", 7), 14: ("District power", 38),
    15: ("State power", 12), 16: ("Publisher power", 14), 17: ("Emergency", 2),
    18: ("Administration", 38),
}
ALIASES = {"the nilgiris": "nilgiris", "kanyakumari": "kanniyakumari", "pudukottai": "pudukkottai",
           "hosur": "krishnagiri", "trichy": "tiruchirappalli", "nellai": "tirunelveli"}
SLUGS = {d["slug"] for d in DISTRICTS.values()}


def entry(section, line, number):
    prefix, raw = re.match(r"^(.*?)<(https?://[^>]+)>", line).groups()
    if prefix.startswith("|"):
        key, label = [v.strip() for v in prefix.split("|")[1:3]]
    else:
        key, label = prefix[2:].split("**", 1)
        key = key.split()[0]
        if section == 7:
            key, label = key[:-1], key[-1] + label
        label = label.strip().split("Tamil:")[0].strip()
    key = re.sub(r"^(TA-|GN-TA-)", "GN-TA-", key)
    for bad, good in (("EWS-", "NEWS-"), ("OCAL-", "LOCAL-"), ("P2HINDU-", "HINDU-"),
                      ("IDEO-", "VIDEO-"), ("OV-", "GOV-"), ("WR-", "PWR-"), ("DMA-", "NDMA-")):
        if key.startswith(bad):
            key = good + key[len(bad):]
    repaired = raw
    if section == 7:
        repaired = re.sub(r"[A-Z][a-z]+$", "", raw)
    if section == 8:
        repaired = raw.removesuffix("RSS")
    if section == 17:
        repaired = raw.removesuffix("Organisation:")
    url = canonical(repaired)
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    kind = ("reference" if section in (13, 17, 18) else "search" if parts.hostname == "news.google.com"
            else "atom" if section == 10 else "rss")
    language = "und" if kind == "reference" else query.get("hl", "en" if section == 9 else "ta")[:2]
    place = label.split(": ")[-1].lower()
    slug = ALIASES.get(place, place)
    if section == 4:
        slug = DISTRICTS["GN-TA-" + key[-2:]]["slug"]
        label = slug.title()
    if section not in (3, 4, 7, 8, 9, 14, 18) or slug not in SLUGS:
        slug = None
    publisher = parts.hostname.removeprefix("www.")
    if section in (11, 16):
        publisher = label
    return dict(id=key, name=label, url=url, publisher=publisher, district=slug,
                category=GROUPS[section][0], language=language, kind=kind, line=number,
                repaired=raw != repaired)


def build(text, feeds):
    configured = {canonical(f["url"]): f["id"] for f in feeds}
    rows, counts, ids = {}, Counter(), set()
    section = 0
    for number, line in enumerate(text.splitlines(), 1):
        heading = re.match(r"^## (\d+)\.", line)
        if heading:
            section = int(heading[1])
        if section not in GROUPS or not line.startswith(("**", "|")) or "<http" not in line:
            continue
        if section == 17 and "DIR-" in line:
            continue
        row = entry(section, line, number)
        if row["id"] in ids:
            raise ValueError(f"Duplicate ID at line {number}")
        ids.add(row["id"])
        counts[section] += 1
        url = row["url"]
        if url in rows:
            rows[url].setdefault("aliases", []).append(row["id"])
        else:
            rows[url] = dict(row, configured=configured.get(url))
    for section, (_, expected) in GROUPS.items():
        if counts[section] != expected:
            raise ValueError(f"Section {section} expected {expected}, found {counts[section]}")
    return list(rows.values())


if __name__ == "__main__":
    rows = build(MASTER.read_text(encoding="utf-8"), load_feeds())
    known = {canonical(r["url"]) for r in read_registry()}
    missing = [r["id"] for r in rows if r["url"] not in known]
    print(len(rows), Counter(r["kind"] for r in rows), "missing from registry", missing)
