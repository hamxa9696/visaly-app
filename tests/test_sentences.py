import unittest

from ja.writer import sentences


class SentenceTests(unittest.TestCase):
    def test_crystals_keep_figures_and_ranges(self):
        found = sentences.crystals("Closed more than $2M on cycles of one week to two months in 2021.")
        self.assertIn("more than $2M", found)
        self.assertIn("one week to two months", found)
        self.assertNotIn("2021", found)

    def test_clean_keeps_abbreviations(self):
        raw = 'Sentence: "I have led delivery at Northwind Labs Inc. since 2022. Extra text."'
        self.assertEqual(
            sentences.clean(raw), "I have led delivery at Northwind Labs Inc. since 2022."
        )

    def test_fallback_sentences_read_as_first_person(self):
        self.assertEqual(sentences._sentence("Closed 12 deals"), "I closed 12 deals.")
        self.assertEqual(
            sentences._result("Won the client's trust"), "That won the client's trust."
        )
        self.assertEqual(sentences._result("The team shipped early"), "The team shipped early.")


if __name__ == "__main__":
    unittest.main()
