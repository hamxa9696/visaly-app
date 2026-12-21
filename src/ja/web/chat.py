"""One assistant answer from the local model, as a short child process (memory freed on exit)."""

import json
import sys

from ..writer import mlxengine

SYSTEM = (
    "You are Visaly, a calm, practical assistant for one job seeker applying for "
    "visa-compatible roles abroad. Answer in at most 5 short sentences. Never invent facts "
    "about the user's experience, applications or employers; if you don't know, say what "
    "the app can do instead (search jobs, prepare documents, apply in the built-in browser, "
    "track replies)."
)


def main():
    request = json.loads(sys.stdin.read())
    engine = mlxengine.engine(mlxengine.DEFAULT_MODEL)
    text, _ = engine.generate(
        SYSTEM, f"What the app knows now: {request['context']}\n\nUser: {request['message']}",
        max_tokens=220, stop_at_newline=False,
    )
    mlxengine.close()
    print(json.dumps({"text": text.strip()}))


if __name__ == "__main__":
    main()
