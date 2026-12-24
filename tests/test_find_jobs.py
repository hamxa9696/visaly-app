"""Find jobs (and the 24-hour search) runs every source, the wider ones included."""

import unittest
from unittest import mock

from urllib.error import HTTPError

from ja.web import daily, jobbank, sources, tasks


class FindJobsTests(unittest.TestCase):
    def test_the_wider_search_is_queued_with_the_daily_one(self):
        # without Workable and the boards of listed employers, a new install read one or two
        # employer boards and showed a few dozen jobs
        queued = self.queue(["CA", "NL", "IE"])
        kinds = [kind for kind, _, _ in queued]
        self.assertEqual(["daily", "workable", "eures", "boards", "jobbank", "jobbank"], kinds)
        boards = queued[kinds.index("boards")]
        self.assertEqual(40, boards[2]["limit"])
        self.assertIsNone(boards[2]["countries"])  # the candidate's own countries

    def queue(self, countries):
        queued = []
        with mock.patch.object(daily, "save"), \
                mock.patch.object(tasks.state, "search_countries", return_value=countries), \
                mock.patch.object(tasks, "_daily_running", return_value=None), \
                mock.patch.object(tasks, "add", side_effect=lambda kind, ref=None, payload=None:
                                  queued.append((kind, ref, payload)) or f"W-{kind}"):
            self.assertEqual("W-daily", tasks.find_jobs())
        return queued

    def test_canada_s_job_bank_is_read_only_for_someone_looking_in_canada(self):
        # a new person looking only in the UK had Canadian farm jobs read for ten minutes
        self.assertNotIn("jobbank", [kind for kind, _, _ in self.queue(["GB"])])

    def test_the_scheduled_search_waits_until_countries_are_chosen(self):
        # it started the moment a name was written, before set-up asked where to work, and
        # read a default list of countries the person never chose
        on = {"on": True, "last": None, "next": None}
        for chosen, due in (({"setup": {"wizard": True}}, False),
                            ({"targets": {"countries": ["GB"]}}, True),
                            ({"discovery": {"countries": ["NL"]}}, True),
                            ({"setup": {"skipped": True}}, True)):
            with mock.patch.object(daily, "settings", return_value=on), \
                    mock.patch.object(daily.policy, "load", return_value=chosen), \
                    mock.patch.object(daily.state, "folder", return_value="x"):
                self.assertEqual(due, daily.due(), chosen)

    def test_every_search_runs_beside_the_main_queue(self):
        # EURES ran in the main queue: reading a new person's CV on the Goals page waited behind
        # it for over 5 minutes, and so would writing and preparing applications
        for kind, _, _ in self.queue(["GB", "NL"]):
            self.assertIn(kind, tasks.SLOW_KINDS)

    def test_scotland_s_own_job_site_is_read_when_the_uk_is_chosen(self):
        self.assertEqual("s1jobs", self.queue(["GB", "IE"])[-1][0])


def eures_job(number, title="Project Manager", country="NL", english=True):
    job = {"id": f"J{number}", "title": "Projectleider", "description": "Dutch text",
           "locationMap": {country: [None]}, "employer": {"name": "Northwind Ltd"},
           "creationDate": 1797000000000, "euresFlag": True}
    if english:
        job["translations"] = {"en": {"title": title, "description": "Lead delivery projects."}}
    return job


class EuresTests(unittest.TestCase):
    """EURES, the EU's job portal: postings flagged as open to applicants from abroad."""

    def test_a_flagged_posting_for_the_candidate_is_kept_in_english(self):
        row = sources.eures_vacancy(eures_job(1), "NL")
        self.assertEqual("Project Manager", row["title"])
        self.assertEqual("Northwind Ltd", row["company"])
        self.assertEqual("eures-nl", row["board"])
        self.assertIn("welcomes applicants from other European countries", row["description"])
        self.assertTrue(row["apply_url"].startswith("https://europa.eu/eures/portal/jv-se/jv-details/J1"))
        self.assertEqual("2026-12-11", row["posted_at"])

    def test_an_ad_in_another_language_is_read_by_its_occupation_in_english(self):
        job = eures_job(4, english=False)
        job["jobCategoriesCodes"] = ["http://data.europa.eu/esco/occupation/x"]
        asked = []

        def get(url, body):
            asked.append(url)
            if url == sources.EURES_LABELS:
                return {"http://data.europa.eu/esco/occupation/x": "project manager"}
            return {"numberRecords": 1, "jvs": [job]}
        rows, _ = sources.eures_search("NL", get=get, wait=mock.Mock(), titles=())
        self.assertEqual(["Project manager (Projectleider)"], [row["title"] for row in rows])
        self.assertEqual([sources.EURES_API, sources.EURES_LABELS], asked)

    def test_then_the_newest_postings_with_the_candidates_titles_flagged_or_not(self):
        asked = []

        def get(url, body):
            asked.append(body)
            job = eures_job(len(asked))
            job["euresFlag"] = not body["keywords"]
            return {"numberRecords": 1, "jvs": [job]}
        rows, _ = sources.eures_search("NL", get=get, wait=mock.Mock(),
                                       titles=("project manager", "account manager"))
        self.assertEqual([[], [{"keyword": "project manager", "specificSearchCode": "TITLE"}],
                          [{"keyword": "account manager", "specificSearchCode": "TITLE"}]],
                         [body["keywords"] for body in asked])
        self.assertEqual([["WITH"], [], []], [body["euresFlagCodes"] for body in asked])
        self.assertEqual(3, len(rows))
        self.assertNotIn("welcomes applicants", rows[-1]["description"])

    def test_a_request_still_failing_is_skipped_and_the_rest_is_read(self):
        broken = HTTPError(sources.EURES_API, 500, "Server Error", None, None)

        def get(url, body):
            if body["keywords"] and body["keywords"][0]["keyword"] == "project manager":
                raise broken
            return {"numberRecords": 1, "jvs": [eures_job(len(body["keywords"]) + 1)]}
        rows, report = sources.eures_search("NL", get=get, wait=mock.Mock(),
                                            titles=("project manager", "account manager"))
        self.assertEqual(["project manager"], report["skipped"])
        self.assertNotIn("stopped", report)
        self.assertEqual(2, report["pages"])

    def test_other_titles_and_other_countries_are_left(self):
        self.assertIsNone(sources.eures_vacancy(eures_job(2, country="DE"), "NL"))
        with mock.patch.object(sources.tags, "collar_of", return_value=None):
            self.assertIsNone(sources.eures_vacancy(eures_job(3), "NL"))

    def test_pages_are_read_slowly_and_an_overloaded_answer_is_tried_once_more(self):
        asked, waits = [], []
        overloaded = HTTPError(sources.EURES_API, 502, "Bad Gateway", None, None)
        answers = [{"numberRecords": 60, "jvs": [eures_job(n) for n in range(50)]}, overloaded,
                   {"numberRecords": 60, "jvs": [eures_job(n) for n in range(50, 60)]}]

        def get(url, body):
            asked.append(body)
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        rows, report = sources.eures_search("NL", get=get, wait=waits.append, titles=())
        self.assertEqual(60, len(rows))
        self.assertEqual([1, 2, 2], [body["page"] for body in asked])
        self.assertEqual(["WITH"], asked[0]["euresFlagCodes"])
        self.assertEqual(["nl"], asked[0]["locationCodes"])
        self.assertEqual([10, 10], waits)  # robots.txt asks for ten seconds between requests
        self.assertEqual({"pages": 2, "seen": 60, "flagged": 60}, report)

    def test_a_refusal_stops_and_only_european_countries_are_searched(self):
        refused = HTTPError(sources.EURES_API, 429, "Too Many Requests", None, None)
        rows, report = sources.eures_search("NL", get=mock.Mock(side_effect=refused), wait=mock.Mock(),
                                            titles=())
        self.assertEqual([], rows)
        self.assertEqual("EURES answered HTTP 429", report["stopped"])
        searched = []
        with mock.patch.object(sources, "eures_search",
                               side_effect=lambda code, **kw: searched.append(code) or ([], {})), \
                mock.patch.object(sources, "store", return_value={"new": 0, "changed": 0, "unchanged": 0}):
            sources.eures_run(mock.MagicMock(), ["CA", "NL", "GB", "DE"], wait=mock.Mock())
        self.assertEqual(["NL", "DE"], searched)


class SearchCountriesTests(unittest.TestCase):
    def test_every_search_covers_the_candidates_goal_countries(self):
        from ja.web import state  # noqa: PLC0415

        goals = {"targets": {"countries": ["ie", "DE", "CH"]}}
        with mock.patch("ja.policy.load", return_value=goals):
            self.assertEqual(["IE", "DE", "CH"], state.search_countries("folder"))
        chosen = {"discovery": {"countries": ["AE", "DK"]}, **goals}  # Settings' own choice wins
        with mock.patch("ja.policy.load", return_value=chosen):
            self.assertEqual(["AE", "DK"], state.search_countries("folder"))
        with mock.patch("ja.policy.load", return_value={}), \
                mock.patch("ja.web.fresh.settings", return_value={"countries": ["CA", "NL"]}):
            self.assertEqual(["CA", "NL"], state.search_countries("folder"))


class JobBankSavesAsItReadsTests(unittest.TestCase):
    def test_each_posting_is_handed_over_the_moment_it_is_read(self):
        kept = []
        row = {"id": "1", "path": "jobposting", "title": "Clerk", "company": "Northwind",
               "location": "", "method": "", "lmia": "approved"}
        with mock.patch.object(jobbank, "search", return_value=[row]), \
                mock.patch.object(jobbank, "posting", return_value={"abroad": True}), \
                mock.patch.object(jobbank, "vacancy", side_effect=lambda r, d: {"id": r["id"]}):
            jobbank.collect(["ON"], pages=1, keep=kept.append, seen=set())
        self.assertEqual([{"id": "1"}], kept)


class JobBankRolesTests(unittest.TestCase):
    """Job Bank searched for the candidate's own kinds of role, LMIA or not, from employers that
    take applicants without a Canadian work permit."""

    ARTICLE = ('<article><a href="/jobsearch/jobposting/{id}?source=searchresults">'
               '<span class="noctitle"> {title} </span><li class="business">Northwind Ltd</li>'
               '<li class="location"><span>Location</span> Halifax (NS)</li>{badge}</article>')

    def test_the_search_asks_for_international_candidates_and_reads_no_lmia_into_a_posting(self):
        page = (self.ARTICLE.format(id="1", title="account manager", badge="") +
                self.ARTICLE.format(id="2", title="sales manager", badge="<span>LMIA requested</span>"))
        asked = []
        with mock.patch.object(jobbank, "_get", side_effect=lambda url, *a: asked.append(url) or page):
            rows = jobbank.search(None, 1, "account manager")
        self.assertIn("searchstring=account+manager", asked[0])
        self.assertIn("fglo=1", asked[0])
        self.assertNotIn("fsrc", asked[0])  # not only LMIA postings
        self.assertEqual([None, "requested"], [row["lmia"] for row in rows])

    def test_only_the_candidate_s_kinds_of_role_open_to_people_abroad_are_kept(self):
        rows = [{"id": n, "path": "jobposting", "title": title, "company": "Northwind Ltd",
                 "location": "", "method": "", "lmia": None}
                for n, title in (("1", "account executive"), ("2", "welder"), ("3", "sales representative"))]
        read = []

        def posting(job_id, path):
            read.append(job_id)
            return {"abroad": job_id == "1"}
        with mock.patch.object(jobbank, "search", return_value=rows), \
                mock.patch.object(jobbank, "posting", side_effect=posting), \
                mock.patch.object(jobbank, "vacancy", side_effect=lambda r, d: {"id": r["id"]}):
            kept = jobbank.collect_roles(["sales"], pages=1, seen=set())
        self.assertEqual([{"id": "1"}], kept)  # 3 takes only people already in Canada
        self.assertNotIn("2", read)  # another kind of role: never read

    def test_a_posting_open_to_people_abroad_is_a_visa_lead_and_an_lmia_stays_one(self):
        from ja.web import places  # noqa: PLC0415

        detail = {"description": "Manage client accounts across Atlantic Canada. " * 20,
                  "who": "other candidates, with or without a valid Canadian work permit",
                  "abroad": True, "city": "Halifax", "region": "NS", "until": None, "salary": ""}
        row = {"id": "51000001", "path": "jobposting", "title": "account manager",
               "company": "Northwind Ltd", "location": "Halifax (NS)", "method": "", "lmia": None}
        found = jobbank.vacancy(row, detail)
        self.assertEqual("jobbank_abroad", found["sponsorship"]["kind"])
        self.assertEqual("ad", places.route_of(found["sponsorship"], "CA")[1])
        # sent like any Job Bank posting: by email when the employer takes email
        self.assertEqual("https://www.jobbank.gc.ca/jobsearch/jobposting/51000001", found["apply_url"])
        lmia = jobbank.vacancy({**row, "lmia": "approved"}, detail)
        self.assertEqual("jobbank_lmia", lmia["sponsorship"]["kind"])

    def test_the_daily_search_also_searches_the_candidate_s_roles(self):
        queued = FindJobsTests.queue(FindJobsTests(), ["CA"])
        self.assertIn(("jobbank", "roles", {"roles": True, "pages": 2}), queued)


class KnownBoardsTests(unittest.TestCase):
    """Boards found on one computer ship with Visaly, so a new one searches them at once."""

    def test_shipped_boards_in_the_candidates_countries_are_searched(self):
        import json  # noqa: PLC0415
        import tempfile  # noqa: PLC0415
        from pathlib import Path  # noqa: PLC0415

        from ja import boards  # noqa: PLC0415

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "known.json"
            path.write_text(json.dumps([
                {"adapter": "greenhouse", "board": "northwind", "company": "Northwind", "country": "NL"},
                {"adapter": "lever", "board": "contoso", "company": "Contoso", "country": "CA"},
                {"adapter": "ashby", "board": "fabrikam", "company": "Fabrikam", "country": ""}]), "utf-8")
            self.assertEqual(["northwind", "fabrikam"],
                             [row["board"] for row in boards.known(["NL", "DE"], path=path)])
            with mock.patch.object(boards, "KNOWN", path):
                found = boards.seeds(["NL"])
        self.assertIn({"adapter": "greenhouse", "board": "northwind", "company": "Northwind",
                       "auto": True}, found)
        self.assertNotIn("contoso", [seed["board"] for seed in found])

    def test_the_list_shipped_with_visaly_reads(self):
        from ja import boards  # noqa: PLC0415

        self.assertIsInstance(boards.known(), list)


class BoardCatchUpTests(unittest.TestCase):
    def test_few_boards_known_means_more_employers_checked_per_search(self):
        from ja import boards  # noqa: PLC0415

        with mock.patch.object(boards, "seeds", return_value=[{}] * 3):
            self.assertEqual(120, tasks.board_checks(["NL"], 40))
            self.assertEqual(300, tasks.board_checks(["NL"], 300))
        with mock.patch.object(boards, "seeds", return_value=[{}] * 80):
            self.assertEqual(40, tasks.board_checks(["NL"], 40))  # a computer that caught up


class JobBankDroppedConnectionTests(unittest.TestCase):
    def test_a_dropped_page_is_tried_again_then_skipped_without_losing_the_rest(self):
        reset = ConnectionResetError(10054, "An existing connection was forcibly closed")
        calls = []

        def search(province, page):
            calls.append(province)
            if province == "NS":
                raise reset  # this province fails twice: skipped
            if province == "PE" and calls.count("PE") == 1:
                raise reset  # fails once: read on the second try
            return [{"id": province, "path": "jobposting", "title": "Clerk", "company": "Northwind",
                     "location": "", "method": "", "lmia": "approved"}]
        detail = {"abroad": True}
        with mock.patch.object(jobbank, "search", side_effect=search), \
                mock.patch.object(jobbank, "posting", return_value=detail), \
                mock.patch.object(jobbank, "vacancy", side_effect=lambda row, d: {"id": row["id"]}), \
                mock.patch.object(jobbank.time, "sleep"):
            rows = jobbank.collect(["NS", "PE", "ON"], pages=1)
        self.assertEqual(["PE", "ON"], [row["id"] for row in rows])
        self.assertEqual(["NS", "NS", "PE", "PE", "ON"], calls)


if __name__ == "__main__":
    unittest.main()
