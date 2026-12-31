import unittest

from summary_quality import candidate, candidates, sentences


class SummaryTests(unittest.TestCase):
    def test_abbreviations(self):
        for short in ("ஐ.டி.", "டாக்டர்.", "ரூ.", "ஜன.", "எஸ்."):
            fragment = "கோவை காளப்பட்டியைச் சேர்ந்த " + short
            self.assertEqual(list(sentences(fragment)), [])
            complete = fragment + " நிறுவன ஊழியர்கள் இன்று பணிக்குத் திரும்பினர்."
            self.assertEqual(list(sentences(complete)), [complete])

    def test_unrelated_or_repeated_headline(self):
        title = "பொள்ளாச்சியில் பள்ளி மாணவர்களுக்கு இலவச புத்தகங்கள் வழங்கப்பட்டன"
        for body in (title + ".", "குன்னூரில் சாலைகள் சீரமைக்கும் பணிகள் தொடங்கின.",
                     "பொள்ளாச்சியில் பள்ளி மாணவர்களுக்கு இலவச புத்தகங்கள்…"):
            self.assertIsNone(candidate(dict(title=title, stamp=1, summary=body), 2))

    def test_repeated_intro_and_fallback(self):
        intro = "புத்தாண்டு விழாவை வரவேற்க மக்கள் உற்சாகத்துடன் தயாராகி வருகின்றனர்."
        extra = "புதுச்சேரி கடற்கரையில் சுற்றுலாப் பயணிகளுக்காக இசை நிகழ்ச்சி ஏற்பாடு செய்யப்பட்டது."
        rows = [dict(title="புதுச்சேரியில் புத்தாண்டு விழா", stamp=1, summary=intro, lead=intro+" "+extra),
                dict(title="தாய்லாந்தில் புத்தாண்டு விழா", stamp=1, summary=intro)]
        self.assertTrue(candidate(rows[1], 2))
        first, second = candidates(rows, 2)
        self.assertEqual(first["summary"], extra)
        self.assertIsNone(second)

    def test_plan_change(self):
        row = dict(title="தமிழக பள்ளிகள் திறப்பு தேதி ஒத்திவைப்பு", stamp=1,
                   summary="தமிழக பள்ளிகள் திங்கட்கிழமை திறக்கப்படும் என அறிவிக்கப்பட்டிருந்தது.")
        self.assertFalse(candidate(row, 2))
