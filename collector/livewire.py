from datetime import datetime
import json
import re

from feeds import POOL, ROOT, published, write_json


BLOCKED = re.compile(r'வாஸ்து|பல்லி|ஜோதிட|ராசி பலன்|horoscope|astrology|trailer|box office|வசூல்|WTC|final|ஃபைனல்|sport|cricket|படத்தில்|cinema|movie|டயர்|tyre|சிற்பம்|பட இயக்குநர்|history|வரலாறு|கால்வாய்|recipe|சமையல்|தகன|சிபில்|CIBIL|கடன்',re.I)
TN = re.compile(r'தமிழ்|தமிழக|Tamil|சென்னை|Chennai|மதுரை|Madurai|கோவை|Coimbatore|திருச்சி|Trichy|சேலம்|Salem|விஜய்|Vijay|ஸ்டாலின்|Stalin|உதயநிதி|Udhayanidhi|TVK|DMK|AIADMK|BJP|மாவட்ட|district|அரசு|government|நீதிமன்றம்|court|HC|SC',re.I)


def select(pool):
    # Use the enabled sources from this run, even if the configuration has
    # changed since collection. The edition applies its final relevance filter.
    wire = {feed["id"] for feed in pool["feeds"] if feed["livewire"]}
    cutoff = datetime.fromisoformat(pool["collected_at"]).timestamp() + 30 * 60
    candidates = [
        item for item in pool["items"]
        if item["source"] in wire
        and re.search(r"[\u0b80-\u0bff]", item["title"])
        and not BLOCKED.search(item["title"]) and TN.search(item["title"])
        and 0 < published(item) <= cutoff
    ]
    return sorted(candidates, key=published, reverse=True)[:20]


def publish(pool, root=ROOT):
    """Export the Admin DB snapshot. tn-ta/livewire.json belongs to its own publisher."""
    items = select(pool)
    # Export just the public fields used by Admin DB. Wire indexes preserve
    # exactly which candidates the collector selected.
    ordered = sorted(pool["items"], key=published, reverse=True)
    indexes = {item["id"]: i for i, item in enumerate(ordered)}
    snapshot = {
        "collected": int(datetime.fromisoformat(pool["collected_at"]).timestamp()),
        "feeds": pool["feeds"],
        "wire": [indexes[item["id"]] for item in items],
        "rows": [[x["source"], published(x), x["title"], x["link"]] for x in ordered],
    }
    write_json(root / "admin/snapshot.json", snapshot, indent=1)
    return len(items)


if __name__ == "__main__":
    publish(json.loads(POOL.read_text(encoding="utf-8")))
