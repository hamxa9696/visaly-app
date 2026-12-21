import unittest

from ja.market import load_catalog, resolve_market, skill_root


class MarketTests(unittest.TestCase):
    def test_every_profile(self):
        routes = (
            ("GB", "Manchester", "England", "en", "uk", "en-GB"),
            ("GB", "St. Andrews", "", "en", "scotland", "en-GB"),
            ("IE", "Cork", "", "en", "ireland", "en-IE"),
            ("CA", "Montréal", "CA-QC", "en-CA", "canada_en", "en-CA"),
            ("CA", "Trois-Rivières", "", "fr", "quebec", "fr-CA"),
            ("FI", "Helsinki", "", "fi", "finland", "fi-FI"),
            ("FI", "Mariehamn", "Åland", "sv", "finland_sv", "sv-FI"),
            ("NL", "Rotterdam", "", "nl", "netherlands", "nl-NL"),
            ("CH", "Zürich", "", "de", "switzerland_de", "de-CH"),
            ("CH", "Lausanne", "CH-VD", "fr", "switzerland_fr", "fr-CH"),
            ("CH", "Lugano", "", "it", "switzerland_it", "it-CH"),
            ("IT", "Milano", "", "it", "italy", "it-IT"),
            ("FR", "Paris", "", "fr", "france", "fr-FR"),
            # English documents for English ads; a local-language ad needs English accepted
            ("DE", "Berlin", "", "en", "germany", "en-GB"),
            ("SE", "Stockholm", "", "en", "sweden", "en-GB"),
            ("NO", "Oslo", "", "en", "norway", "en-GB"),
            ("DK", "Copenhagen", "", "en", "denmark", "en-GB"),
            ("LU", "Luxembourg City", "", "en", "luxembourg", "en-GB"),
            ("PT", "Lisbon", "", "en", "portugal", "en-GB"),
            ("AE", "Dubai", "", "en", "gulf", "en-GB"),
        )
        for country, city, region, lang, market, locale in routes:
            with self.subTest(market=market):
                result = resolve_market(
                    {"country": country, "city": city, "region": region, "language": lang}
                )
                self.assertEqual((market, locale), (result.id, result.locale))
                self.assertEqual("Letter" if country == "CA" else "A4", result.rules["paper"])
        self.assertEqual({route[4] for route in routes}, load_catalog(skill_root())[1].keys())

    def test_routes_for_multilingual_cantons(self):
        base = {"country": "CH", "city": "Fribourg", "region": "", "language": "en"}
        with self.assertRaisesRegex(ValueError, "MARKET_UNRESOLVED"):
            resolve_market(base)
        self.assertEqual("switzerland_de", resolve_market({**base, "language": "de"}).id)
        alternate = resolve_market({**base, "locality_language": "fr"})
        self.assertEqual(("switzerland_fr", "en-GB"), (alternate.id, alternate.locale))
        with self.assertRaisesRegex(ValueError, "MARKET_UNRESOLVED"):
            resolve_market({**base, "language": "it"})

    def test_language_gate_and_explicit_english_fallback(self):
        job = {"country": "NL", "city": "Utrecht", "language": "nl"}
        for language in ({}, {"nl": "B1"}):
            with (
                self.subTest(level=language),
                self.assertRaisesRegex(ValueError, "LANGUAGE_BELOW_LEVEL"),
            ):
                resolve_market(job, language)
        local = resolve_market(job, {"nl": "B2"})
        self.assertEqual("nl-NL", local.locale)
        self.assertTrue(local.documents_available)
        english_job = {**job, "accepts_english": True}
        english = resolve_market(english_job, {"nl": "B1"})
        self.assertEqual("en-GB", english.locale)
        self.assertTrue(english.documents_available)
        english_job["languages_required"] = {"en": "C1"}
        with self.assertRaisesRegex(ValueError, "LANGUAGE_REQUIREMENT"):
            resolve_market(english_job, {"en": "B2"})

    def test_public_sector_form_uses_distinct_route(self):
        job = {"country": "GB", "city": "Edinburgh", "language": "en", "public_sector_form": True}
        result = resolve_market(job)
        self.assertEqual("scotland", result.id)
        self.assertEqual("supporting_statement", result.route)
        self.assertFalse(result.documents_available)
