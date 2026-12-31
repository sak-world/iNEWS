import unittest
from unittest.mock import patch

from district_descriptions import Descriptions, introduction
from district_news import district_news, usable_summary, coverage

FEED = dict(id="DailyThanthiTN", enabled=True, url="https://www.dailythanthi.com/news.rss")
TITLE = "சென்னையில் நாளை மின்தடை அறிவிப்பு"
DETAIL = "காலை ஒன்பது மணி முதல் பராமரிப்புப் பணிகள் நடைபெறும்."
DATE = "Thu, 01 Jan 1970 00:01:00 GMT"
ITEM = dict(title=TITLE + " - Daily Thanthi", published=DATE)
LINK = "https://www.dailythanthi.com/news/example"


def rss(body="", link=LINK):
    return (f'<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item>'
            f'<title>{TITLE}</title><pubDate>{DATE}</pubDate><link>{link}</link>'
            f'<content:encoded><![CDATA[{body}]]></content:encoded></item></channel></rss>').encode()


class DescriptionTests(unittest.TestCase):
    def setUp(self):
        self.lookup = Descriptions([FEED], usable_summary)
        self.request = self.enterContext(patch.object(self.lookup, "request"))

    def collect(self, item=ITEM, previous=()):
        return district_news([item], 100, "chennai", {"chennai": {"சென்னை"}}, self.lookup, previous)

    def test_intro_and_reuse(self):
        self.request.return_value = rss("<p>சென்னை,</p><p>" + DETAIL + "</p>")
        rows = self.collect()
        self.assertEqual(rows[0]["summary"], DETAIL)
        self.assertEqual(self.collect(), rows)
        self.request.assert_called_once()
        self.lookup = Descriptions([FEED], usable_summary)
        with patch("district_descriptions.download") as download:
            self.assertEqual(self.collect(previous=rows), rows)
            download.assert_not_called()

    def test_metadata(self):
        self.request.side_effect = [rss(), f'<meta property="og:description" content="{DETAIL}">'.encode()]
        self.assertEqual(self.collect()[0]["summary"], DETAIL)
        self.assertEqual(self.request.call_count, 2)

    def test_no_wrong_matches(self):
        self.request.return_value = rss(DETAIL)
        self.assertNotIn("summary", self.collect(dict(ITEM, title=TITLE+" - Other"))[0])
        self.request.assert_not_called()
        for change in [dict(title="வேறு மாவட்டத்தில் நாளை மின்தடை - Daily Thanthi"),
                       dict(published=DATE.replace("01:00", "01:01"))]:
            self.assertNotIn("summary", self.collect(dict(ITEM, **change))[0])
        self.request.assert_called_once()

    def test_failure_and_coverage(self):
        self.request.side_effect = TimeoutError()
        rows = self.collect()
        self.assertEqual(coverage(rows, "chennai")["suppressed"], 1)
        rows[0]["summary"] = DETAIL
        self.assertEqual(coverage(rows, "chennai")["visibleSummaries"], 1)
        self.assertEqual(coverage(rows, "kanniyakumari")["visibleSummaries"], 0)

    def test_foreign_link_and_bilingual_teaser(self):
        self.request.return_value = rss(link="https://other.example/article")
        self.assertNotIn("summary", self.collect()[0])
        self.request.assert_called_once()
        self.assertFalse(usable_summary(TITLE, introduction(DETAIL[:-1]+"|More in English.")))
