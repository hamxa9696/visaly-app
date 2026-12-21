import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ja import discovery, sponsors

UK_PAGE = '<a href="https://assets.publishing.service.gov.uk/media/x/Worker_Register.csv">CSV</a>'


def uk_csv(extra=()):
    rows = ["Organisation Name,Town/City,County,Type & Rating,Route"]
    rows += [f"Filler {i} Ltd,Leeds,,Worker (A rating),Skilled Worker" for i in range(1200)]
    rows += [
        "Fallow Transit Limited,Bristol,,Worker (A rating),Skilled Worker",
        "Choir Only Ltd,York,,Worker (A rating),Religious Worker",
        *extra,
    ]
    return "\n".join(rows)


def nl_html():
    rows = "".join(
        f'<tr><th scope="row">Filler {i} B.V.</th><td>{10000000 + i}</td></tr>' for i in range(1200)
    )
    rows += '<tr><th scope="row">Caf&eacute; Noord B.V.</th><td>12345678</td></tr>'
    return f"<table><thead><tr><th>Organisation</th></tr></thead>{rows}</table>"


def getter(url):
    if url == sponsors.UK_PAGE:
        return UK_PAGE
    if url.endswith(".csv"):
        return uk_csv()
    if url == sponsors.NL_PAGE:
        return nl_html()
    raise AssertionError(url)


class SponsorRegisterTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        env = patch.dict(os.environ, {"JA_DATA_HOME": self.home.name})
        env.start()
        self.addCleanup(env.stop)
        discovery.register_evidence.cache_clear()
        self.addCleanup(discovery.register_evidence.cache_clear)

    def test_refresh_parses_both_registers_and_skips_when_fresh(self):
        results = sponsors.refresh(getter=getter, countries=("GB", "NL"))
        self.assertEqual(["updated", "updated"], [r["status"] for r in results])
        self.assertEqual(1201, results[0]["rows"])  # religious route excluded
        again = sponsors.refresh(getter=lambda url: self.fail("refetched"), countries=("GB", "NL"))
        self.assertEqual(["fresh", "fresh"], [r["status"] for r in again])
        self.assertTrue((Path(self.home.name) / "registers.db").is_file())

    def test_matching_ignores_legal_forms_case_and_accents(self):
        sponsors.refresh(getter=getter, countries=("GB", "NL"))
        self.assertEqual(
            "Fallow Transit Limited", sponsors.lookup("FALLOW TRANSIT LTD", "gb")["employer"]
        )
        self.assertEqual("Café Noord B.V.", sponsors.lookup("Cafe Noord", "NL")["employer"])
        self.assertIsNone(sponsors.lookup("Fallow", "GB"))  # no fuzzy partial matches
        self.assertIsNone(sponsors.lookup("Choir Only", "GB"))  # not a work route
        self.assertIsNone(sponsors.lookup("Fallow Transit", "NL"))  # wrong country
        self.assertIsNone(sponsors.lookup("Fallow Transit", "DE"))
        found = sponsors.lookup("Acme t/a Fallow Transit", "GB")
        self.assertEqual("Fallow Transit Limited", found["employer"])

    def test_incomplete_download_keeps_previous_copy(self):
        sponsors.refresh(getter=getter, countries=("GB", "NL"))
        broken = sponsors.refresh(
            force=True, getter=lambda url: "Organisation Name,Route\n", countries=("GB", "NL")
        )
        self.assertEqual(["error", "error"], [r["status"] for r in broken])
        self.assertIsNotNone(sponsors.lookup("Fallow Transit", "GB"))

    def test_untrusted_hosts_are_refused(self):
        with self.assertRaisesRegex(ValueError, "not allowed"):
            sponsors.fetch("https://example.com/register.csv")
        with self.assertRaisesRegex(ValueError, "not allowed"):
            sponsors.fetch("http://www.gov.uk/register.csv")

    def test_register_upgrades_unspecified_but_never_overrides_denial(self):
        sponsors.refresh(getter=getter, countries=("GB", "NL"))
        evidence = discovery.register_evidence("Fallow Transit", "GB")
        self.assertEqual({"employer", "source", "checked"}, set(evidence))
        silent = discovery.classify_sponsorship("We build trains.", evidence)
        self.assertEqual("B", silent["category"])
        denial = discovery.classify_sponsorship("We cannot offer visa sponsorship.", evidence)
        self.assertEqual("D", denial["category"])
        self.assertIsNone(discovery.register_evidence("Unknown Co", "GB"))


if __name__ == "__main__":
    unittest.main()
