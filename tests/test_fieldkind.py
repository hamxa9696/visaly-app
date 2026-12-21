"""What a field asks for, from the hints browsers autofill by (autocomplete, name, id)."""

import unittest

from ja import fieldkind


class FieldKindTests(unittest.TestCase):
    def test_autocomplete_tokens(self):
        for auto, want in (("given-name", "first_name"), ("section-a family-name", "last_name"),
                           ("work email", "email"), ("mobile tel", "phone"), ("off", None),
                           ("additional-name", None), ("", None)):
            with self.subTest(auto=auto):
                self.assertEqual(want, fieldkind.from_autocomplete(auto))

    def test_coded_names_in_several_languages(self):
        for code, want in (("applicantFirstName", "first_name"), ("fname", "first_name"),
                           ("vorname", "first_name"), ("achternaam", "last_name"),
                           ("candidate_surname", "last_name"), ("courriel", "email"),
                           ("mobile_number", "phone"), ("phone_country_code", None),
                           ("phoneExtension", None), ("linkedinUrl", "linkedin"),
                           ("wohnort", "location"), ("referred_by", None), ("q_17", None)):
            with self.subTest(code=code):
                self.assertEqual(want, fieldkind.from_code(code))

    def test_only_one_line_boxes_and_only_weak_labels(self):
        self.assertEqual("phone", fieldkind.kind({"type": "tel", "code": "x"}))
        self.assertIsNone(fieldkind.kind({"type": "select", "auto": "given-name"}))
        self.assertTrue(fieldkind.weak({"named": True}, "applicant first name"))
        self.assertTrue(fieldkind.weak({}, "field 3"))
        self.assertFalse(fieldkind.weak({}, "emergency contact number"))

    def test_the_resolver_uses_it_when_the_label_says_nothing(self):
        from types import SimpleNamespace
        from unittest import mock

        from ja import screening

        facts = SimpleNamespace(folder=None, profile={"name": "Alex Rivera", "contact": []},
                                job={"country": "GB"}, get=lambda k, d=None: None,
                                contact=lambda pattern: None)
        fields = [{"label": "Field 3", "type": "text", "auto": "given-name"},
                  {"label": "q_9", "type": "text", "code": "q_9 lastName", "named": True},
                  {"label": "Name of your referee", "type": "text", "auto": "given-name"}]
        with mock.patch.object(screening, "load_bank", return_value={}):
            answers, report = screening.resolve(fields, facts)
        self.assertEqual({"Field 3": "Alex", "q_9": "Rivera"}, answers)
        self.assertEqual(2, report["rules"])


if __name__ == "__main__":
    unittest.main()
