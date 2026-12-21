import tempfile
import sys
import unittest
from pathlib import Path

from ja import policy


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="rolecraft-policy-")
        self.addCleanup(self.directory.cleanup)
        self.folder = Path(self.directory.name)

    def test_default_is_review_mode(self):
        self.assertFalse(policy.auto_submit_enabled(self.folder))
        self.assertEqual(policy.load(self.folder)["submission"]["mode"], "review")

    def test_auto_requires_consent_and_records_it(self):
        with self.assertRaisesRegex(ValueError, "consent"):
            policy.set_submission(self.folder, "auto")
        self.assertFalse(policy.auto_submit_enabled(self.folder))
        saved = policy.set_submission(self.folder, "auto", consent=True)
        self.assertTrue(policy.auto_submit_enabled(self.folder))
        self.assertEqual(saved["submission"]["consent_text"], policy.CONSENT_TEXT)
        if sys.platform != "win32":  # Windows has no owner-only file modes
            self.assertEqual(policy.policy_path(self.folder).stat().st_mode & 0o077, 0)

    def test_switching_back_to_review_revokes_auto(self):
        policy.set_submission(self.folder, "auto", consent=True)
        policy.set_submission(self.folder, "review")
        self.assertFalse(policy.auto_submit_enabled(self.folder))

    def test_unknown_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            policy.set_submission(self.folder, "always", consent=True)
