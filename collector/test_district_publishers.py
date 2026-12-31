import json
import unittest
from unittest.mock import patch

from district_descriptions import Descriptions
from district_news import locally_relevant, usable_summary, incomplete_notice
from district_publishers import listing_url

TITLE = "சென்னையில் இன்று மாலை போக்குவரத்து மாற்றம்"
BODY = "மாலை முதல் வாகனங்கள் மாற்றுப்பாதையில் திருப்பி விடப்படும்."
STAMP = 1798660892


class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.reader = Descriptions([], usable_summary, limit=0)
        self.request = self.enterContext(patch.object(self.reader, "request"))
        self.row = dict(title=TITLE, published=STAMP)

    def test_public_cards(self):
        for source in ["ThanthiTV", "MaalaiMalar"]:
            url = listing_url(source, None)
            card = {"headline": TITLE, "url": url+"/story", "published-at": STAMP*1000,
                    "subheadline": BODY}
            self.request.return_value = ('<script id="static-page">'+json.dumps([card])+'</script>').encode()
            row = self.row.copy()
            self.reader.lookup(source, row, "chennai")
            self.assertEqual(row["summary"], BODY)
            other = dict(self.row, published=STAMP+1)
            self.reader.lookup(source, other, "madurai")
            self.assertNotIn("summary", other)
        self.assertEqual(self.request.call_count, 2)

    def test_district_scope(self):
        self.request.return_value = (f'<h3><a href="https://www.dinakaran.com/district/x">{TITLE}</a></h3>'
                                     f'<span timestamp="{STAMP}"></span><p class="sub-title">{BODY}</p>').encode()
        row = self.row.copy()
        self.reader.lookup("Dinakaran", row, "chennai")
        self.assertEqual(row["summary"], BODY)
        self.request.return_value = b""
        self.reader.lookup("Dinakaran", self.row, "madurai")
        self.assertNotIn("summary", self.row)

    def test_dinamalar_unique_match_and_intro(self):
        self.reader.limit = 1
        self.reader.loaded.add(listing_url("Dinamalar", None))
        item = dict(title=TITLE, stamp=STAMP-180, link="https://www.dinamalar.com/news/1")
        self.reader.add("Dinamalar", [item])
        data = {"detailpage": [{"newstitle": TITLE, "descriptions": [BODY]}]}
        page = {"props":{"pageProps":{"responseListingMain":{"detailnews":data}}}}
        self.request.return_value = ('<script id="__NEXT_DATA__">'+json.dumps(page)+'</script>').encode()
        self.reader.lookup("Dinamalar", self.row)
        self.assertEqual(self.row["summary"], BODY)
        self.reader.add("Dinamalar", [dict(item, link=item["link"]+"2")])
        self.assertEqual(len(self.reader.matches("Dinamalar", (TITLE, STAMP))), 2)
        self.assertFalse(self.reader.matches("Dinamalar", (TITLE, STAMP+60)))

    def test_dinamalar_statewide_article(self):
        self.reader.limit = 1
        self.reader.loaded.add(listing_url("Dinamalar", None))
        def page(payload):
            data = {"props": {"pageProps": payload}}
            return ('<script id="__NEXT_DATA__">'+json.dumps(data)+'</script>').encode()
        card = {"newstitle": TITLE, "nshow_from": "2026-12-31 19:32:03",
                "slug": "/news/tamil-nadu-news/example/123"}
        article = {"newstitle": TITLE, "descriptions": [BODY]}
        self.request.side_effect = [
            page({}), page({"responseListingMain": {"newlist": {"data": [card]}}}),
            page({"responseListingMainValue": {"detailnews": {"detailpage": [article]}}})]
        row = dict(title=TITLE, published=1798725723)
        self.reader.lookup("Dinamalar", row, "chengalpattu")
        self.assertEqual(row.get("summary"), BODY)
        self.request.assert_called_with("Dinamalar", "https://www.dinamalar.com"+card["slug"])

    def test_lead_places_event_elsewhere(self):
        row = dict(title="புதிய பேருந்து நிலையம் திறப்பு", summary="மதுரையில் புதிய பேருந்து நிலையம் திறக்கப்பட்டது.")
        self.assertFalse(locally_relevant(row, "chengalpattu"))
        self.assertTrue(locally_relevant(row, "madurai"))

    def test_unanswered_notices(self):
        self.assertTrue(incomplete_notice(dict(title="என்னென்ன கட்டுப்பாடுகள்?", summary="மணிகூண்டில் விளக்குகள் ஒளிர்ந்தன.")))
        self.assertTrue(incomplete_notice(dict(title="இந்த ரூட் மாறுது", summary="இன்று கூட்டம் அதிகமாக இருக்கும்.")))
        self.assertFalse(incomplete_notice(dict(title="இந்த ரூட் மாறுது", summary=BODY)))
        self.assertTrue(incomplete_notice(dict(title="என்னென்ன கட்டுப்பாடுகள்?", summary="பணிகள் தொடங்கின.")))
