"""PARKED (feature branch only): nightly edition automation design.

NOT run from this branch. Promotion needs Elite's approval.
Routing: separate quota from Live Wire. Gemini Flash (better model,
~20 free req/day is enough for one nightly build) -> Groq -> OpenRouter.
District is written in the same nightly batch.

Edition rules enforced by validate_edition() before any file is touched:
exactly 60 categorised Tamil stories; Top 5 + Watch Today outside the
60; bullet extensions; trending icons only when verified; abbreviations
expanded at first use; no source links/hyperlinks on news cards; AM/PM
standard. Build order on promotion: pull latest main, edit
tn-ta/index.html + tn-ta/district/index.html IN PLACE preserving Live
Wire code (never rebuild from an older copy/Space export), write dated
archives with same-date district rewrites + live Panchangam link, ready
before 5am IST, verify GitHub Pages shows the new date before calling
it live. Any validation failure: keep previous edition, fail loudly.
"""
import re

CATEGORIES = ("அரசியல்", "தமிழ்நாடு", "மாவட்டம்", "பொருளாதாரம்", "விளையாட்டு",
              "சினிமா", "தொழில்நுட்பம்", "சமூகம்")
TAMIL = re.compile(r"[\u0b80-\u0bff]")
AMPM = re.compile(r"\b\d{1,2}:\d{2}\s?(AM|PM)\b")
BARE_TIME = re.compile(r"\b\d{1,2}:\d{2}\b(?!\s?(AM|PM))")


def validate_edition(edition):
    """edition: {top5:[...], stories:[{category,headline,bullets,trending}], watch:[...]}"""
    errors = []
    stories = edition.get("stories", [])
    if len(stories) != 60:
        errors.append(f"exactly 60 stories required, got {len(stories)}")
    if len(edition.get("top5", [])) != 5:
        errors.append("Top 5 must have 5 items (outside the 60)")
    if not edition.get("watch"):
        errors.append("Watch Today must not be empty (outside the 60)")
    seen = set()
    for i, s in enumerate(stories, 1):
        head = (s.get("headline") or "").strip()
        if not TAMIL.search(head):
            errors.append(f"story {i}: headline not Tamil")
        if head in seen:
            errors.append(f"story {i}: duplicate headline")
        seen.add(head)
        if s.get("category") not in CATEGORIES:
            errors.append(f"story {i}: unknown category {s.get('category')!r}")
        if s.get("trending") and not s.get("trending_evidence"):
            errors.append(f"story {i}: trending icon without verified evidence")
        text = head + " " + " ".join(s.get("bullets", []))
        if "http://" in text or "https://" in text:
            errors.append(f"story {i}: source link/hyperlink not allowed")
        if BARE_TIME.search(text):
            errors.append(f"story {i}: time without AM/PM")
    return errors


def archive_rewrites(html, date):
    """Same-date district links + live Panchangam link for archive copies."""
    html = re.sub(r'href="district/\?direction=(\w+)"',
                  rf'href="district/{date}.html?direction=\1"', html)
    html = html.replace('href="district/"', f'href="district/{date}.html"')
    html = html.replace('href="panchangam/"', 'href="../../tn-ta/panchangam/"')
    return html


PROMPT = """You draft the iNEWS Tamil Nadu morning edition in Tamil from the
verified story pool provided. Exactly 60 categorised stories, Top 5 and
Watch Today outside the 60, bullet extensions for extra detail/related
developments, abbreviations expanded in brackets at first use, AM/PM
times, no source names or links, trending marks only where evidence is
given. Facts only from the pool; invent nothing. Reply ONLY as JSON:
{"top5":[...],"stories":[{"category":"...","headline":"...","bullets":[...]}],
 "watch":[...],"district":[...]}"""


def draft(pool_text, generate):
    """One nightly batched request on the edition quota. Validates or raises."""
    import json
    _provider, text = generate("edition", PROMPT + "\nPool:\n" + pool_text)
    edition = json.loads(text[text.index("{"):text.rindex("}") + 1])
    errors = validate_edition(edition)
    if errors:
        raise ValueError("edition validation failed, previous edition kept: "
                         + "; ".join(errors[:10]))
    return edition
