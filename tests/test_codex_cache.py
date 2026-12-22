"""Codex's prompt cache stays on: the answer's shape is asked for in words, never with
--output-schema (which turns the cache off), and the shape is still checked."""
import json
import unittest
from pathlib import Path
from unittest import mock

from ja import hosts

SCHEMA = {"type": "object", "required": ["applications"], "properties": {"applications": {
    "type": "array", "items": {"type": "object", "required": ["job_id", "letter"], "properties": {
        "job_id": {"type": "string"}, "letter": {"type": "array", "items": {"type": "string"}},
        "first": {"type": "boolean"}}}}}}


def fake_codex(answer):
    seen = {}

    def run(args, **kwargs):
        seen["args"] = args
        seen["input"] = kwargs.get("input", "")
        Path(kwargs["cwd"], "answer.txt").write_text(json.dumps(answer), "utf-8")
        usage = {"type": "turn.completed", "usage": {"input_tokens": 9000,
                                                     "cached_input_tokens": 8192,
                                                     "output_tokens": 50}}
        return mock.Mock(returncode=0, stdout=json.dumps(usage), stderr="")
    return run, seen


class CodexCacheTests(unittest.TestCase):
    def call(self, answer):
        run, seen = fake_codex(answer)
        with mock.patch.object(hosts, "binary", return_value="/usr/bin/codex"), \
             mock.patch.object(hosts.subprocess, "run", side_effect=run):
            result = hosts.invoke_structured("codex", "standard", "SYSTEM", "PROMPT", SCHEMA)
        return result, seen

    def test_no_output_schema_option_and_the_shape_is_asked_in_words(self):
        (answer, usage), seen = self.call({"applications": [{"job_id": "j1", "letter": ["x"]}]})
        self.assertNotIn("--output-schema", seen["args"])
        whole = " ".join(map(str, seen["args"])) + seen["input"]
        self.assertIn('"required":["job_id","letter"]', whole)
        self.assertEqual(usage["cached"], 8192)
        self.assertEqual(answer["applications"][0]["job_id"], "j1")

    def test_an_answer_of_the_wrong_shape_is_refused(self):
        for wrong in ({"apps": []}, {"applications": [{"job_id": "j1"}]},
                      {"applications": [{"job_id": "j1", "letter": "one string"}]},
                      {"applications": [{"job_id": 3, "letter": []}]}):
            with self.subTest(wrong=wrong), self.assertRaises(hosts.HostError):
                self.call(wrong)

    def test_conforms(self):
        self.assertEqual(hosts.conforms({"applications": []}, SCHEMA), "")
        self.assertIn("first", hosts.conforms(
            {"applications": [{"job_id": "a", "letter": [], "first": "yes"}]}, SCHEMA))


    def test_a_field_of_several_types_such_as_text_or_empty_is_checked(self):
        # the ad reader's schema: "recipient" is text or null; a list of types crashed every read
        from ja.web import extract
        props = extract.SCHEMA["properties"]
        self.assertEqual(["string", "null"], props["recipient"]["type"])
        base = {k: ([] if v.get("type") == "array" else None if isinstance(v.get("type"), list)
                    else "" if v.get("type") == "string" else 0 if v.get("type") in ("integer", "number")
                    else False if v.get("type") == "boolean" else {}) for k, v in props.items()}
        self.assertEqual("", hosts.conforms({**base, "recipient": None}, extract.SCHEMA))
        self.assertEqual("", hosts.conforms({**base, "recipient": "Hiring team"}, extract.SCHEMA))
        self.assertIn("string or null", hosts.conforms({**base, "recipient": 3}, extract.SCHEMA))


if __name__ == "__main__":
    unittest.main()


class ClaudeEffortTests(unittest.TestCase):
    def args(self, settings):
        seen = {}

        def run(args, **kwargs):
            seen["args"] = args
            envelope = {"structured_output": {"applications": []},
                        "usage": {"input_tokens": 10, "output_tokens": 5}}
            return mock.Mock(returncode=0, stdout=json.dumps(envelope), stderr="")
        config = hosts.routing()
        config["hosts"]["claude"]["standard"] = settings
        with mock.patch.object(hosts, "binary", return_value="/usr/bin/claude"), \
             mock.patch.object(hosts.subprocess, "run", side_effect=run):
            hosts.invoke_structured("claude", "standard", "S", "P", SCHEMA, config=config)
        return seen["args"]

    def test_the_routing_effort_reaches_claude(self):
        args = self.args({"model": "sonnet", "effort": "low"})
        self.assertEqual(args[args.index("--effort") + 1], "low")

    def test_no_effort_means_claudes_own_default(self):
        self.assertNotIn("--effort", self.args({"model": "sonnet"}))


class ClaudeAnswersOnceTests(unittest.TestCase):
    def test_no_json_schema_option_and_the_shape_is_asked_in_words(self):
        seen = {}

        def run(args, **kwargs):
            seen["args"], seen["input"] = args, kwargs.get("input", "")
            envelope = {"result": '{"applications": [{"job_id": "j1", "letter": ["x"]}]}',
                        "usage": {"input_tokens": 10, "output_tokens": 5}}
            return mock.Mock(returncode=0, stdout=json.dumps(envelope), stderr="")
        with mock.patch.object(hosts, "binary", return_value="/usr/bin/claude"), \
             mock.patch.object(hosts.subprocess, "run", side_effect=run):
            answer, _ = hosts.invoke_structured("claude", "standard", "S", "P", SCHEMA)
        self.assertNotIn("--json-schema", seen["args"])
        self.assertIn("follows this JSON schema", " ".join(map(str, seen["args"])) + seen["input"])
        self.assertEqual(answer["applications"][0]["job_id"], "j1")

    def test_a_wrong_shape_from_claude_is_refused(self):
        def run(args, **kwargs):
            envelope = {"result": '{"applications": [{"letter": ["x"]}]}', "usage": {}}
            return mock.Mock(returncode=0, stdout=json.dumps(envelope), stderr="")
        with mock.patch.object(hosts, "binary", return_value="/usr/bin/claude"), \
             mock.patch.object(hosts.subprocess, "run", side_effect=run), \
             self.assertRaises(hosts.HostError):
            hosts.invoke_structured("claude", "standard", "S", "P", SCHEMA)
