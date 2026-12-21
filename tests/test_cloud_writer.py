import unittest
from unittest import mock

from ja.writer.cloud import MONEY, core_ad, drop_closings, example, pick_angle


class CloudWriterTest(unittest.TestCase):
    def test_closing_lines_removed(self):
        out = drop_closings(["I built this. I would welcome the chance to talk.",
                             "Thank you for your time."])
        self.assertEqual(out, ["I built this."])

    def test_money_figures_found(self):
        text = "Closed US$2M, then US$2M again and $1.5 million."
        amounts = [a.replace(" ", "").lower() for a in MONEY.findall(text)]
        self.assertEqual(amounts.count("us$2m"), 2)

    def test_boilerplate_cut(self):
        ad = "About the role. " * 80 + "\nThe annual compensation range is X."
        self.assertNotIn("compensation", core_ad(ad))

    def test_title_decides_angle(self):
        ad = "We use AI, LLMs, agents and APIs every day. " * 5
        self.assertEqual(pick_angle({"title": "Customer Success Manager"}, ad)[0],
                         "customer_success")
        self.assertEqual(pick_angle({"title": "Senior Project Manager"}, "")[0],
                         "project_delivery")
        self.assertEqual(pick_angle({"title": "Operations Lead"}, ad)[0], "ai_implementation")

    def test_example_never_from_same_job(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as root:
            bench = Path(root) / "writer" / "benchmark"
            bench.mkdir(parents=True)
            (bench / "a.md").write_text("Re: Sales Lead\nDear team, sales pipeline quota")
            (bench / "cv-a.md").write_text("CV A sales pipeline quota")
            (bench / "b.md").write_text("Re: Support Lead\nDear team")
            (bench / "cv-b.md").write_text("CV B")
            angle = {"words": ["sales"]}
            self.assertTrue(example(root, "sales", angle, "letter", "Sales Lead").startswith("Re: Support"))
            self.assertEqual(example(root, "sales", angle, "cv", "Sales Lead"), "CV B")

    def test_write_task_passes_writer(self):
        from ja.web import tasks

        seen = {}
        with mock.patch.object(tasks, "_child", lambda _id, args, _p: seen.setdefault("a", args)), \
                mock.patch.object(tasks.policy, "load", lambda _f: {"writer": "claude"}), \
                mock.patch.object(tasks.state, "folder", lambda: None):
            tasks._run({"id": "W-1", "kind": "write", "ref": "J-1",
                        "payload_json": '{"app_id": "APP-1"}'})
        self.assertIn("claude", seen["a"])


if __name__ == "__main__":
    unittest.main()
