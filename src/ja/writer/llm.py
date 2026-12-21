"""One small client for any provider: local Ollama, Gemini, OpenAI or OpenRouter."""

import contextlib
import json
import os
import re
import time
import urllib.error
import urllib.request

from .. import keystore

LOCAL_MAX_TOKENS = 1000  # longest answer we ever need (a CV's bullets as JSON)
THINKING_MODELS = ("qwen3", "deepseek-r1", "gpt-oss", "magistral")
REASONING = os.environ.get("JA_REASONING", "medium")  # Gemini thinking: none|low|medium|high
OPENAI_COMPATIBLE = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}
KEY_ENV = {
    "gemini": "GEMINI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}
SLOT_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
    "additionalProperties": False,
}


def api_key(provider):
    """Environment variable first, then the item rolecraft-<provider> in the macOS Keychain
    (or Windows Credential Manager)."""
    value = os.environ.get(KEY_ENV[provider])
    if value:
        return value
    found = keystore.get(f"rolecraft-{provider}")
    if not found:
        command = keystore.store_command(f"rolecraft-{provider}") or f"export {KEY_ENV[provider]}=..."
        raise RuntimeError(f"No {provider} key. Store it once with: {command}")
    return found


def post(url, payload, headers, timeout=180):
    request = urllib.request.Request(
        url, json.dumps(payload).encode(), {"Content-Type": "application/json", **headers}
    )
    for wait in (0, 10, 30):  # rate limits (429) and brief outages: wait, then try again
        time.sleep(wait)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503) or wait == 30:
                raise


def complete(
    provider, model, system, user, *, temperature=0.5, seed=0, schema=None, max_tokens=None
):
    """Return the model's JSON object; `schema` defaults to one slot ({"text": ...})."""
    schema = schema or SLOT_SCHEMA
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    if provider == "mlx":  # in-process on Apple Silicon: ask for JSON, parse it leniently
        from . import mlxengine

        fields = ", ".join(schema.get("properties", {}))
        content, _score = mlxengine.engine(model).generate(
            system,
            f"{user}\n\nReply with one JSON object only, with the keys: {fields}.",
            max_tokens=max_tokens or LOCAL_MAX_TOKENS,
            stop_at_newline=False,
            seed=seed,
            sampling={"temp": temperature},
        )
        return parse_answer(content)
    if provider == "ollama":
        host = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
        only_this_model(host, model)
        data = post(
            f"{host}/api/chat",
            {
                "model": model,
                "messages": messages,
                "stream": False,
                "format": schema,  # constrained decoding: output must match the schema
                "keep_alive": "10m",  # stay in memory between calls, free it soon after
                # thinking models (Qwen 3 and similar) would reason at length before every
                # paragraph; the outline already did that thinking, so it is switched off
                **({"think": False} if model.startswith(THINKING_MODELS) else {}),
                "options": {
                    "temperature": temperature,
                    "seed": seed,
                    "num_ctx": 4096,
                    # always capped: a model looping inside a JSON answer would otherwise write
                    # until stopped, and every later call would queue behind it
                    "num_predict": max_tokens or LOCAL_MAX_TOKENS,
                    "repeat_penalty": 1.1,
                },
            },
            {},
        )
        content = data["message"]["content"]
    else:
        data = post(
            f"{OPENAI_COMPATIBLE[provider]}/chat/completions",
            {
                "model": model,
                "messages": messages,
                "temperature": temperature,
                **({"seed": seed} if provider == "openai" else {}),  # Gemini rejects seed
                **({"reasoning_effort": REASONING} if provider == "gemini" and REASONING else {}),
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "answer", "schema": schema, "strict": True},
                },
            },
            {"Authorization": f"Bearer {api_key(provider)}"},
        )
        content = data["choices"][0]["message"]["content"]
    return parse_answer(content)


LAST_SCORE = None  # mean log-probability of the last sentence (MLX only), for scoring


def sentence(
    provider, model, system, user, *, temperature=0.4, seed=0, max_tokens=90, opening="",
    steer=None,
):
    """One plain sentence, no JSON: the easiest possible task for a small model. It stops at
    the first line break, so it cannot ramble past the sentence it was asked for."""
    global LAST_SCORE
    if provider == "mlx":
        from . import mlxengine

        text, LAST_SCORE = mlxengine.engine(model).generate(
            system, user, opening=opening, seed=seed, max_tokens=max_tokens, **(steer or {})
        )
        return text
    if provider != "ollama":
        return complete(provider, model, system, user, temperature=temperature, seed=seed)["text"]
    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
    only_this_model(host, model)
    if model.startswith("qwen3"):
        # Ollama's qwen3:4b is the Thinking-2507 build: it reasons in its answer whatever the
        # switches say. A JSON format forces the answer itself (constrained decoding).
        answer = complete(provider, model, system, user, temperature=temperature, seed=seed,
                          max_tokens=max_tokens + 30)
        return str(answer.get("text", "")).replace("\n", " ").strip()
    data = post(
        f"{host}/api/chat",
        {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "keep_alive": "10m",
            **({"think": False} if model.startswith(THINKING_MODELS) else {}),
            "options": {
                "temperature": temperature,
                "seed": seed,
                "num_ctx": 4096,
                "num_predict": max_tokens,
                "repeat_penalty": 1.1,
                "stop": ["\n"],
            },
        },
        {},
    )
    return re.sub(r"(?s)<think>.*?</think>\s*", "", data["message"]["content"]).strip()


_SOLE = set()


def only_this_model(host, model):
    """One local model in memory at a time: unload any other before this one's first call.
    On a small machine (8 GB) two models at once push everything into swap."""
    if model in _SOLE:
        return
    with contextlib.suppress(Exception):
        with urllib.request.urlopen(f"{host}/api/ps", timeout=10) as response:
            loaded = [m["name"] for m in json.load(response).get("models", [])]
        for other in loaded:
            if other != model:
                post(f"{host}/api/generate", {"model": other, "keep_alive": 0}, {})
                wait_gone(host, other)
    _SOLE.clear()
    _SOLE.add(model)


def unload(provider, model):
    """Free a local model's memory (e.g. before the browser prints PDFs on a small machine)."""
    if provider == "mlx":
        from . import mlxengine

        mlxengine.close()
        return
    if provider != "ollama":
        return
    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
    with contextlib.suppress(Exception):  # freeing memory is best effort
        post(f"{host}/api/generate", {"model": model, "keep_alive": 0}, {})
        wait_gone(host, model)


def wait_gone(host, model, seconds=45):
    """An unload request returns at once, but the memory is freed a moment later. Loading the
    next model before that would briefly hold two (the 1%-free-memory crash on 8 GB)."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        with urllib.request.urlopen(f"{host}/api/ps", timeout=10) as response:
            if model not in [m["name"] for m in json.load(response).get("models", [])]:
                time.sleep(2)  # the runner process exits just after it leaves the list
                return
        time.sleep(1)


def parse_answer(content):
    """JSON from a model answer, tolerating wrappers some small models add around it:
    surrounding quotes ('{...}'), code fences (```json ... ```) or text before and after."""
    text = content.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    text = text.strip("'\"`").removeprefix("json").strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise json.JSONDecodeError("no JSON object in the answer", content, 0)
    return json.loads(text[start : end + 1])
