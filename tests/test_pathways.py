import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from ja import boards, discovery, places, routes, sponsors
from ja.db import candidate_root, transaction


def xlsx(rows):
    """Minimal XLSX with inline strings (first worksheet only)."""

    def cell(ref, value):
        return f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'

    body = "".join(
        f'<row r="{n}">'
        + "".join(cell(f"{chr(65 + i)}{n}", value) for i, value in enumerate(row))
        + "</row>"
        for n, row in enumerate(rows, start=1)
    )
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{body}</sheetData></worksheet>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as book:
        book.writestr("xl/worksheets/sheet1.xml", sheet)
    return buffer.getvalue()


def ie_file():
    header = ["Employer Name", *[f"Permits Issued {m}" for m in range(11)], "Total"]
    rows = [header] + [[f"Filler {i} Limited", *[""] * 11, "1"] for i in range(1100)]
    rows += [["Stripe Payments Europe Limited", *[""] * 11, "40"], ["Total", *[""] * 11, "1140"]]
    return xlsx(rows)


def lmia_file():
    header = [
        "Province/Territory",
        "Program Stream",
        "Employer",
        "Address",
        "Occupation",
        "Incorporate Status",
        "Approved LMIAs",
        "Approved Positions",
    ]
    rows = [["Title row"], header]
    rows += [
        [
            "Ontario",
            "High Wage",
            f"Filler {i} Inc.",
            "Toronto, ON",
            "72310-Carpenters",
            "",
            "1",
            "1",
        ]
        for i in range(1100)
    ]
    rows += [
        [
            "Nova Scotia",
            "High Wage",
            "Harbour Projects Ltd.",
            "Halifax, NS",
            "13100-Administrative officers",
            "",
            "1",
            "2",
        ],
        [
            "Nova Scotia",
            "Low Wage",
            "Low Wage Only Inc.",
            "Halifax, NS",
            "65201-Cooks",
            "",
            "1",
            "1",
        ],
    ]
    return xlsx(rows)


def aip_nl_page():
    rows = "".join(
        f"<tr><td><a href='#'>Filler {i} Inc.</a></td><td>St. John's</td><td>1-Jan-24</td>"
        f"<td>63200</td><td>72</td></tr>"
        for i in range(120)
    )
    rows += (
        "<tr><td><a href='#'>Nasdaq Canada Inc.</a></td><td>St. John's</td>"
        "<td>1-Jan-24</td><td>62100, 13100</td><td>52</td></tr>"
    )
    return f"<table><thead><tr><th>Employer Name</th></tr></thead><tbody>{rows}</tbody></table>"


def getter(url, binary=False):
    if url.startswith("https://enterprise.gov.ie/"):
        return ie_file()
    if url == sponsors.LMIA_PACKAGE:
        return (
            '{"result": {"resources": [{"format": "XLSX", "language": ["en"], "created": "2026-10-30",'
            ' "url": "https://open.canada.ca/x/tfwp_2026q2_pos_en.xlsx"}]}}'
        )
    if url.endswith("_pos_en.xlsx"):
        return lmia_file()
    if url == sponsors.AIP_NL_PAGE:
        return aip_nl_page()
    raise AssertionError(url)


class Home(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        env = patch.dict(os.environ, {"JA_DATA_HOME": self.home.name})
        env.start()
        self.addCleanup(env.stop)
        discovery.employer_signals.cache_clear()
        self.addCleanup(discovery.employer_signals.cache_clear)


class EmployerListTests(Home):
    def test_new_lists_parse_and_match_with_programme_region(self):
        results = sponsors.refresh(
            getter=getter, countries=("IE", "CA-LMIA", "CA-AIP-NL", "CA-NB-CWP")
        )
        self.assertEqual(["updated"] * 4, [r["status"] for r in results], results)
        ie = sponsors.signals("Stripe Payments Europe", "IE")
        self.assertEqual(40, ie["register"]["permits"])
        self.assertIsNone(ie["programme"])
        lmia = sponsors.signals("Harbour Projects", "CA")["register"]
        self.assertEqual("13100", lmia["occupations"])
        self.assertIsNone(sponsors.signals("Low Wage Only", "CA")["register"])  # stream filtered
        in_nl = sponsors.signals("Nasdaq Canada", "CA", "NL")["programme"]
        self.assertEqual("CA-AIP-NL", in_nl["list"])
        self.assertIn("13100", in_nl["occupations"])
        self.assertIsNone(
            sponsors.signals("Nasdaq Canada", "CA", "ON")["programme"]
        )  # other province
        irving = sponsors.signals("JD Irving", "CA", "NB")["programme"]  # initials folded
        self.assertEqual("New Brunswick Critical Worker Pilot", irving["programme"])

    def test_import_handles_trading_names_and_rejects_bad_input(self):
        folder = Path(self.home.name)
        listing = folder / "certified.csv"
        listing.write_text(
            "Employer\n"
            + "".join(f"Yritys {i} Oy\n" for i in range(6))
            + "1234 Holdings o/a Nordic Build\n"
        )
        result = sponsors.import_file("FI-CERT", listing, "https://migri.fi/en/certified-employers")
        self.assertEqual(7, result["rows"])
        found = sponsors.signals("Nordic Build", "FI")["programme"]
        self.assertEqual("Migri certified employers", found["programme"])
        with self.assertRaises(ValueError):
            sponsors.import_file("GB", listing, "https://example.org")
        with self.assertRaises(ValueError):
            sponsors.import_file("FI-CERT", listing, "http://migri.fi")


PROGRAMME = {"employer": "X", "programme": "AIP"}
REGISTER = {"employer": "X", "source": "https://www.gov.uk/x", "checked": "2026-12-09"}


class TierTests(unittest.TestCase):
    def tier(self, text, register=None, programme=None):
        return discovery.classify_sponsorship(text, register, programme)

    def test_order_follows_employer_first_ranking(self):
        offer = "We offer visa sponsorship for this role."
        self.assertEqual(1, self.tier(offer, programme=PROGRAMME)["tier"])
        self.assertEqual(2, self.tier("We build ships.", REGISTER, PROGRAMME)["tier"])
        self.assertEqual(3, self.tier(offer)["tier"])
        self.assertEqual(4, self.tier("We build ships.", REGISTER)["tier"])
        self.assertEqual(5, self.tier("We build ships.")["tier"])

    def test_denial_wins_over_every_list(self):
        found = self.tier("We cannot offer visa sponsorship.", REGISTER, PROGRAMME)
        self.assertEqual(("D", None), (found["category"], found["tier"]))

    def test_stored_vacancies_without_tier_still_rank(self):
        self.assertEqual(3, discovery.tier_of({"category": "A"}))
        self.assertEqual(4, discovery.tier_of({"category": "B"}))


class RouteTests(unittest.TestCase):
    def test_salary_reading(self):
        self.assertEqual((40000, "GBP"), routes.salary("£35,000 - £40,000 per annum"))
        self.assertEqual((48000, "EUR"), routes.salary("€4,000 per month"))
        self.assertEqual((55000, "GBP"), routes.salary("Package around £55k"))
        self.assertIsNone(routes.salary("A £500 joining voucher"))  # no unit, too small
        self.assertIsNone(routes.salary("Competitive salary"))

    def test_flags_never_remove_and_explain(self):
        uk = routes.flags("GB", "Project Coordinator", "Salary £30,000 per year")
        self.assertEqual({"UK_ROLE_LEVEL", "BELOW_VISA_FLOOR"}, {f["flag"] for f in uk})
        self.assertEqual([], routes.flags("GB", "Project Manager", "£60,000 per year"))
        self.assertEqual([], routes.flags("IE", "Business Development Manager", "Competitive"))
        self.assertEqual(
            ["IE_INELIGIBLE_ROLE"],
            [f["flag"] for f in routes.flags("IE", "Telesales Executive", "")],
        )
        self.assertEqual(
            [], routes.flags("GB", "Project Manager", "€20,000 per year")
        )  # other currency


class PlaceTests(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(
            {"country": "CA", "city": "Halifax", "region": "NS", "language": "en"},
            places.resolve("Halifax, NS"),
        )
        self.assertEqual("IE", places.resolve("Dublin, Ireland")["country"])
        self.assertIsNone(places.resolve("Vienna, Austria"))
        self.assertEqual("DE", places.resolve("Berlin, Germany")["country"])
        self.assertEqual("AE", places.resolve("Dubai")["country"])
        self.assertIsNone(places.resolve("Remote"))
        self.assertTrue(places.is_remote("Remote - UK"))


def store(connection, number, title, sponsorship, location, description="Role.", remote=False):
    connection.execute(
        "INSERT INTO vacancies(id, board, external_id, content_hash, vacancy_json, first_seen, last_seen)"
        " VALUES (?, 'b', ?, 'h', ?, 'now', 'now')",
        (
            f"V-{number}",
            str(number),
            discovery.encode(
                {
                    "source": "greenhouse",
                    "board": "b",
                    "external_id": str(number),
                    "title": title,
                    "company": f"Company {number}",
                    "location": "Remote" if remote else "Somewhere",
                    "structured_location": location,
                    "description": description,
                    "apply_url": f"https://example.org/{number}",
                    "canonical_url": f"https://example.org/{number}",
                    "sponsorship": sponsorship,
                    "remote": remote,
                }
            ),
        ),
    )


class ShortlistTests(Home):
    def setUp(self):
        super().setUp()
        self.folder = candidate_root("shortlist", create=True)
        gb = {"country": "GB", "city": "London", "language": "en"}
        ca = {"country": "CA", "city": "Halifax", "region": "NS", "language": "en"}
        with transaction(self.folder, create=True) as db:
            store(db, 1, "Project Manager", {"category": "B", "tier": 4, "evidence": {}}, gb)
            store(db, 2, "Project Manager", {"category": "A", "tier": 3, "evidence": "x"}, gb)
            store(db, 3, "Project Manager", {"category": "B", "tier": 2, "evidence": {}}, ca)
            store(db, 4, "Project Coordinator", {"category": "A", "tier": 3, "evidence": "x"}, gb)
            store(db, 5, "Line Cook", {"category": "A", "tier": 3, "evidence": "x"}, ca)
            store(db, 6, "Project Manager", {"category": "D", "tier": None, "evidence": "x"}, gb)
            store(
                db,
                7,
                "Business Development Manager",
                {"category": "C", "tier": 5, "evidence": None},
                None,
                remote=True,
            )

    def shortlist(self, **options):
        with transaction(self.folder) as db:
            return discovery.shortlist(db, **options)

    def test_tier_then_flags_and_scope(self):
        result = self.shortlist()
        self.assertEqual(
            ["V-3", "V-2", "V-4", "V-1"], [v["vacancy_id"] for v in result["vacancies"]]
        )
        flagged = next(v for v in result["vacancies"] if v["vacancy_id"] == "V-4")
        self.assertEqual("UK_ROLE_LEVEL", flagged["route_flags"][0]["flag"])  # kept, ranked lower
        reasons = {r["vacancy_id"]: r["reason"] for r in result["rejected"]}
        self.assertEqual("ROLE_OUT_OF_SCOPE", reasons["V-5"])
        self.assertEqual("SPONSOR_D", reasons["V-6"])

    def test_remote_mode_needs_no_visa_signal(self):
        result = self.shortlist(remote_only=True, remote_market="GB")
        self.assertEqual(["V-7"], [v["vacancy_id"] for v in result["vacancies"]])
        self.assertEqual("GB", result["vacancies"][0]["location"]["country"])


def greenhouse_jobs(location):
    return {
        "jobs": [
            {
                "id": 1,
                "internal_job_id": 2,
                "title": "Business Development Manager",
                "location": {"name": location},
                "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/1",
                "content": "<p>Grow our pipeline.</p>",
            }
        ]
    }


class BoardTests(Home):
    def test_slugs(self):
        self.assertEqual(["mobsquad"], boards.slugs("10380008 Canada Inc. o/a MobSquad"))
        self.assertEqual(
            ["nasdaqcanada", "nasdaq-canada", "nasdaq"], boards.slugs("Nasdaq Canada Inc.")
        )

    def test_probe_requires_a_vacancy_in_the_employers_country(self):
        def fetch(url, etag):
            if "smartrecruiters" in url:
                return 200, {}, {"content": [], "totalFound": 0}  # answers for any slug
            if url.endswith("/boards/acme"):  # whose board it is
                return 200, {}, {"name": "Acme"}
            if "greenhouse" in url and "/acme/" in url:
                return 200, {}, greenhouse_jobs(self.location)
            return 404, {}, None

        self.location = "Dublin, Ireland"
        found = boards.probe(
            {"name": "Acme Limited", "country": "IE"}, fetch=fetch, wait=lambda s: None
        )
        self.assertEqual({"adapter": "greenhouse", "board": "acme", "jobs": 1}, found)
        self.location = "Austin, Texas"
        self.assertIsNone(
            boards.probe(
                {"name": "Acme Limited", "country": "IE"}, fetch=fetch, wait=lambda s: None
            )
        )

    @patch("ja.boards.known", return_value=[])  # only the boards this test finds
    def test_build_records_results_and_yields_seeds(self, _known):
        sponsors.store(
            "IE",
            "https://enterprise.gov.ie/x.xlsx",
            [
                sponsors.entry("Acme Limited", permits=12),
                sponsors.entry("Pizza Place Limited", permits=30),
                sponsors.entry("Tiny Limited", permits=1),
            ],
        )

        def fetch(url, etag):
            if url.endswith("/boards/acme"):
                return 200, {}, {"name": "Acme"}
            if "greenhouse" in url and "/acme/" in url:
                return 200, {}, greenhouse_jobs("Cork, Ireland")
            return 404, {}, None

        result = boards.build(["IE"], fetch=fetch, wait=lambda s: None)
        self.assertEqual(1, result["checked"])  # pizza place and 1-permit employer skipped
        self.assertEqual(
            [{"adapter": "greenhouse", "board": "acme", "company": "Acme Limited", "auto": True}],
            boards.seeds(["IE"]),
        )
        again = boards.build(
            ["IE"], fetch=lambda url, etag: self.fail("rechecked"), wait=lambda s: None
        )
        self.assertEqual(0, again["checked"])

    def test_generated_seed_reads_locations_itself(self):
        seed = discovery.read_seed(
            {"adapter": "greenhouse", "board": "acme", "company": "Acme Limited", "auto": True}
        )
        vacancy = discovery.normalize(seed, greenhouse_jobs("Halifax, NS")["jobs"][0])
        self.assertEqual("NS", vacancy["structured_location"]["region"])
        manual = discovery.read_seed(
            {"adapter": "greenhouse", "board": "acme", "company": "Acme Limited"}
        )
        self.assertIsNone(
            discovery.normalize(manual, greenhouse_jobs("Halifax, NS")["jobs"][0])[
                "structured_location"
            ]
        )


if __name__ == "__main__":
    unittest.main()
