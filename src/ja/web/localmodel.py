"""The writer on this computer (Qwen3 4B): free, private and slower, a backup when Codex and
Claude are signed out or at their plan limit.

An Apple Silicon Mac runs it with MLX inside Visaly's own Python; any other computer (Windows
above all) through Ollama, a free app the candidate installs once from ollama.com.

python -m ja.web.localmodel   gets it ready: installs MLX or downloads the model into Ollama.
"""

import json
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

MODEL_MLX = "mlx-community/Qwen3-4B-4bit"
MODEL_OLLAMA = "qwen3:4b"
DOWNLOAD = "https://ollama.com/download"


def apple_silicon():
    return platform.system() == "Darwin" and platform.machine() == "arm64"


def ollama_binary():
    found = shutil.which("ollama")
    if found:
        return found
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        path = local / "Programs/Ollama/ollama.exe"
        return str(path) if path.is_file() else None
    path = Path("/Applications/Ollama.app/Contents/Resources/ollama")
    return str(path) if path.is_file() else None


def _ollama_models(timeout=1.5):
    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
    try:
        with urllib.request.urlopen(f"{host}/api/tags", timeout=timeout) as reply:  # noqa: S310 - local
            return [m.get("name", "") for m in json.loads(reply.read()).get("models", [])]
    except (OSError, ValueError):
        return None


_known = {"at": 0.0, "value": None}
KEEP_SECONDS = 300  # finding out loads the engine (seconds): the pages ask on every visit


def status():
    """'ready', 'needs_model' (Ollama is there, the model is not), 'needs_app' (install Ollama
    from ollama.com first) or 'can_install' (an Apple Silicon Mac: one click). The answer is
    kept for five minutes, and found again after set-up."""
    system = (sys.platform, platform.machine())
    if (_known["value"] is None or _known.get("system") != system
            or time.monotonic() - _known["at"] > KEEP_SECONDS):
        _known.update(value=_status(), at=time.monotonic(), system=system)
    return dict(_known["value"])


def _status():
    if apple_silicon():
        from ..writer import mlxengine  # noqa: PLC0415

        return {"state": "ready" if mlxengine.available() else "can_install", "engine": "mlx"}
    models = _ollama_models()
    if models is not None and any(name.startswith(MODEL_OLLAMA) for name in models):
        return {"state": "ready", "engine": "ollama"}
    if models is not None or ollama_binary():
        return {"state": "needs_model", "engine": "ollama"}
    return {"state": "needs_app", "engine": "ollama", "download": DOWNLOAD}


def setup(say=print):
    """Get the local writer ready. Long (a 2-3 GB download), so it runs as a task."""
    _known["value"] = None  # found again once set up
    if apple_silicon():
        say("Installing the local writer (MLX)...")
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "mlx-lm"], check=True)
        say("Downloading the model (about 2.5 GB, once)...")
        subprocess.run([sys.executable, "-c", f"from mlx_lm import load; load({MODEL_MLX!r})"], check=True)
        return {"ready": True, "engine": "mlx"}
    binary = ollama_binary()
    if not binary:
        raise ValueError(f"Install Ollama first (free, from {DOWNLOAD}), open it once, then press Set up again.")
    say("Downloading the model into Ollama (about 2.5 GB, once)...")
    subprocess.run([binary, "pull", MODEL_OLLAMA], check=True)
    return {"ready": True, "engine": "ollama"}


if __name__ == "__main__":
    try:
        print(json.dumps(setup(lambda text: print(text, file=sys.stderr, flush=True))))
    except (ValueError, subprocess.CalledProcessError, OSError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)
