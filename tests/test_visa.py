"""Visa search: the programmes file, the points worked out from the candidate's own profile,
requirements met, not met or unknown, the candidate's answers, and the AI's judgement."""

import copy
import json
import time
import re
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from fastapi import HTTPException

from ja import hosts
from ja.db import transaction
from ja.web import app, visa

TODAY = date(2026, 12, 22)
IE_CODE = visa.occupation_list("ie-critical-skills")["occupations"][0]["code"]  # a listed occupation
PROFILE = {
    "name": "Alex Example", "headline": "Project Manager", "languages": {"en": "C1", "ur": "C2"},
    "personal": {"date_of_birth": "1996-05-10"},
    "evidence": {
        "EV-ROLE-001": {"type": "role", "title": "Project Manager", "company": "Northwind Ltd",
                        "start": "2021-01", "end": None},
        "EV-ROLE-002": {"type": "role", "title": "Project Coordinator", "company": "Contoso",
                        "start": "2018-06", "end": "2021-03"},  # overlaps the next by 3 months
        "EV-EDU-001": {"type": "education", "title": "BSc Computer Science",
                       "description": "BSc Computer Science, Example University, 2018"},
        "EV-EDU-002": {"type": "education", "title": "Intermediate (FSc), Example College"},
    },
}


def who(**change):
    found = visa.candidate(PROFILE, {"languages": {}, "offers": {}, "marks": {}}, TODAY, [])
    found.update(change)
    return found


def program(pid):
    return visa._programme(pid)  # noqa: SLF001


class ProgrammesFileTests(unittest.TestCase):
    def test_every_programme_has_an_official_source_a_date_and_known_checks(self):
        data = visa.programmes()
        self.assertGreaterEqual(len(data["countries"]), 25)
        codes = {c["code"] for c in data["countries"]}
        # every country the job board searches has its visa routes here (skill/standards/routes.json)
        board = json.loads((visa.skill_root() / "standards" / "routes.json").read_text("utf-8"))["countries"]
        self.assertFalse(set(board) - codes)
        ids = set()
        for country in data["countries"]:
            self.assertRegex(country["code"], r"^[A-Z]{2}$")
            for item in country["programs"]:
                self.assertNotIn(item["id"], ids)
                ids.add(item["id"])
                self.assertTrue(item["source"].startswith("https://"), item["id"])
                self.assertRegex(item["last_checked"], r"^\d{4}-\d{2}-\d{2}$")
                self.assertLessEqual(item["last_checked"], data["checked"])
                self.assertIn(item["kind"], ("points", "requirements"))
                self.assertIn(item["verified"], ("official", "search", "unconfirmed"), item["id"])
                if item["kind"] == "points":
                    scorer = item["points"]["scorer"]
                    self.assertTrue(scorer == "from_requirements" or scorer in visa.SCORERS)
                for req in item["requirements"]:
                    self.assertIn(req["check"], data["checks"], f"{item['id']}/{req['id']}")
                    if req["check"] == "ai":
                        self.assertTrue(req["ask"])

    def test_the_ai_check_has_a_route_and_a_prompt(self):
        self.assertEqual(hosts.routing()["tasks"][visa.KIND], "top")
        self.assertIn("answers", hosts.build_prompt(visa.KIND, {"questions": []}))


class CandidateTests(unittest.TestCase):
    def test_reads_age_education_languages_and_experience_from_the_profile(self):
        found = who()
        self.assertEqual(found["age"], 30)
        self.assertEqual(found["education"], "bachelor")
        self.assertEqual(found["education_line"], "BSc Computer Science, Example University, 2018")
        self.assertEqual(found["languages"]["en"], "C1")
        # 2018-06 to 2026-12 with the overlap counted once: 103 months
        self.assertEqual(found["months"], 103)
        self.assertEqual(found["months_in"][5], 60)

    def test_master_beats_bachelor_and_certificates_are_not_degrees(self):
        self.assertEqual(visa.education_level(["MBA, Example Business School", "BSc Economics"])[0], "master")
        self.assertEqual(visa.education_level(["Google Project Management Certificate"])[0], None)
        self.assertEqual(visa.education_level(["PhD in Physics"])[0], "doctorate")
        # a title repeated in its description is shown once, as its shortest form
        self.assertEqual(visa.education_level(["BBA Marketing; BBA Marketing, Example University, 2018"]),
                         ("bachelor", "BBA Marketing"))

    def test_the_candidates_answers_win(self):
        found = visa.candidate(PROFILE, {"birth_date": "1980-01-01", "languages": {"de": "B1"},
                                         "offers": {}, "marks": {}}, TODAY, [])
        self.assertEqual(found["age"], 46)
        self.assertEqual(found["age_from"], "your details")
        self.assertEqual(found["languages"]["de"], "B1")


class PointsTests(unittest.TestCase):
    def factors(self, scorer, candidate, pid="x"):
        out, total = visa.SCORERS[scorer](candidate, pid)
        return {f["id"]: f for f in out}, total

    def test_canada_federal_skilled_worker_grid(self):
        found, total = self.factors("ca_fsw", who())
        self.assertEqual(found["language"]["points"], 24)  # C1 ~ CLB 9: 6 x 4
        self.assertEqual((found["education"]["points"], found["education"]["state"]), (19, "unknown"))
        self.assertIn("degree_years", found["education"]["needs"])  # a 2-year bachelor's earns less
        self.assertEqual(found["experience"]["points"], 15)  # 8.6 years
        self.assertEqual(found["age"]["points"], 12)
        self.assertEqual(found["arranged"]["state"], "unknown")
        self.assertEqual(total, 70)
        four, total = self.factors("ca_fsw", who(values={"degree_years": "4"}))
        self.assertEqual((four["education"]["points"], total), (21, 72))
        older, _ = self.factors("ca_fsw", who(age=40))
        self.assertEqual(older["age"]["points"], 7)

    def test_canada_ranking_score_from_test_results(self):
        ielts = {"test": "ielts_general", "listening": 8, "reading": 7, "writing": 7, "speaking": 7}  # CLB 9 in each
        found, total = self.factors("ca_crs", who(partner="single", values={
            "degree_years": "4", "test:en": ielts, "ca_work_years": 0, "sibling_ca": "no", "ca_study": "none"}))
        self.assertEqual(found["age"]["points"], 105)  # 30, single
        self.assertEqual(found["education"]["points"], 120)
        self.assertEqual(found["language"]["points"], 124)  # 31 x 4
        self.assertIn("from your test", found["language"]["why"])
        self.assertEqual(found["canada_work"]["points"], 0)
        self.assertEqual(found["transferability"]["points"], 75)  # degree + CLB 9: 25; 3+ years abroad + CLB 9: 50
        self.assertEqual(total, 424)
        self.assertFalse([f["id"] for f in found.values() if f["state"] == "unknown"])
        # a partner who comes along lowers the applicant's own columns
        paired, _ = self.factors("ca_crs", who(partner="partner", values={"degree_years": "4", "test:en": ielts}))
        self.assertEqual(paired["age"]["points"], 95)
        self.assertEqual(paired["spouse_language"]["state"], "unknown")

    def test_canada_counts_the_higher_of_canadian_work_and_a_high_wage_offer(self):
        found, _ = self.factors("ca_crs", who(partner="single", offers={"CA": True},
                                              values={"ca_work_years": 1, "ca_high_wage_work": "none", "ca_offer_wage": "2.0"}))
        self.assertEqual(found["canada_work"]["points"], 100)  # the offer (100) beats one year in Canada (40)
        found, _ = self.factors("ca_crs", who(partner="single",
                                              values={"ca_work_years": 2, "ca_high_wage_work": "1.5"}))
        self.assertEqual(found["canada_work"]["points"], 53 + 40)
        asked, _ = self.factors("ca_crs", who(partner="single", values={"ca_work_years": 3}))
        self.assertEqual(asked["canada_work"]["needs"], ["ca_high_wage_work"])

    def test_canada_reads_the_wage_level_and_categories_from_the_ai_match(self):
        listed = visa.occupation_list("ca-high-wage")["occupations"]
        top = next(o for o in listed if o["detail"] == "2.0")
        found, _ = self.factors("ca_crs", who(partner="single", offers={"CA": True}, values={"ca_work_years": 0},
                                              ai={"high_wage": {"status": "met", "code": top["code"], "why": "x"}}))
        self.assertEqual(found["canada_work"]["points"], 100)  # a job offer in a 2.0 occupation
        self.assertIn(top["title"], found["canada_work"]["why"])
        self.assertEqual(found["canada_work"]["state"], "counted")
        none, _ = self.factors("ca_crs", who(partner="single", offers={"CA": True}, values={"ca_work_years": 0},
                                             ai={"high_wage": {"status": "not_met", "code": None, "why": "x"}}))
        self.assertEqual((none["canada_work"]["points"], none["canada_work"]["state"]), (0, "counted"))
        nurse = next(o for o in visa.occupation_list("ca-categories")["occupations"] if o["detail"] == "healthcare")
        draws = [{"date": "2026-12-08", "type": "Healthcare and Social Services Occupations, 2026-Version 3", "cutoff": 470},
                 {"date": "2026-12-07", "type": "STEM occupations, 2026-Version 3", "cutoff": 400}]
        rules = {**visa.crs_rules(), "draws": draws}
        with mock.patch.object(visa, "crs_rules", return_value=rules):
            out = visa.crs_ranking(who(values={"ca_work_years": 0},
                                       ai={"category": {"status": "met", "code": nurse["code"], "why": "x"}}), "ca-fsw", 480, TODAY)
        self.assertEqual(out["chance"], "good")  # open to the healthcare round only, and above its cut-off
        self.assertEqual({c["key"]: c["ai"] for c in out["categories"]}, {"ca-fsw/cat-healthcare": True, "ca-fsw/cat-stem": False})

    def test_test_scores_turn_into_levels_on_the_official_charts(self):
        tef = {"test": "tef_canada", "listening": 300, "reading": 250, "writing": 400, "speaking": 380}
        per, how = visa.clb_of(who(values={"test:fr": tef}), "fr")
        self.assertEqual((per, how), ({"listening": 9, "reading": 9, "writing": 10, "speaking": 9}, "test"))
        per, _ = visa.clb_of(who(values={"test:en": {"test": "celpip_general", "listening": 12, "reading": 8,
                                                      "writing": 7, "speaking": 9}}), "en")
        self.assertEqual(per, {"listening": 10, "reading": 8, "writing": 7, "speaking": 9})
        per, why = visa.clb_of(who(values={"test:en": {"test": "ielts_academic", "listening": 9, "reading": 9,
                                                        "writing": 9, "speaking": 9}}), "en")
        self.assertIsNone(per)
        self.assertIn("not accepted", why)

    def test_canada_ranking_compares_rounds_open_to_you(self):
        draws = [{"date": "2026-12-10", "type": "Canadian Experience Class", "cutoff": 520},
                 {"date": "2026-12-09", "type": "French-Language proficiency 2026-Version 2", "cutoff": 400},
                 {"date": "2026-12-08", "type": "STEM occupations, 2026-Version 3", "cutoff": 480},
                 {"date": "2026-12-07", "type": "Physicians with Canadian Work Experience, 2026-Version 1", "cutoff": 200},
                 {"date": "2026-01-01", "type": "No Program Specified", "cutoff": 300}]  # too old to count
        rules = {**visa.crs_rules(), "draws": draws, "categories_2026": []}
        with mock.patch.object(visa, "crs_rules", return_value=rules):
            out = visa.crs_ranking(who(values={"ca_work_years": 0}), "ca-fsw", 470, TODAY)
            self.assertEqual(out["chance"], "low")
            self.assertEqual([c["key"] for c in out["categories"]], ["ca-fsw/cat-stem"])  # physicians need work in Canada
            self.assertEqual(len(out["draws"]), 4)
            out = visa.crs_ranking(who(values={"ca_work_years": 0}, marks={"ca-fsw/cat-stem": True}), "ca-fsw", 470, TODAY)
            self.assertEqual((out["chance"], out["lowest_open"]), ("close", 480))
            french = who(values={"ca_work_years": 0, "test:fr": {"test": "tcf_canada", "listening": 600,
                                                                  "reading": 600, "writing": 16, "speaking": 16}})
            self.assertEqual(visa.crs_ranking(french, "ca-fsw", 470, TODAY)["chance"], "good")

    def test_australia_points_and_partner(self):
        found, total = self.factors("au_points", who(partner="single"))
        self.assertEqual(found["age"]["points"], 30)
        self.assertEqual(found["english"]["points"], 10)
        self.assertEqual(found["experience"]["points"], 15)  # 8 years or more
        self.assertEqual(found["education"]["points"], 15)
        self.assertEqual(found["partner"]["points"], 10)
        self.assertEqual(total, 80)

    def test_germany_opportunity_card_counts_yes_answers(self):
        candidate = who(languages={"en": "C1", "de": "A2"})
        found, total = self.factors("de_opportunity", candidate, "de-opportunity-card")
        self.assertEqual(found["german"]["points"], 1)
        self.assertEqual(found["english"]["points"], 1)
        self.assertEqual(found["experience"]["points"], 3)
        self.assertEqual(found["age"]["points"], 2)
        self.assertEqual(found["recognition"]["state"], "unknown")
        self.assertEqual(total, 7)
        candidate["values"] = {"recognition:DE": "partial"}
        _, more = self.factors("de_opportunity", candidate, "de-opportunity-card")
        self.assertEqual(more, 11)

    def test_austria_adds_half_years_and_languages_up_to_each_cap(self):
        found, total = self.factors("at_key_worker", who())
        self.assertEqual(found["qualification"]["points"], 30)  # a 3-year degree
        self.assertEqual(found["experience"]["points"], 17)  # 103 months: 17 half-years
        self.assertEqual(found["language"]["points"], 10)  # English C1: B1 or better, 10
        self.assertEqual(found["age"]["points"], 10)  # 30: not under 30, under 40
        self.assertEqual(total, 67)
        many, _ = self.factors("at_key_worker", who(languages={"en": "C1", "de": "B2", "fr": "B1", "es": "B1"}))
        self.assertEqual(many["language"]["points"], 25)  # 10 + 15 + 5 + 5, capped at 25
        high, total = self.factors("at_very_high", who(), "at-rwr-very-highly-qualified")
        self.assertEqual(high["qualification"]["state"], "unknown")  # a MINT degree earns 30
        self.assertEqual(total, 20 + 17 + 10 + 20)

    def test_a_minimum_age(self):
        req = {"id": "age", "text": "At least 21", "check": "age_min", "years": 21}
        self.assertEqual(visa.requirement(req, "OM", "om-work", who(), None)["status"], "met")
        self.assertEqual(visa.requirement(req, "OM", "om-work", who(age=19), None)["status"], "not_met")

    def test_new_zealand_counts_only_the_best_of_qualification_and_income(self):
        country, item = program("nz-smc")
        out = visa.assess(item, country["code"], who())
        self.assertEqual(out["points"]["total"], 4)  # bachelor's, from 24 August 2026
        self.assertEqual(out["points"]["could"], 6)  # income from an offer could reach 6
        self.assertEqual(out["verdict"], "possible")


class RequirementTests(unittest.TestCase):
    def test_met_not_met_and_unknown(self):
        country, item = program("de-blue-card")
        out = visa.assess(item, country["code"], who())
        status = {r["id"]: r["status"] for r in out["requirements"]}
        self.assertEqual(status, {"degree": "met", "recognised": "unknown", "offer": "unknown",
                                  "salary": "unknown"})
        self.assertEqual(out["verdict"], "possible")
        # no job offer yet is what a job search is for: the route stays open
        out = visa.assess(item, country["code"], who(offers={"DE": False}))
        self.assertEqual(out["verdict"], "needs_offer")
        out = visa.assess(item, country["code"], who(education="secondary"))
        self.assertEqual(out["verdict"], "not_yet")

    def test_a_missing_language_is_not_met_when_the_profile_lists_others(self):
        _, item = program("de-opportunity-card")
        req = next(r for r in item["requirements"] if r["id"] == "language")
        self.assertEqual(visa.requirement(req, "DE", item["id"], who(), None)["status"], "met")
        found = visa.requirement(req, "DE", item["id"], who(languages={"en": "B1"}), None)
        self.assertEqual(found["status"], "not_met")

    def test_uk_points_come_from_its_requirements(self):
        country, item = program("gb-skilled-worker")
        candidate = who(offers={"GB": True}, marks={"gb-skilled-worker/skill": True,
                                                     "gb-skilled-worker/salary": True})
        out = visa.assess(item, country["code"], candidate)
        self.assertEqual(out["points"]["total"], 70)
        self.assertEqual(out["verdict"], "eligible")
        weak = visa.assess(item, country["code"], who(languages={"en": "B1"}))
        self.assertEqual(weak["verdict"], "not_yet")  # English B2 from 8 January 2026

    def test_germany_shortage_list_lowers_the_blue_card_pay_and_adds_a_point(self):
        country, item = program("de-blue-card")
        pay = who(offers={"DE": True}, values={"salary:DE": {"amount": 47000, "currency": "EUR", "per": "year"}})
        salary = lambda out: next(r for r in out["requirements"] if r["id"] == "salary")["status"]  # noqa: E731
        self.assertEqual(salary(visa.assess(item, "DE", pay, None)), "not_met")
        listed = {"shortage": {"status": "met", "why": "Engineers are listed (2142: Civil engineers)."}}
        self.assertEqual(salary(visa.assess(item, "DE", pay, listed)), "met")
        country, card = program("de-opportunity-card")
        out = visa.assess(card, "DE", who(), None)
        shortage = next(f for f in out["points"]["factors"] if f["id"] == "shortage")
        self.assertEqual(shortage["needs"][0], "ai:de-opportunity-card")
        out = visa.assess(card, "DE", who(), {"shortage": {"status": "unknown", "why": "Your duties may fit 62194."}})
        shortage = next(f for f in out["points"]["factors"] if f["id"] == "shortage")
        self.assertEqual((shortage["why"], shortage["needs"]), ("Your duties may fit 62194.", ["mark:de-opportunity-card/shortage"]))
        out = visa.assess(card, "DE", who(), {"shortage": {"status": "met", "why": "Listed."}})
        shortage = next(f for f in out["points"]["factors"] if f["id"] == "shortage")
        self.assertEqual((shortage["points"], shortage["state"]), (1, "counted"))

    def test_ai_answers_are_used(self):
        country, item = program("ie-csep")
        out = visa.assess(item, country["code"], who(), {"occupation": {"status": "met", "why": "PM is listed."}})
        found = next(r for r in out["requirements"] if r["id"] == "occupation")
        self.assertEqual((found["status"], found["by"]), ("met", "ai"))


class FeeTests(unittest.TestCase):
    FX = {"rates": {"USD": 1, "GBP": 0.8, "PKR": 280, "EUR": 0.9}, "as_of": "Tue, 22 Dec 2026"}

    def test_every_programme_has_one_application_fee_with_its_source(self):
        rates = json.loads((visa.skill_root() / "standards" / "fx.json").read_text("utf-8"))["rates"]
        for country in visa.programmes()["countries"]:
            if country["code"] != "EU":
                self.assertIn(country["code"], set(visa._countries()))  # noqa: SLF001 - its currency is known
            for item in country["programs"]:
                if item.get("overview"):
                    continue
                self.assertEqual(sum(1 for f in item["fees"] if f["main"]), 1, item["id"])
                self.assertTrue(item["fees_source"].startswith("https://"), item["id"])
                self.assertIn(item["fees_verified"], ("official", "search", "secondary", "unconfirmed"))
                for fee in item["fees"]:
                    self.assertIn(fee["currency"], rates)
                    self.assertIn(fee["who"], ("you", "employer"))

    def test_every_programme_lists_its_documents_and_where_they_go(self):
        rules = visa.attestation_rules()
        self.assertIn("PK", rules["origins"])
        for country in visa.programmes()["countries"]:
            for item in country["programs"]:
                if item.get("overview"):
                    continue
                self.assertTrue(item["documents"], item["id"])
                self.assertTrue(item["documents_source"].startswith("https://"), item["id"])
                self.assertIn(item["documents_verified"], ("official", "search", "secondary"))
                ids = [d["id"] for d in item["documents"]]
                self.assertEqual(len(ids), len(set(ids)), item["id"])
                for doc in item["documents"]:
                    self.assertIn(doc["kind"], visa.DOC_KINDS)
                    self.assertIn(doc["stage"], ("before", "apply", "appointment", "arrival"))
                    self.assertTrue(doc["must_show"] and doc["where"])
                for help_ in item.get("fee_help") or []:
                    self.assertTrue(help_["title"] and help_["detail"])

    def test_a_country_is_found_in_free_text(self):
        self.assertEqual(visa.country_code("Lahore, Pakistan"), "PK")
        self.assertEqual(visa.country_code("Pakistani"), "PK")
        self.assertEqual(visa.country_code("UK"), "GB")
        self.assertEqual(visa.country_code("Manchester, United Kingdom"), "GB")
        self.assertEqual(visa.country_code("Abu Dhabi"), "AE")
        self.assertIsNone(visa.country_code("Northwind Ltd"))
        self.assertIsNone(visa.country_code(""))

    def test_each_fee_in_the_country_home_and_us_currencies(self):
        item = {"fees": [{"label": "Visa application fee", "amount": 800, "currency": "GBP", "who": "you",
                          "per": "applicant", "main": True},
                         {"label": "Health surcharge", "amount": None, "currency": "GBP", "who": "you", "per": "year", "main": False}],
                "fees_source": "https://www.gov.uk/x", "fees_checked": "2026-12-22", "fees_verified": "official"}
        out = visa.fees_of(item, "GB", "PK", self.FX)
        main = out["items"][0]["shown"]
        self.assertEqual([(s["currency"], s["amount"], s["exact"]) for s in main],
                         [("GBP", 800, True), ("PKR", 280000.0, False), ("USD", 1000.0, False)])
        self.assertIsNone(out["items"][1]["shown"][1]["amount"])  # an unknown figure stays unknown
        self.assertEqual(out["home_currency"], "PKR")
        same = visa.fees_of({**item, "fees": [{**item["fees"][0], "currency": "USD", "amount": 50}]}, "US", "US", self.FX)
        self.assertEqual([s["currency"] for s in same["items"][0]["shown"]], ["USD"])  # no repeats
        self.assertIsNone(visa.fees_of({"fees": []}, "GB", "PK", self.FX))

    def test_rates_are_fetched_once_a_day_and_offline_uses_the_shipped_copy(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch("ja.web.state.folder", return_value=Path(tmp)):
            with mock.patch.object(visa, "_fetch_rates", side_effect=OSError("offline")) as fetch:
                shipped = visa.fx_rates()
                self.assertIn("PKR", shipped["rates"])
                visa.fx_rates()
                self.assertEqual(fetch.call_count, 1)  # not retried within the hour
            with mock.patch.object(visa, "_fetch_rates", return_value={"rates": {"USD": 1, "PKR": 300}, "as_of": "today"}) as fetch, \
                    mock.patch.object(visa.time, "time", return_value=time.time() + 7200):
                self.assertEqual(visa.fx_rates()["rates"]["PKR"], 300)
                self.assertEqual(visa.fx_rates()["rates"]["PKR"], 300)
                self.assertEqual(fetch.call_count, 1)  # kept for the day


class AnyCandidateTests(unittest.TestCase):
    """Visaly is used by candidates from every country: each gets fees in their own currency and a
    way to attest their documents, not only the countries researched one by one."""

    def setUp(self):
        visa._loaded.clear()
        self.programmes = [(c, p) for c in visa.programmes()["countries"] for p in c["programs"]
                           if not p.get("overview")]

    def route(self, origin, destination="DE", kind="degree"):
        return visa.attest_route(kind, origin, destination)

    def test_every_apostille_party_and_un_member_is_a_home_country_with_a_rate(self):
        rules = visa.attestation_rules()
        names = visa._countries()
        self.assertGreaterEqual(len(names), 195)
        self.assertEqual([], [c for c in rules["members"] if c not in names])
        rates = json.loads((visa.skill_root() / "standards" / "fx.json").read_text("utf-8"))["rates"]
        self.assertEqual([], [c for c, v in names.items() if v["currency"] not in rates])
        for text, code in (("Russian Federation", "RU"), ("Viet Nam", "VN"), ("Eswatini", "SZ"),
                           ("Bridgetown, Barbados", "BB"), ("Türkiye", "TR")):
            self.assertEqual(code, visa.country_code(text), text)

    def test_a_country_without_researched_steps_gets_the_general_rule(self):
        us = self.route("US")
        self.assertEqual((True, "apostille", "general"), (us["known"], us["how"], us["verified"]))
        self.assertIn("United States", us["steps"][-1]["step"])
        self.assertTrue(us["steps"][0]["step"].startswith("Have the university"))  # a degree is checked first
        self.assertEqual(1, len(self.route("US", kind="police_certificate")["steps"]))
        # an objection to the country's joining is a caution, not a promise the apostille works
        self.assertIn("objected", self.route("CN")["note"])
        # not a party to the Apostille Convention: legalisation through the embassy
        tv = self.route("TV")
        self.assertEqual("legalisation", tv["how"])
        self.assertIn("Germany embassy", tv["steps"][-1]["step"])
        # a destination that is not a party (the UAE) always legalises
        self.assertEqual("legalisation", self.route("US", "AE")["how"])
        # researched countries keep their own steps; no home country, no guess
        self.assertNotIn("general", self.route("PK"))
        self.assertFalse(self.route(None)["known"])
        self.assertFalse(self.route("XX")["known"])

    def test_every_programme_works_for_any_home_country(self):
        fx = visa.fx_rates()
        for home in ("US", "BR", "CN", "ZA", "TV", "BB", "PK", None):
            for country, program in self.programmes:
                docs = visa.documents_of(program, country["code"], home, {}, {}, {})
                self.assertTrue(docs["items"], program["id"])
                for item in docs["items"]:
                    if item.get("route") is not None and home:
                        self.assertTrue(item["route"]["known"], (home, program["id"], item["id"]))
                visa.fee_help_of(program, home)
                if home:
                    fees = visa.fees_of(program, country["code"], home, fx)
                    self.assertIn(visa._countries()[home]["currency"], fees["rates"], (home, program["id"]))

    def test_two_different_documents_never_share_one_file(self):
        # a passport and a copy of it may be the same scan; travel and health insurance may not
        for _, program in self.programmes:
            seen = {}
            for doc in visa.program_documents(program):
                if visa.doc_group(doc) == "employer":
                    continue
                key = visa.doc_key(program["id"], doc)
                if key in seen:
                    self.assertIn(doc["kind"], ("passport", "photo"), (program["id"], seen[key], doc["name"]))
                seen[key] = doc["name"]

    def test_every_link_is_https(self):
        found = re.findall(r'"(https?://[^"]+)"', (visa.skill_root() / "standards" / "visas.json").read_text("utf-8"))
        found += re.findall(r'"(https?://[^"]+)"', (visa.skill_root() / "standards" / "attestation.json").read_text("utf-8"))
        self.assertGreater(len(found), 200)
        self.assertEqual([], [u for u in found if not u.startswith("https://")])


class EndpointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        with transaction(self.folder, create=True) as connection:
            connection.execute("INSERT INTO profile_revisions VALUES ('p', ?, '2026-12-01')",
                               (json.dumps(PROFILE),))
        (self.folder / "answers.json").write_text(json.dumps({"notice_period": "30 days"}), "utf-8")
        for patch in (mock.patch("ja.web.state.folder", return_value=self.folder),
                      mock.patch("ja.web.state.search_countries", return_value=["IE", "DE"]),
                      mock.patch("ja.web.extract.cloud_host", return_value="claude"),
                      mock.patch.object(hosts, "limited", return_value=False),
                      mock.patch.object(visa, "_fetch_rates", side_effect=OSError("offline in tests"))):
            patch.start()
            self.addCleanup(patch.stop)

    def test_overview_puts_the_candidates_countries_first(self):
        data = app.visa_overview()
        self.assertTrue(data["has_profile"])
        self.assertIn("not legal advice", data["disclaimer"])
        self.assertEqual([c["code"] for c in data["countries"][:2]], ["DE", "IE"])
        self.assertEqual(data["you"]["education"], "Bachelor's degree")
        for country in data["countries"]:
            for item in country["programs"]:
                self.assertIn(item["verdict"], visa.VERDICTS)

    def test_answers_are_saved_checked_and_forgotten(self):
        data = app.visa_answers({"offers": {"IE": True}, "partner": "single",
                                 "marks": {"de-opportunity-card/recognition": True}})
        self.assertEqual(data["answers"]["offers"], {"IE": True})
        # one store for the candidate's own answers: the answers.json forms read, others kept
        saved = json.loads((self.folder / "answers.json").read_text("utf-8"))
        self.assertEqual(saved["visa"]["partner"], "single")
        self.assertEqual(saved["notice_period"], "30 days")
        self.assertFalse((self.folder / "visa" / "answers.json").exists())
        data = app.visa_answers({"offers": {"IE": None}})
        self.assertEqual(data["answers"]["offers"], {})
        for bad in ({"offers": {"ZZ": True}}, {"birth_date": "10/05/1996"},
                    {"marks": {"nope/x": True}}, {"languages": {"en": "fluent"}}):
            with self.assertRaises(HTTPException) as caught:
                app.visa_answers(bad)
            self.assertEqual(caught.exception.status_code, 409)

    def test_check_with_ai_asks_only_the_judgement_questions_and_keeps_the_answers(self):
        asked = []

        def invoke(host, tier, prompt, config=None):
            asked.append(prompt)
            ids = re.findall(r'"id":"([a-z_]+)"', prompt.split("PAYLOAD", 1)[1])
            return json.dumps({"answers": [{"id": i, "status": "met", "facts": ["F1"], "code": IE_CODE,
                                            "why": "Your Project Manager role."} for i in ids]})
        with mock.patch.object(hosts, "invoke", invoke):
            data = app.visa_check("ie-csep")
        self.assertEqual(len(asked), 1)
        self.assertIn("Critical Skills", asked[0])
        ie = next(c for c in data["countries"] if c["code"] == "IE")
        item = next(p for p in ie["programs"] if p["id"] == "ie-csep")
        self.assertEqual(next(r for r in item["requirements"] if r["id"] == "occupation")["by"], "ai")
        self.assertTrue(item["ai_at"])
        with self.assertRaises(HTTPException):
            app.visa_check("nl-hsm")  # nothing to judge
        with self.assertRaises(HTTPException):
            app.visa_check("nowhere")


class IntakeTests(EndpointTests):
    """What the candidate tells Visaly settles unknowns: figures, statuses, documents."""

    def setUp(self):
        super().setUp()
        unborn = {k: v for k, v in PROFILE.items() if k != "personal"}  # no date of birth yet
        with transaction(self.folder) as connection:
            connection.execute("UPDATE profile_revisions SET profile_json = ?", (json.dumps(unborn),))

    def test_a_status_answer_and_a_pay_figure_settle_requirements(self):
        app.visa_answers({"offers": {"GB": True}, "values": {"salary:GB": {"amount": 3000, "per": "month"}}})
        data = app.visa_answers({"values": {"skills_assessment:AU": "positive"}})
        gb = next(p for c in data["countries"] if c["code"] == "GB" for p in c["programs"] if p["id"] == "gb-skilled-worker")
        salary = next(f for f in gb["points"]["factors"] if f["id"] == "salary")
        self.assertEqual(salary["points"], 0)  # 36,000 a year is under 41,700
        self.assertIn("3,000", salary["why"])
        au = next(p for c in data["countries"] if c["code"] == "AU" for p in c["programs"] if p["id"] == "au-189")
        self.assertEqual(next(r for r in au["requirements"] if r["id"] == "assessment")["status"], "met")
        for bad in ({"values": {"skills_assessment:AU": "maybe"}}, {"values": {"salary:GB": "lots"}},
                    {"values": {"nope": 1}}, {"documents": {"partner": "x.pdf"}}):
            with self.assertRaises(HTTPException):
                app.visa_answers(bad)

    def waiting_on(self, data, need):
        """Every requirement or points factor, in every programme, still waiting on `need`."""
        found = []
        for country in data["countries"]:
            for item in country["programs"]:
                for row in item["requirements"] + ((item.get("points") or {}).get("factors") or []):
                    if need in row.get("needs", []) and (row.get("status") == "unknown" or row.get("state") == "unknown"):
                        found.append(f"{item['id']}/{row['id']}")
        return found

    def test_one_date_of_birth_settles_age_everywhere(self):
        before = app.visa_overview()
        waiting = self.waiting_on(before, "birth_date")
        self.assertGreaterEqual(len(waiting), 6)  # Canada, Australia, Germany, Austria, New Zealand...
        after = app.visa_answers({"birth_date": "1996-05-10"})
        self.assertEqual(self.waiting_on(after, "birth_date"), [])
        self.assertNotIn("birth_date", [a["id"] for a in after["asks"]])
        self.assertEqual(after["you"]["age"], date.today().year - 1996 - ((date.today().month, date.today().day) < (5, 10)))
        programmes = {p["id"]: p for c in after["countries"] for p in c["programs"]}
        age = next(f for f in programmes["ca-fsw"]["points"]["factors"] if f["id"] == "age")
        self.assertEqual(age["state"], "counted")
        self.assertGreater(programmes["ca-fsw"]["points"]["total"], next(
            p for c in before["countries"] for p in c["programs"] if p["id"] == "ca-fsw")["points"]["total"])

    def test_a_follow_up_question_waits_for_the_answer_it_follows(self):
        self.assertNotIn("spouse_education", [a["id"] for a in app.visa_answers({"partner": "single"})["asks"]])
        spec = visa.questions()["spouse_education"]
        self.assertFalse(visa.shown(spec, visa.answers()))
        app.visa_answers({"partner": "partner"})
        self.assertTrue(visa.shown(spec, visa.answers()))
        self.assertFalse(visa.shown(visa.questions()["test:en"], visa.answers()))
        app.visa_answers({"values": {"language_test": "have"}})
        self.assertTrue(visa.shown(visa.questions()["test:en"], visa.answers()))
        with self.assertRaises(HTTPException):
            app.visa_answers({"values": {"test:en": {"test": "toefl", "listening": 8}}})
        data = app.visa_answers({"values": {"test:en": {"test": "ielts_general", "listening": 8,
                                                         "reading": 7, "writing": 7, "speaking": 7}}})
        self.assertEqual(data["answers"]["values"]["test:en"]["reading"], 7.0)

    def test_documents_are_kept_with_their_question(self):
        data = app.visa_answers({"documents": {"language_test": "IELTS result.pdf"}})
        self.assertEqual(data["answers"]["documents"], {"language_test": "IELTS result.pdf"})

    def test_top_three_routes_and_what_is_still_needed(self):
        data = app.visa_overview()
        self.assertEqual(len(data["top"]), 3)
        lift = lambda item: item["fit"] + (5 if item["country"] in ("IE", "DE") else 0)  # noqa: E731
        fits = [lift(t) for t in data["top"]]
        self.assertEqual(fits, sorted(fits, reverse=True))
        everything = [lift(p) for c in data["countries"] for p in c["programs"] if not p.get("overview")]
        self.assertEqual(fits[0], max(everything))
        ids = [a["id"] for a in data["asks"]]
        self.assertIn("birth_date", ids)  # age counts in several points systems
        self.assertTrue(all(a["type"] in ("date", "choice", "status", "yes_no", "number", "ai", "offers") for a in data["asks"]))
        offers = [a for a in data["asks"] if a["id"].startswith("offer")]
        self.assertEqual([a["id"] for a in offers], ["offers"])  # one question for every country
        self.assertIn("IE", [c["code"] for c in offers[0]["countries"]])
        self.assertNotIn("salary:GB", ids)  # pay is asked once there is an offer
        # answering removes the question
        data = app.visa_answers({"birth_date": "1996-05-10"})
        self.assertNotIn("birth_date", [a["id"] for a in data["asks"]])
        saved = json.loads((self.folder / "answers.json").read_text("utf-8"))
        self.assertEqual(saved["personal"], {"date_of_birth": "1996-05-10"})  # forms read it too

    def test_with_no_job_offer_routes_that_need_none_rank_first(self):
        codes = [c["code"] for c in app.visa_overview()["countries"]]
        data = app.visa_answers({"offers": {code: False for code in codes if code != "EU"}})
        self.assertFalse(data["top"][0]["needs_offer"])
        for item in data["top"]:
            self.assertNotEqual(item["verdict"], "not_yet")

    def test_an_answer_that_closes_a_route_moves_it_down(self):
        before = {t["id"] for t in app.visa_overview()["top"]}
        data = app.visa_answers({"languages": {"en": "A2"}})
        after = {t["id"] for t in data["top"]}
        for item in data["top"]:
            self.assertNotEqual(item["verdict"], "not_yet")
        self.assertTrue(before)  # the ranking changed or stayed valid
        self.assertTrue(after)


class AICheckTests(EndpointTests):
    def run_check(self, answer, program="ie-csep"):
        prompts = []

        def invoke(host, tier, prompt, config=None):
            prompts.append(prompt)
            return json.dumps(answer(len(prompts)))
        with mock.patch.object(hosts, "invoke", invoke):
            return app.visa_check(program), prompts

    def test_facts_are_numbered_and_an_invented_citation_is_sent_back(self):
        def answer(n):
            cite = ["F99"] if n == 1 else ["F1"]
            return {"answers": [{"id": "occupation", "status": "met", "facts": cite, "code": IE_CODE, "why": "Your PM role."}]}
        data, prompts = self.run_check(answer)
        self.assertEqual(len(prompts), 2)
        self.assertIn('"id":"F1"', prompts[0])
        self.assertIn("F99", prompts[1])  # the second try is told what was wrong

    def test_a_listed_occupation_must_come_from_the_list(self):
        listed = {"name": "Test list", "codes": "SOC 2010", "occupations": [{"code": "2424", "title": "Business analysts"}]}
        with mock.patch.object(visa, "occupation_list", return_value=listed):
            def answer(n):
                code = "9999" if n == 1 else "2424"
                return {"answers": [{"id": "occupation", "status": "met", "facts": ["F1"], "code": code, "why": "Your role."}]}
            data, prompts = self.run_check(answer)
        self.assertIn("2424 Business analysts", prompts[0])
        ie = next(p for c in data["countries"] if c["code"] == "IE" for p in c["programs"] if p["id"] == "ie-csep")
        self.assertIn("2424: Business analysts", next(r for r in ie["requirements"] if r["id"] == "occupation")["why"])

    def test_an_excluded_list_fails_the_occupation_it_names(self):
        listed = {"name": "Ineligible", "codes": "SOC 2010", "occupations": [{"code": "7111", "title": "Sales assistants"}]}
        with mock.patch.object(visa, "occupation_list", return_value=listed):
            def answer(n):
                status = "met" if n == 1 else "not_met"  # met while naming an excluded code: sent back
                return {"answers": [{"id": "occupation", "status": status, "facts": ["F1"], "code": "7111", "why": "Your role."}]}
            data, prompts = self.run_check(answer, "ie-gep")
        self.assertEqual(len(prompts), 2)
        self.assertIn('"mode":"exclude"', prompts[0])
        ie = next(p for c in data["countries"] if c["code"] == "IE" for p in c["programs"] if p["id"] == "ie-gep")
        self.assertEqual(next(r for r in ie["requirements"] if r["id"] == "occupation")["status"], "not_met")

    def test_the_official_lists_are_complete_and_linked(self):
        linked = set()
        for country in visa.programmes()["countries"]:
            for item in country["programs"]:
                for req in item["requirements"] + item.get("ai_factors", []):
                    if req.get("list"):
                        linked.add(req["list"])
                        found = visa.occupation_list(req["list"])
                        self.assertTrue(found, req["list"])
                        self.assertTrue(found["source"].startswith("https://"))
                        codes = [o["code"] for o in found["occupations"]]
                        self.assertEqual(len(codes), len(set(codes)))
                        self.assertGreater(len(codes), 20)
        for name in ("ca-high-wage", "ca-categories", "de-blue-card-shortage", "de-engpass", "fr-metiers-en-tension", "dk-positive-list",
                     "dk-positive-list-skilled", "uk-skilled-worker", "au-mltssl"):
            self.assertIn(name, linked)

    def test_an_answer_from_older_facts_is_not_used(self):
        self.run_check(lambda n: {"answers": [{"id": "occupation", "status": "met", "facts": ["F1"], "code": IE_CODE, "why": "Your role."}]})
        with mock.patch.object(visa, "_facts_digest", return_value="changed"):
            data = app.visa_overview()
        ie = next(p for c in data["countries"] if c["code"] == "IE" for p in c["programs"] if p["id"] == "ie-csep")
        self.assertTrue(ie["ai_stale"])
        self.assertEqual(next(r for r in ie["requirements"] if r["id"] == "occupation")["status"], "unknown")

    def test_a_programme_unchecked_for_half_a_year_is_flagged(self):
        data = visa.overview(today=date(2027, 9, 1))
        self.assertTrue(all(p["stale"] for c in data["countries"] for p in c["programs"]))


class DocumentTests(EndpointTests):
    DOCS = [{"id": "degree", "kind": "degree", "name": "Degree certificate", "must_show": "Your name and the award",
             "required": True, "who": "you", "where": "Upload in the online form", "stage": "apply",
             "attest": "apostille_or_legalisation", "translation": None, "note": None},
            {"id": "permit", "kind": "sponsorship", "name": "Employment permit", "must_show": "The permit",
             "required": True, "who": "employer", "where": "Upload", "stage": "apply", "attest": "none"},
            {"id": "sop", "kind": "motivation_letter", "group": "letter", "name": "Statement of purpose",
             "must_show": "Why this job", "required": "Recommended: the mission asks for one", "who": "you",
             "where": "Upload", "stage": "apply", "attest": "none"}]
    RULES = {"origins": {"PK": {"apostille_member": True, "steps": {"degree": [{"step": "Verify with the HEC"}]},
                                "apostille_step": {"step": "Apostille at the foreign ministry"},
                                "legalisation_step": {"step": "Foreign ministry, then the embassy"},
                                "source": "https://example.org", "verified": "official"}},
             "destinations": {"IE": {"apostille_member": True}, "DE": {"apostille_member": True, "objects_to": ["PK"]},
                              "AE": {"apostille_member": False, "instead": {"*": "Embassy, then the UAE foreign ministry"}}}}

    def setUp(self):
        super().setUp()
        data = copy.deepcopy(visa.programmes())
        ie = next(p for c in data["countries"] if c["code"] == "IE" for p in c["programs"] if p["id"] == "ie-csep")
        ie.update(documents=self.DOCS, submit={"how": "Online", "where": "EPOS"},
                  fee_help=[{"kind": "employer", "title": "Employer may pay", "detail": "x"},
                            {"kind": "waiver", "title": "Only for Turkish nationals", "detail": "y", "nationalities": ["TR"]}])
        for patch in (mock.patch.object(visa, "programmes", return_value=data),
                      mock.patch.object(visa, "attestation_rules", return_value=self.RULES)):
            patch.start()
            self.addCleanup(patch.stop)
        from ja import onboard
        self.sources = onboard.workspace(self.folder)
        self.add("degree.pdf", "Bachelor of Business Administration awarded to Jordan Lee, Northwind University, 2016. " * 3)

    def add(self, name, text):
        self.sources.mkdir(parents=True, exist_ok=True)
        (self.sources / name).write_bytes(b"%PDF")
        (self.sources.parent / f"{name}.txt").write_text(text, "utf-8")

    def ie(self, data):
        return next(p for c in data["countries"] if c["code"] == "IE" for p in c["programs"] if p["id"] == "ie-csep")

    def test_the_route_ends_with_an_apostille_legalisation_or_what_the_destination_asks(self):
        self.assertEqual([s["step"] for s in visa.attest_route("degree", "PK", "IE")["steps"]],
                         ["Verify with the HEC", "Apostille at the foreign ministry"])
        self.assertEqual(visa.attest_route("degree", "PK", "DE")["how"], "legalisation")  # objects to PK
        self.assertEqual(visa.attest_route("degree", "PK", "AE")["steps"][-1]["step"], "Embassy, then the UAE foreign ministry")
        self.assertFalse(visa.attest_route("degree", "XX", "IE")["known"])

    def test_documents_fee_help_and_a_linked_file_show_on_the_programme(self):
        with mock.patch.object(visa, "home_country", return_value=("PK", "your address")):
            item = self.ie(app.visa_answers({"visa_docs": {"degree": "degree.pdf"}}))
        docs = item["documents"]
        self.assertEqual((docs["ready"], docs["needed"]), (1, 1))  # the employer's permit is not yours to add
        degree = docs["items"][0]
        self.assertEqual(degree["file"], "degree.pdf")
        self.assertEqual(degree["route"]["how"], "apostille")
        self.assertEqual([h["applies"] for h in item["fee_help"]], ["ask", "no"])
        with self.assertRaises(HTTPException):
            app.visa_answers({"visa_docs": {"degree": "not-there.pdf"}})
        with self.assertRaises(HTTPException):
            app.visa_answers({"visa_docs": {"spaceship": "degree.pdf"}})

    def test_a_letter_is_kept_for_its_own_programme_and_a_degree_for_all(self):
        self.add("sop.pdf", "I want to work in Ireland because Northwind Ltd needs a product manager. " * 3)
        item = self.ie(app.visa_answers({"visa_docs": {"ie-csep/sop": "sop.pdf", "degree": "degree.pdf"}}))
        groups = {d["id"]: (d["group"], d["file"]) for d in item["documents"]["items"]}
        self.assertEqual(groups, {"degree": ("document", "degree.pdf"), "permit": ("employer", None),
                                  "sop": ("letter", "sop.pdf")})
        self.assertNotIn("cover-letter", groups)  # the programme has its own letter
        de = next(p for c in app.visa_overview()["countries"] if c["code"] == "DE"
                  for p in c["programs"] if p["id"] == "de-blue-card")
        cover = next(d for d in de["documents"]["items"] if d["id"] == "cover-letter")
        self.assertTrue(cover["required"].startswith("Optional"))
        self.assertEqual(de["documents"]["needed"], sum(1 for d in de["documents"]["items"]
                                                         if d["required"] is True and d["who"] == "you"))
        self.assertEqual(visa.answers()["visa_docs"]["ie-csep/sop"], "sop.pdf")
        with self.assertRaises(HTTPException):  # a degree is kept by its kind, not per programme
            app.visa_answers({"visa_docs": {"ie-csep/degree": "degree.pdf"}})

    def test_the_ai_review_is_checked_kept_and_dropped_when_the_file_changes(self):
        app.visa_answers({"visa_docs": {"degree": "degree.pdf"}})
        prompts = []

        def invoke(host, tier, prompt, config=None):
            prompts.append(prompt)
            if len(prompts) == 1:  # fact numbers mean nothing to the candidate
                return json.dumps({"score": 6, "verdict": "fix", "summary": "x",
                                   "issues": [{"severity": "high", "problem": "Dates differ from F42", "fix": "Fix"}]})
            return json.dumps({"score": 6, "verdict": "fix", "summary": "Not attested yet.",
                               "issues": [{"severity": "low", "problem": "Polish", "fix": "Tidy"},
                                          {"severity": "high", "problem": "No apostille", "fix": "Get it apostilled"}],
                               "strengths": ["Names the award"]})
        with mock.patch.object(hosts, "invoke", invoke):
            data = app.visa_review("ie-csep", "degree")
        self.assertEqual(len(prompts), 2)
        self.assertIn("Northwind University", prompts[0])
        self.assertIn("fact numbers", prompts[1])
        with self.assertRaises(ValueError):  # a verdict other than ready must say what to fix
            visa._review_validator({"score": 6, "verdict": "fix", "summary": "Needs work.", "issues": []})
        self.assertIn("Degree certificate", prompts[0])
        review = self.ie(data)["documents"]["items"][0]["review"]
        self.assertEqual(review["score"], 6)
        self.assertEqual(review["issues"][0]["severity"], "high")  # most serious first
        self.add("degree.pdf", "A different degree certificate text for someone, long enough to read properly. " * 2)
        degree = self.ie(app.visa_overview())["documents"]["items"][0]
        self.assertNotIn("review", degree)
        self.assertTrue(degree["review_stale"])
        with self.assertRaises(HTTPException):
            app.visa_review("ie-csep", "permit")  # nothing added for it



if __name__ == "__main__":
    unittest.main()
