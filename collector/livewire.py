from datetime import datetime
import json
import re

from feeds import POOL, ROOT, published, write_json


# These feeds carry only Tamil Nadu news, so a headline need not name a place.
TN_ONLY = {"DailyThanthiTN", "HinduTamilTN"}

# Keep in step with the place names in WIRE_STRONG_TA on the edition pages.
PLACES = """
சென்னை செங்கல்பட்டு காஞ்சிபுரம் திருவள்ளூர் வேலூர் இராணிப்பேட்டை திருப்பத்தூர்
திருவண்ணாமலை விழுப்புரம் மதுரை தேனி சிவகங்கை விருதுநகர் இராமநாதபுரம் தூத்துக்குடி
தென்காசி திருநெல்வேலி கன்னியாகுமரி கிருஷ்ணகிரி தருமபுரி சேலம் நாமக்கல் ஈரோடு
திருப்பூர் கோயம்புத்தூர் நீலகிரி கடலூர் மயிலாடுத்துறை நாகப்பட்டினம் திருவாரூர்
தஞ்சாவூர் கள்ளக்குறிச்சி அரியலூர் பெரம்பலூர் கரூர் திருச்சிராப்பள்ளி திண்டுக்கல்
புதுக்கோட்டை திருச்சி கோவை நெல்லை தஞ்சை கும்பகோணம் சிதம்பரம் வேளாங்கண்ணி இராமேஸ்வரம்
பழனி கொடைக்கானல் ஊட்டி ஏற்காடு ஒசூர் சிவகாசி ஸ்ரீபெரும்புதூர் தாம்பரம் ஆவடி
அம்பத்தூர் பொள்ளாச்சி மேட்டுப்பாளையம் அரக்கோணம் காட்பாடி ஆம்பூர் வாணியம்பாடி
திண்டிவனம் நெய்வேலி சீர்காழி மன்னார்குடி பட்டுக்கோட்டை காரைக்குடி பரமக்குடி சாத்தூர்
கோவில்பட்டி திருச்செந்தூர் நாகர்கோவில் அம்பாசமுத்திரம் சங்கரன்கோவில் பத்தமடை
பெரியகுளம் கம்பம் ஆண்டிப்பட்டி உசிலம்பட்டி திருமங்கலம் நிலக்கோட்டை ஒட்டன்சத்திரம்
காங்கேயம் தாராபுரம் பல்லடம் அவினாசி சத்தியமங்கலம் கோபிசெட்டிபாளையம் பெருந்துறை
ராசிபுரம் திருச்செங்கோடு குமாரபாளையம் ஆத்தூர் மேட்டூர் ஓமலூர் சங்ககிரி அரூர்
பாலக்கோடு பென்னாகரம் ஒகேனக்கல் பெரம்பூர் ஸ்ரீரங்கம் கோத்தகிரி குன்னூர்
""".split()


def place_pattern(name):
    """Match a place with its case endings: சேலம் / சேலத்தில், கடலூர் / கடலூரில்."""
    if name == "ஊட்டி":  # Not ஊட்டிய, "fed".
        return "ஊட்டி(?!ய(?!ில்))"
    if name == "கம்பம்":  # Inflected forms usually mean a pole.
        return name
    if name.endswith("ம்"):
        return name[:-2] + "(?:ம்|த்த)"
    if name.endswith("ட்டு"):
        return name[:-1]
    return name.removesuffix("்")


BLOCKED = re.compile(r'வாஸ்து|பல்லி|ஜோதிட|ராசி\s*பலன்|ராசியின|horoscope|astrology|trailer|box office|வசூல்|WTC|final|ஃபைனல்|sport|cricket|படத்தில்|திரைப்பட|cinema|movie|டயர்|tyre|சிற்பம்|பட இயக்குநர்|history|வரலாறு(?! காணாத)|recipe|சமையல்|தகன|சிபில்|CIBIL', re.I)
TN = re.compile(r'தமிழ்|தமிழக|Tamil|Chennai|Madurai|Coimbatore|Trichy|Salem|விஜய்|Vijay|ஸ்டாலின்|Stalin|உதயநிதி|Udhayanidhi|TVK|DMK|AIADMK|BJP|மாவட்ட|district|அரசு|government|நீதிமன்றம்|court|HC|SC|சட்டப்பேரவை|திமுக|அதிமுக|தவெக|விசிக|பாமக|தேமுதிக|அமமுக|நாம் தமிழர்|டிஎன்பிஎஸ்சி'
                r'|(?<![\u0b80-\u0bff])(?:' + '|'.join(map(place_pattern, PLACES)) + ')', re.I)


GOOGLE = "https://news.google.com/"


def headline(item):
    """Drop Google's publisher credit: "News18 Tamil" is not a Tamil Nadu signal."""
    title = item["title"]
    if item["link"].startswith(GOOGLE):
        title = title.rsplit(" - ", 1)[0]
    return title


def relevant(title, source=None):
    return bool(re.search(r"[\u0b80-\u0bff]", title) and not BLOCKED.search(title)
                and (source in TN_ONLY or TN.search(title)))


def unique(items):
    """Keep one copy per headline, preferring the publisher's link over Google's."""
    chosen = {}
    for item in items:
        key = re.sub(r"\W", "", headline(item).casefold())
        if key not in chosen or (GOOGLE in chosen[key]["link"] and GOOGLE not in item["link"]):
            chosen[key] = item
    return list(chosen.values())


def select(pool):
    # Use the enabled sources from this run, even if the configuration has
    # changed since collection. The edition applies its final relevance filter.
    wire = {feed["id"] for feed in pool["feeds"] if feed["livewire"]}
    cutoff = datetime.fromisoformat(pool["collected_at"]).timestamp() + 30 * 60
    candidates = [
        item for item in pool["items"]
        if item["source"] in wire
        and relevant(headline(item), item["source"])
        and 0 < published(item) <= cutoff
    ]
    return sorted(unique(candidates), key=published, reverse=True)[:20]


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
