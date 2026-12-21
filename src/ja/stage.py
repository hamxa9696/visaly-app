"""What a send is doing right now, in plain words, for the Application desk.

The dashboard starts each send as its own process and names a file in VISALY_STAGE_FILE;
the send writes its current step there. Without that variable nothing is written.
"""

import os


def say(text):
    path = os.environ.get("VISALY_STAGE_FILE")
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(str(text)[:160])
    except OSError:
        pass
