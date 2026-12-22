"""install.sh's Python step: a Python 3.11+ already there is used (a Mac's own python3 is often
3.9), Homebrew installs one on a Mac when there is none, and elsewhere the message says how."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXED_PLACES = ("/opt/homebrew/bin/python3 /usr/local/bin/python3 \\\n"
                "      /Library/Frameworks/Python.framework/Versions/3.1[1-9]/bin/python3")


@unittest.skipIf(sys.platform == "win32" or not shutil.which("bash"), "install.sh runs on a Mac or Linux")
class InstallPythonTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        script = (ROOT / "install.sh").read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertIn(FIXED_PLACES, script)
        # the Python step alone, looking only in this test's folder (not this computer's Pythons)
        part = script[:script.index("printf 'Using %s")].replace(FIXED_PLACES, "")
        (self.dir / ".git").mkdir()  # a cloned copy: the ZIP step (test_install_sh) is not this test's
        (self.dir / "part.sh").write_text(part + 'printf "Using Python: %s\\n" "$python_bin"\n', encoding="utf-8")
        self.tool("uname", 'echo "${FAKE_OS:-Darwin}"')
        self.tool("python3", "exit 1")  # too old
        self.tool("brew", f"echo brew \"$*\"; printf '#!/bin/sh\\nexit 0\\n' > '{self.bin}/python3.12'; "
                          f"chmod +x '{self.bin}/python3.12'")

    def tool(self, name, body):
        path = self.bin / name
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def run_part(self, **env):
        found = subprocess.run(["bash", str(self.dir / "part.sh")], stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=60,
                               env={"HOME": str(self.dir), "PATH": f"{self.bin}:/usr/bin:/bin", **env})
        return found.returncode, found.stdout + found.stderr

    def test_a_python_already_there_is_used(self):
        self.tool("python3.13", "exit 0")
        code, said = self.run_part()
        self.assertEqual(0, code, said)
        self.assertIn(f"Using Python: {self.bin}/python3.13", said)
        self.assertNotIn("brew install", said)

    def test_on_a_mac_with_none_homebrew_installs_one_and_it_is_used(self):
        code, said = self.run_part()
        self.assertEqual(0, code, said)
        self.assertIn("brew install python@3.12", said)
        self.assertIn(f"Using Python: {self.bin}/python3.12", said)

    def test_on_linux_with_none_it_says_how_and_installs_nothing(self):
        code, said = self.run_part(FAKE_OS="Linux")
        self.assertEqual(2, code)
        self.assertIn("sudo apt install python3.12", said)
        self.assertNotIn("brew install", said)

    def test_a_chosen_python_that_is_too_old_is_refused(self):
        code, said = self.run_part(JA_PYTHON=str(self.bin / "python3"))
        self.assertEqual(2, code)
        self.assertIn("is not Python 3.11 or later", said)


if __name__ == "__main__":
    unittest.main()
