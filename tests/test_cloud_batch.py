"""Cloud writer: example memory, cache-friendly brief, several jobs per call, draft-and-fix.
Fake candidate and employers only."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ja.writer import cloud, lessons

PROFILE = {"name": "Alex Example", "evidence": {
    "R1": {"type": "role", "title": "Delivery Lead", "company": "Fakeco Ltd", "start": "2019-01",
           "framings": ["Delivery Manager"]},
}}
BANK = {
    "facts": [
        {"id": "F-ACH", "type": "achievement", "text": "Closed more than $3M in contract value."},
        {"id": "F-PRJ", "type": "project", "title": "Tasker",
         "description": "Tasker: a planning tool built with AI assistance."},
    ],
    "stories": [{"id": "S-ONE", "families": ["bd"], "situation": "A client was unhappy.",
                 "action": "rebuilt the plan", "result": "kept the account", "evidence": []}],
    "values": [{"text": "clear ownership of scope", "families": ["bd"]}],
    "motivation": [{"text": "I enjoy building tools.", "when": ["tools"]}],
    "inferences": [],
}


def row(job_id, company, angle, letter, rating=None, edit=None, output=True):
    return {"job_id": job_id, "rating": rating, "edit": edit,
            "input": {"job": {"title": "Role", "company": company}, "plan": {"angle": angle}},
            "output": {"letter": [letter], "cv_title_line": "T", "cv_profile": "P",
                       "cv_skills": ["S"], "cv_bullets": ["B"]} if output else None}


class ExampleMemoryTest(unittest.TestCase):
    def test_prefers_rated_or_edited_then_same_angle(self):
        rows = [row("J-1", "Acme", "sales", "plain same angle"),
                row("J-2", "Bolt", "delivery", "rated other angle", rating=5),
                row("J-3", "Cord", "sales", "edited", edit="Edited letter.\n\nSecond.")]
        got = lessons.pick_example(None, "letter", angle="sales", rows=rows)
        self.assertEqual(got["text"], "Edited letter.\n\nSecond.")  # edit beats model output
        rows[2]["edit"] = None
        got = lessons.pick_example(None, "letter", angle="sales", rows=rows)
        self.assertEqual(got["job_id"], "J-2")  # rated beats an unrated one of the same angle
        rows[1]["rating"] = None
        self.assertIn(lessons.pick_example(None, "letter", angle="sales", rows=rows)["job_id"],
                      {"J-1", "J-3"})

    def test_never_same_job_company_failed_or_poor(self):
        rows = [row("J-1", "Acme", "sales", "same job"),
                row("J-2", "ACME ", "sales", "same company"),
                row("J-3", "Bolt", "sales", "failed", output=False),
                row("J-4", "Cord", "sales", "poor", rating=2)]
        self.assertIsNone(lessons.pick_example(None, "letter", job_id="J-1", company="Acme",
                                               rows=rows))

    def test_cv_example_is_compact(self):
        text = lessons.example_text(row("J", "A", "s", "x")["output"], "cv")
        self.assertIn("Title line: T", text)
        self.assertIn("- B", text)

    def test_brief_example_from_lessons_then_benchmark(self):
        with tempfile.TemporaryDirectory() as root:
            bench = Path(root) / "writer" / "benchmark"
            bench.mkdir(parents=True)
            (bench / "a.md").write_text("Re: Sales Lead at Bolt\nDear team, sales")
            (bench / "cv-a.md").write_text("# NAME\n## SUMMARY\nsales\n## EDUCATION\nBA")
            angle = {"words": ["sales"]}
            self.assertEqual(cloud.example(root, "sales", angle, "cv", "Other"),
                             "# NAME\n## SUMMARY\nsales")  # education and the rest left out
            self.assertEqual(cloud.example(root, "sales", angle, "letter", "Other",
                                           company="Bolt"), "")  # same company
            lessons.save(root, row("J-9", "Cord", "sales", "From memory."))
            self.assertEqual(cloud.example(root, "sales", angle, "letter", "Other",
                                           company="Bolt"), "From memory.")


def item(job_id, company, folder="."):
    cv = {"target": "Delivery Manager", "requirements": ["scope"], "blocks": [
        {"type": "title_line", "text": "Delivery Lead"}, {"type": "bullet", "text": "Did X."}]}
    return {"folder": folder, "bank": BANK, "profile": PROFILE, "job_id": job_id,
            "job": {"title": "Delivery Manager", "company": company, "requirements": ["scope"]},
            "ad_text": f"{company} needs scope and delivery.", "cv": cv, "allowed": ["Scope"],
            "history": [], "banned": (), "measure": None,
            "context": {"map": {"rows": [], "gaps": []}, "details": [], "values": [],
                        "motivation": [], "experience": [], "company_fact": ""},
            "plan": {"angle": "project_delivery", "angle_label": "Delivery", "lead": "Lead.",
                     "positioning": "p", "openings": list(cloud.planner.OPENINGS),
                     "stories": [{"id": "S-ONE", "story": "x"}], "do_not_use": [], "gap": "",
                     "angle_words": ["delivery"], "all_projects": False}}


class BriefOrderTest(unittest.TestCase):
    def test_fixed_part_first_and_identical(self):
        with mock.patch.object(cloud, "matched", lambda _i: ["Lead with: [S-ONE]"]), \
                mock.patch.object(cloud, "examples_part", lambda items: ("", [["", ""]] * len(items))):
            one = cloud.brief([item("J-1", "Acme")])
            two = cloud.brief([item("J-2", "Bolt"), item("J-3", "Cord")],
                              reports={"J-3": ["too short"]})
        fixed = cloud.fixed_part(BANK, PROFILE)
        self.assertTrue(one.startswith(fixed) and two.startswith(fixed))
        self.assertIn("[S-ONE] A client was unhappy.", fixed)  # every story, with its tag
        self.assertNotIn("Acme", fixed)
        self.assertLess(two.index("job_id: J-2"), two.index("job_id: J-3"))
        self.assertLess(two.index("job_id: J-3"), two.index("too short"))  # repair report last

    def test_fixed_part_moves_to_system_text(self):
        prompt = cloud.fixed_part(BANK, PROFILE) + "\n\n=== JOB 1"
        system, rest = cloud.split(prompt, item("J-1", "Acme"))
        self.assertTrue(system.startswith(cloud.SYSTEM) and system.endswith(
            cloud.fixed_part(BANK, PROFILE)))
        self.assertEqual(rest, "=== JOB 1")
        self.assertEqual(f"{system}\n\n{rest}", f"{cloud.SYSTEM}\n\n{prompt}")  # Codex: same text

    def test_shared_example_written_once(self):
        with mock.patch.object(cloud, "example", lambda *a, **k: {"text": "Same example."}):
            text, tags = cloud.examples_part([item("J-1", "Acme"), item("J-2", "Bolt")])
        self.assertEqual(text.count("Same example."), 1)
        self.assertEqual(tags, [["E1", "E1"], ["E1", "E1"]])

    def test_tags_replace_known_facts(self):
        entries = cloud.stable_entries(BANK, PROFILE)
        tag_of = cloud.tagger(entries)
        self.assertEqual(tag_of("Closed more than $3M in contract value"), "F-ACH")
        self.assertIsNone(tag_of("Ran a marathon in under four hours"))


def good(job_id):
    return {"job_id": job_id, "letter": ["ok"], "cv_title_line": "t", "cv_profile": "p",
            "cv_skills": [], "cv_skills_first": False, "cv_bullets": []}


class BatchTest(unittest.TestCase):
    def run_batch(self, root, answers, drafts=None):
        prompts, calls = [], []

        def invoke(_host, _tier, _system, prompt, schema, timeout=None):
            prompts.append(prompt)
            self.assertIn("applications", schema["properties"])
            return answers.pop(0), {"input": 30000, "cached": 15000, "output": 3000,
                                    "reported": True}

        def check(answer, *, job, **_):
            bad = answer.get("letter") == ["bad"]
            return answer.get("letter", []), {"cv": job["company"]}, ["too short"] if bad else []

        items = [item("J-1", "Acme", root), item("J-2", "Bolt", root), item("J-3", "Cord", root)]
        with mock.patch.object(cloud.hosts, "invoke_structured", invoke), \
                mock.patch.object(cloud, "check", check), \
                mock.patch.object(cloud, "brief", lambda its, reports=None, drafts=None, previous=None:
                                  "|".join(i["job_id"] for i in its)), \
                mock.patch.object(cloud, "history_notes", lambda *a: []), \
                mock.patch.object(cloud, "facts", lambda *a: []), \
                mock.patch.object(cloud.tailor, "truth_source", lambda *a: ""):
            results = cloud.write_batch(items, host="codex", drafts=drafts, calls=calls)
        return results, prompts, calls

    def test_only_failing_jobs_repaired_and_usage_shared(self):
        with tempfile.TemporaryDirectory() as root:
            first = {"applications": [good("J-1"), {**good("J-2"), "letter": ["bad"]},
                                      good("J-3")]}
            results, prompts, calls = self.run_batch(root, [first, {"applications": [good("J-2")]}])
            self.assertEqual(prompts, ["J-1|J-2|J-3", "J-2"])
            self.assertEqual([c["input"] for c in calls], [30000, 30000])  # real usage per call
            self.assertEqual(results["J-1"]["usage"]["input"], 10000)  # a third of the call
            self.assertEqual(results["J-2"]["usage"]["input"], 40000)  # a third + all the repair
            self.assertEqual(results["J-2"]["usage"]["calls"], 2)
            saved = lessons.load(root)
            self.assertEqual(sorted(r["job_id"] for r in saved), ["J-1", "J-2", "J-3"])
            self.assertTrue(all(r["output"] for r in saved))

    def test_failing_twice_is_an_error_and_a_lesson(self):
        with tempfile.TemporaryDirectory() as root:
            bad = {"applications": [good("J-1"), good("J-2"), {**good("J-3"), "letter": ["bad"]}]}
            results, _p, _c = self.run_batch(
                root, [bad, {"applications": [{**good("J-3"), "letter": ["bad"]}]}])
            self.assertIn("error", results["J-3"])
            self.assertIsNone([r for r in lessons.load(root) if r["job_id"] == "J-3"][0]["output"])

    def test_answers_matched_by_order_when_ids_wrong(self):
        apps = cloud.by_job({"applications": [good("x"), good("y")]},
                            [item("J-1", "A"), item("J-2", "B")])
        self.assertEqual(sorted(apps), ["J-1", "J-2"])

    def test_draft_kept_next_to_fixed_answer(self):
        with tempfile.TemporaryDirectory() as root:
            draft = {"letter": ["local draft"]}
            self.run_batch(root, [{"applications": [good("J-1"), good("J-2"), good("J-3")]}],
                           drafts={"J-1": draft})
            saved = {r["job_id"]: r for r in lessons.load(root)}
            self.assertEqual(saved["J-1"]["draft"], draft)
            self.assertEqual(saved["J-1"]["output"]["letter"], ["ok"])
            self.assertNotIn("draft", saved["J-2"])


class DraftFirstTest(unittest.TestCase):
    def test_skipped_when_memory_short(self):
        from ja.web import tasks
        from ja.writer import llm

        log = []
        with mock.patch.object(tasks, "free_percent", lambda: 30), \
                mock.patch.object(tasks, "total_gb", lambda: 32), \
                mock.patch.object(llm, "complete") as complete:
            self.assertEqual(cloud.local_drafts([item("J-1", "Acme")], "m", log=log), {})
        complete.assert_not_called()
        self.assertIn("30%", log[0]["skipped"])

    def test_local_model_drafts_then_unloads(self):
        from ja.web import tasks
        from ja.writer import llm

        events = []

        def complete(provider, model, *_a, **_k):
            events.append(("complete", provider))
            return {"letter": ["draft"], "cv_profile": "p"}

        with mock.patch.object(tasks, "free_percent", lambda: 60), \
                mock.patch.object(tasks, "total_gb", lambda: 32), \
                mock.patch.object(llm, "complete", complete), \
                mock.patch.object(llm, "unload", lambda p, m: events.append(("unload", p))), \
                mock.patch.object(cloud, "brief", lambda its, *a, **k: "brief"):
            drafts = cloud.local_drafts([item("J-1", "Acme"), item("J-2", "Bolt")], "m")
        self.assertEqual(sorted(drafts), ["J-1", "J-2"])
        self.assertEqual(events, [("complete", "mlx"), ("complete", "mlx"), ("unload", "mlx")])

    def test_off_by_default_on_by_flag_or_policy(self):
        from ja.writer import cli

        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            self.assertFalse(cli.draft_first_enabled(root, False))
            self.assertTrue(cli.draft_first_enabled(root, True))
            (root / "policy.json").write_text('{"submission": {"mode": "review"}, '
                                              '"writer_draft_first": true}')
            self.assertTrue(cli.draft_first_enabled(root, False))


class NaturalQualityTest(unittest.TestCase):
    def test_aim_is_the_jobs_title_when_no_approved_title_fits(self):
        cv = {"target": "Project Manager", "requirements": ["experience managing key accounts",
                                                         "Proven experience in B2B sales"]}
        out = cloud.aimed(cv, {"title": "Customer Success Manager, Impact EMEA"})
        self.assertEqual(out["target"], "Customer Success Manager")
        self.assertEqual(out["requirements"], ["managing key accounts", "B2B sales"])
        kept = cloud.aimed({"target": "Account Executive", "requirements": []},
                           {"title": "Senior Enterprise Account Executive (f/m/d)"})
        self.assertEqual(kept["target"], "Account Executive")  # approved title still fits

    def test_true_ad_phrase_may_sit_in_skills(self):
        cv = {"requirements": ["volunteering", "quantum chemistry"], "blocks": []}
        bank = {**BANK, "facts": [*BANK["facts"], {"id": "F-V", "type": "volunteer",
                                                   "text": "Volunteer tutor at a youth club."}]}
        with mock.patch.object(cloud.tailor, "allowed_skill_labels", lambda *a: ["Scope"]):
            allowed = cloud.allowed_skills(cv, bank, PROFILE, {}, "")
        self.assertIn("volunteering", allowed)
        self.assertNotIn("quantum chemistry", allowed)

    def test_fact_wording_is_not_copying(self):
        truth = "Tasker: contributing to an enterprise AI solution that organises plans."
        earlier = [{"company": "Acme", "paragraphs": [
            "I also contribute to Tasker, an enterprise AI solution for planning teams."]}]
        again = ["Lately I also contribute to Tasker, an enterprise AI solution for planning."]
        self.assertEqual(cloud.history_problems(again, earlier, truth), [])
        own = ["My habit is to listen first and to write the plan down before anyone builds it."]
        earlier[0]["paragraphs"] = own
        self.assertTrue(cloud.history_problems(own, earlier, truth))

    def test_first_look_hint_names_honest_skill_phrases(self):
        cv = {"requirements": ["onboarding", "volunteering", "quantum chemistry"]}
        hint = cloud.first_look_hint(cv, ["Onboarding", "volunteering"])[0]
        self.assertIn("show 3 of the ad phrases", hint)
        self.assertIn("onboarding, volunteering", hint)
        self.assertNotIn("quantum", hint.split("true:")[1])

    def test_repair_carries_previous_answer_not_examples(self):
        with mock.patch.object(cloud, "matched", lambda _i: []), \
                mock.patch.object(cloud, "example", lambda *a, **k: {"text": "EXAMPLE TEXT"}):
            first = cloud.brief([item("J-1", "Acme")])
            repair = cloud.brief([item("J-1", "Acme")], reports={"J-1": ["too short"]},
                                 previous={"J-1": {"letter": ["My earlier paragraph."]}})
        self.assertIn("EXAMPLE TEXT", first)
        self.assertNotIn("EXAMPLE TEXT", repair)
        self.assertIn("My earlier paragraph.", repair)
        self.assertLess(repair.index("My earlier paragraph."), repair.index("too short"))


class PlanVarietyTest(unittest.TestCase):
    def test_opening_kinds_read_from_letters(self):
        from ja.writer import plan

        self.assertEqual(plan.opening_kind({"paragraphs": ["Why do plans fail? Often."]}),
                         "question")
        self.assertEqual(plan.opening_kind({"paragraphs": ["I started in teaching, then sales."]}),
                         "path")
        self.assertEqual(plan.opening_kind({"paragraphs": ["A client called at 2am."]}), "moment")
        self.assertEqual(plan.opening_kind({"opening": "path"}), "path")

    def test_opening_rotates(self):
        from ja.writer import plan

        asked = [{"paragraphs": ["Why? Because."]}] * 3
        self.assertNotEqual(plan.pick_opening(asked), "question")
        self.assertEqual(plan.pick_opening([]), "moment")
        self.assertEqual(plan.pick_opening([], mission=True), "path")
        self.assertNotEqual(plan.pick_opening([{"opening": "path"}], mission=True), "path")

    def test_mission_job_leads_with_teaching_story(self):
        from ja.writer import plan

        bank = {**BANK, "stories": [
            {"id": "S-SALE", "families": ["bd"], "situation": "A buyer hesitated.",
             "action": "priced the deal in stages", "result": "closed the contract"},
            {"id": "S-TEACH", "families": ["bd"], "situation": "Students lacked practical skills.",
             "action": "ran a fellowship for them", "result": "students presented to professors"},
        ]}
        ad = ("We help nonprofits and educators. Our beneficial deployments team brings AI to "
              "education and social impact organisations. Sales pipeline matters too.")
        with mock.patch.object(plan, "angles", lambda: {"sales": {
                "label": "Sales", "lead": "Lead with sales.", "words": ["sales", "pipeline"]}}):
            built = plan.build(None, bank, {"title": "Sales Lead", "company": "Acme"}, ad,
                               {"map": {"gaps": []}}, [])
        self.assertTrue(built["mission"])
        self.assertEqual(built["stories"][0]["id"], "S-TEACH")
        self.assertIn("work for a similar cause", built["lead"])  # theirs, if their facts show it

    def test_habits_must_span_employers(self):
        from ja.writer import plan

        line = "What draws me to this work is the people. "
        history = [{"company": c, "paragraphs": [line + f"Note {c}."], "stories": []}
                   for c in ("A", "B", "C", "D")]
        rerun = [{"company": "Z", "paragraphs": ["Your quantum widget platform is great."],
                  "stories": []}] * 4
        with mock.patch.object(plan, "angles", lambda: {"sales": {
                "label": "Sales", "lead": "L.", "words": ["sales"]}}):
            built = plan.build(None, BANK, {"title": "Sales", "company": "Q"}, "sales",
                               {"map": {"gaps": []}}, history + rerun)
        self.assertTrue(any("draws me to" in p for p in built["avoid_phrases"]))
        self.assertFalse(any("quantum" in p for p in built["avoid_phrases"]))

class SideBySideTests(unittest.TestCase):
    """A batch's employers are written in calls side by side; one employer's jobs share one."""

    def test_each_employer_gets_its_own_call_and_results_are_merged(self):
        import threading  # noqa: PLC0415

        jobs = [("J-1", "Acme"), ("J-2", "Bolt"), ("J-3", "acme "), ("J-4", "Cord")]
        items = [{"job_id": i, "job": {"company": c}} for i, c in jobs]
        seen, threads = [], set()
        together = threading.Barrier(3, timeout=10)  # passes only if all three calls run at once

        def batch(group, **_):
            seen.append(sorted(i["job_id"] for i in group))
            threads.add(threading.get_ident())
            together.wait()
            return {i["job_id"]: {"paragraphs": [i["job_id"]]} for i in group}
        with mock.patch.object(cloud, "write_batch", batch):
            results = cloud.write_side_by_side(items, host="codex", ways=4)
        self.assertEqual([["J-1", "J-3"], ["J-2"], ["J-4"]], sorted(seen))
        self.assertEqual(["J-1", "J-2", "J-3", "J-4"], sorted(results))
        self.assertEqual(3, len(threads))

    def test_one_way_is_the_single_call_as_before(self):
        items = [{"job_id": "J-1", "job": {"company": "Acme"}}, {"job_id": "J-2", "job": {"company": "Bolt"}}]
        with mock.patch.object(cloud, "write_batch", return_value={"J-1": {}, "J-2": {}}) as batch:
            cloud.write_side_by_side(items, host="codex", ways=1)
        batch.assert_called_once()

    def test_a_limit_in_one_call_reaches_the_caller(self):
        items = [{"job_id": "J-1", "job": {"company": "Acme"}}, {"job_id": "J-2", "job": {"company": "Bolt"}}]
        with mock.patch.object(cloud, "write_batch", side_effect=cloud.hosts.HostLimit("usage limit")), \
                self.assertRaises(cloud.hosts.HostLimit):
            cloud.write_side_by_side(items, host="codex", ways=2)


if __name__ == "__main__":
    unittest.main()
