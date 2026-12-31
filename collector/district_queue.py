"""Private local article references, separate from the public district files."""
from hashlib import sha256
from html import unescape
import json

from district_descriptions import key_for
from feeds import published, write_json

STATE = 'collector/.district-state'
WEEK = 7 * 86400


def read(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def identity(row):
    return key_for(row["title"], row["published"])


def job_id(ref):
    fields = (*identity(ref), ref["publisher"].casefold(), ref["link"])
    return sha256(json.dumps(fields).encode()).hexdigest()


def remember(root, slug, items, rows):
    folder = root / STATE
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (slug + ".json")
    existing = {identity(r): r for r in read(path, [])}
    candidates = {}
    for item in items:
        title, sep, publisher = item["title"].rpartition(" - ")
        link = item.get("link", "")
        if not sep or not link.startswith("https://news.google.com/") or len(link) > 4096:
            continue
        ref = dict(title=unescape(title).strip(), published=published(item),
                   publisher=publisher.strip(), link=link)
        candidates.setdefault(identity(ref), {})[job_id(ref)] = ref
    saved = []
    for row in rows:
        key = identity(row)
        matches = candidates.get(key, {})
        if len(matches) == 1:
            saved.append(next(iter(matches.values())))
        elif not matches and key in existing:
            saved.append(existing[key])
    if saved or path.exists():
        write_json(path, saved)
