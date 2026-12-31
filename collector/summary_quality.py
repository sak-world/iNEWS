"""Extractive checks for the local Tamil feed audit and hybrid preview."""
from collections import defaultdict
from html import unescape
import re

from district_news import clean, normalize, usable_summary

# A period after a title, initial, date abbreviation or acronym isn't a boundary.
SHORT = re.compile(r"(?:^|\s)(?:(?:[஀-௿A-Za-z]{1,3}\.){2,}|[அ-ஹA-Z][ா-்]?\.|"
                   r"(?:எஸ்|எம்|என்|ஆர்|ஜே|கே|ரூ|திரு|திருமதி|டாக்டர்|பேரா|செல்வி|ஜன|பிப்|ஏப்|ஆக|செப்|அக்|நவ|டிச)\.)$")
GENERIC = {"புதிய", "இன்று", "நேற்று", "நாளை", "மக்கள்", "குறித்து", "மற்றும்", "மூலம்",
           "என்று", "எனவும்", "இருந்து", "புத்தாண்டு", "முதல்", "தெரிவித்துள்ளார்", "அறிவித்துள்ளது", "உள்ளது", "வருகிறது"}


def sentences(value):
    value = re.sub(r"<(script|style|figure|aside)\b[^>]*>.*?</\1>", "", value, flags=re.S | re.I)
    for block in re.split(r"</p\s*>", value, flags=re.I, maxsplit=3)[:3]:
        text = clean(unescape(re.sub(r"<[^>]*>", " ", block))).split("|", 1)[0]
        text = text.replace("\u200b", "").replace("ா்", "ர்").strip()
        start = 0
        for end in re.finditer(r"\.(?=\s|$)", text):
            line = text[start:end.end()].strip()
            if SHORT.search(line):
                continue
            start = end.end()
            if line.endswith(("..", "பின்வருமாறு.")) or "…" in line:
                continue
            if 30 <= len(line) <= 320:
                yield line


def terms(text):
    # Short prefixes allow inflection (பேருந்து / பேருந்துகள்). Keep numbers whole.
    return {w if w.isdigit() else w[:4] for w in re.findall(r"[஀-௿]{4,}|[0-9]+", text)
            if w not in GENERIC}


def informative(title, body):
    if not usable_summary(title, body) or len(re.findall("[஀-௿]", body)) < 20:
        return False
    headline, detail = terms(title), terms(body)
    overlap = headline & detail
    # Require the outcome when the headline announces a change to an earlier plan.
    for cue in ("ஒத்திவை", "ரத்து", "நீக்க", "முடிவ", "கண்காணி", "துப்பாக்கி"):
        if cue in title and cue not in body:
            return False
    if "காயம்" in title and "காய" not in body:
        return False
    if re.search(r"மேற்கண்ட|அவரது|அவர்களின்|இச்சம்பவம்", body):
        return False
    related = any(not term.isdigit() for term in overlap)
    if "பேருந்த" in title and "வழித்தட" in body:
        related = True
    return (related
            and len(detail - headline) >= 2
            and len(overlap) < 0.85 * len(detail))


def candidates(rows, now):
    """Align one result per input. Exclude shared sentences across distinct stories."""
    options, owners = [], defaultdict(set)
    for row in rows:
        title = clean(row.get("title")).replace("ா்", "ர்")
        bodies = []
        if 0 <= now - row["stamp"] < 86400 and len(re.findall("[஀-௿]", title)) >= 8:
            for field in ("summary", "lead"):
                for body in sentences(row.get(field) or ""):
                    owners[normalize(body)].add(normalize(title))
                    bodies.append(body)
        options.append((title, row["stamp"], bodies))
    for title, stamp, bodies in options:
        for body in bodies:
            if len(owners[normalize(body)]) == 1 and informative(title, body):
                yield dict(title=title, published=stamp, summary=body)
                break
        else:
            yield None


def candidate(row, now):
    return next(candidates([row], now))
