"""Tamil district and town matching for publisher feeds."""
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

from feeds import DISTRICTS

PLACES = json.loads(Path(__file__).with_name("localities.json").read_text())
AMBIGUOUS = set("Mettupalayam Sulur Chidambaram Palani Bhavani Bargur Melur Thirumangalam "
                "Gudalur Attur Papanasam Cumbum Srirangam Arani".split())


def district_names(feeds, *, include_disabled=False):
    result = {d["slug"]: [d["name"]] for d in DISTRICTS.values()} if include_disabled else {}
    for f in feeds:
        if (include_disabled or f["enabled"]) and f["id"] in DISTRICTS:
            d = DISTRICTS[f["id"]]
            query = parse_qs(urlsplit(f["url"]).query)["q"][0]
            result[d["slug"]] = [d["name"], *query.removesuffix(" when:1d").split(" OR ")]
    return result


def locality(text, slug, names, scoped=False):
    text = re.sub(r"^\s*[஀-௿]+\s*[:：]\s*", "", text.replace("ா்", "ர்"))
    for name in set(names):
        if name.endswith("ம்"):
            pattern = re.escape(name[:-2]) + "(?:ம்|த்தி[லன]்|த்தை|த்திற்கு)"
        elif name.endswith(("ர்", "ல்")):
            pattern = re.escape(name[:-1]) + "(?:்|ில்|ின்|ுக்கு|ை)"
        elif name.endswith("டு"):
            pattern = re.escape(name[:-2]) + "(?:டு|ட்டில்|ட்டின்|ட்டுக்கு|ட்டை)"
        else:
            pattern = re.escape(name) + "(?:யில்|யின்|யை|க்கு|யிலிருந்து)?"
        if re.search(r"(?<![஀-௿])" + pattern + r"(?![஀-௿])", text):
            return slug
    for town, variants in PLACES.get(slug, {}).items():
        if town in AMBIGUOUS and not scoped:
            continue
        if re.search(r"(?<![஀-௿])(?:" + variants + r")(?:ம்|த்தி[லன]்?|த்தை|யில்|யை|ல்|லில்|ன்|னை|ட்டு|ில்|ிற்கு|ுக்கு|க்கு|லிருந்து|யிலிருந்து|ருக்கு|லுக்கு)?(?![஀-௿])", text):
            return town
    return None
