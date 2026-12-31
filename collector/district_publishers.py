"""Read only the public listing data needed to describe Google News stories."""
from datetime import datetime, timedelta, timezone
from html import unescape
import json
import re
from website_reader import clean

LISTING_URLS = {
    "ThanthiTV": "https://www.thanthitv.com/news/tamilnadu",
    "MaalaiMalar": "https://www.maalaimalar.com/news/tamilnadu",
    "Dinamalar": "https://www.dinamalar.com/rss.xml",
}
# Paths advertised on Dinakaran's district menu.
DK_PATHS = {s: s for s in (
    "vellore viluppuram virudhunagar ramanathapuram madurai perambalur nilgiris "
    "namakkal nagapattinam theni thoothukudi tiruvannamalai tiruppur tiruchirappalli "
    "dindigul dharmapuri thanjavur salem sivaganga coimbatore krishnagiri karur "
    "cuddalore erode ariyalur").split()}
DK_PATHS.update(pudukkottai="pudukottai", tiruvarur="thiruvarur", tiruvallur="thiruvallur",
                tirunelveli="tiruvelveli", chennai="chennai_news", kancheepuram="kanchipuram",
                kanniyakumari="kanyakumari")


def listing_url(source, slug):
    if source == "Dinakaran" and slug in DK_PATHS:
        return "https://www.dinakaran.com/district/" + DK_PATHS[slug]
    return LISTING_URLS.get(source)


def page_data(html, script_id):
    match = re.search(r'<script\b[^>]*\bid="' + script_id + r'"[^>]*>(.*?)</script>', html, re.S)
    return json.loads(match[1]) if match else {}


def cards(node):
    if isinstance(node, list):
        for child in node:
            yield from cards(child)
    elif isinstance(node, dict):
        stamp = node.get("published-at")
        if isinstance(stamp, int) and clean(node.get("headline")) and clean(node.get("url")):
            yield dict(title=clean(node["headline"]), link=node["url"], stamp=stamp // 1000,
                       summary=clean(node.get("subheadline")))
        for child in node.values():
            yield from cards(child)


def district_cards(html):
    for block in html.split("<h3>")[1:]:
        title = re.match(r'\s*<a href="(https://www.dinakaran.com/district/[^"]+)">([^<]+)</a>', block)
        stamp = re.search(r'timestamp="(\d{10})"', block)
        body = re.search(r'<p class="sub-title">(.*?)</p>', block, re.S)
        if title and stamp and body:
            yield dict(title=unescape(title[2]), link=title[1], stamp=int(stamp[1]), summary=body[1])


def dinamalar_intro(html, title):
    data = page_data(html, "__NEXT_DATA__")
    for key in ("props", "pageProps", "responseListingMain", "detailnews", "detailpage"):
        if not isinstance(data, dict):
            return ""
        if key == "responseListingMain":
            data = data.get("responseListingMainValue") or data.get(key)
        else:
            data = data.get(key)
    if isinstance(data, list) and data and isinstance(data[0], dict):
        paragraphs = data[0].get("descriptions")
        if clean(data[0].get("newstitle")) == clean(title) and isinstance(paragraphs, list) and paragraphs:
            return clean(paragraphs[0])
    return ""


def dinamalar_listing(slug):
    names = {"pudukkottai": "pudukottai", "sivaganga": "sivagangai",
             "tiruvallur": "thiruvallur", "tiruvarur": "thiruvarur",
             "tiruchirappalli": "trichirappalli", "tirunelveli": "thirunelveli"}
    return "https://www.dinamalar.com/news/tamil-nadu-district-news-" + names.get(slug, slug)


DINAMALAR_TN = "https://www.dinamalar.com/news/tamil-nadu-news"


def dinamalar_cards(html):
    data = page_data(html, "__NEXT_DATA__")
    for key in ("props", "pageProps"):
        if not isinstance(data, dict):
            return
        data = data.get(key)
    if not isinstance(data, dict):
        return
    statewide = "responseListingMain" in data
    path_keys = (("responseListingMain", "newlist", "data") if statewide else
                 ("responseapidata", "districtlisting", "data"))
    for key in path_keys:
        if not isinstance(data, dict):
            return
        data = data.get(key)
    if not isinstance(data, list):
        return
    for row in data:
        if not isinstance(row, dict):
            continue
        path = clean(row.get("slug"))
        if not path.startswith("/news/") or not clean(row.get("newstitle")):
            continue
        try:
            # Statewide news preserves seconds. District cards use minute precision.
            local = datetime.strptime(clean(row.get("nshow_from" if statewide else "newsdate")), "%Y-%m-%d %H:%M:%S")
            if not statewide:
                local = local.replace(second=0)
            stamp = int(local.replace(tzinfo=timezone(timedelta(minutes=330))).timestamp())
        except (ValueError, OverflowError):
            continue
        yield dict(title=row["newstitle"], stamp=stamp, summary=clean(row.get("newsdescription")),
                   link="https://www.dinamalar.com" + path)


def dinamani(html, path):
    decoder = json.JSONDecoder()
    for match in re.finditer(r'self\.__next_f\.push\(\[1,(")', html):
        try:
            chunk, _ = decoder.raw_decode(html, match.start(1))
        except ValueError:
            continue
        for marker in re.finditer(r'"_raw":', chunk):
            try:
                obj, _ = decoder.raw_decode(chunk, marker.end())
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            slug = "/" + str(obj.get("slug", ""))
            stamp = obj.get("first-published-at") or obj.get("last-published-at")
            if slug.startswith(path + "/") and isinstance(stamp, int):
                yield dict(title=obj.get("headline"), summary=obj.get("subheadline"),
                           stamp=stamp // 1000, link="https://www.dinamani.com" + slug)
