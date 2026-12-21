"""python -m ja.writer_check [--json]

What the installer (and an agent installing Visaly) prints at the end: whether Codex and Claude
are installed and signed in on this computer, and the exact next step when one is not.
Exit 0 when at least one writer is ready, 3 when none is.
"""

import json
import sys

from . import hosts

WIN = sys.platform == "win32"
INSTALL = {
    "claude": "irm https://claude.ai/install.ps1 | iex" if WIN else "curl -fsSL https://claude.ai/install.sh | bash",
    "codex": "npm install -g @openai/codex  (needs Node.js: winget install -e --id OpenJS.NodeJS.LTS)"
    if WIN else "brew install codex  (or: npm install -g @openai/codex)",
}
SIGN_IN = {"claude": "claude   then type /login", "codex": "codex login"}


def report():
    status = hosts.writer_status()
    lines, ready = [], []
    for name in hosts.HOSTS:
        item = status[name]
        label = "Claude" if name == "claude" else "Codex"
        if not item["found"]:
            lines.append(f"  {label}: not installed. To install:  {INSTALL[name]}")
        elif item["signed_in"] is False:
            run = f'"{item["path"]}"' if item["bundled"] else SIGN_IN[name]
            lines.append(f"  {label}: installed, not signed in. Sign in once:  {run}")
        else:
            ready.append(name)
            lines.append(f"  {label}: ready ({item['path']})")
    return status, ready, lines


def main():
    status, ready, lines = report()
    if "--json" in sys.argv:
        print(json.dumps({"ready": ready, "writers": status}))
    else:
        print("Writers (Visaly writes with your own Codex or Claude plan):")
        print("\n".join(lines))
        if not ready:
            print("  None is ready yet. Install one of them, sign in once, then open Visaly:"
                  " its Writer step checks again and shows the same steps.")
    return 0 if ready else 3


if __name__ == "__main__":
    sys.exit(main())
