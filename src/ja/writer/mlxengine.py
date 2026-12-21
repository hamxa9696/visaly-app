"""Local model inside Rizale's own process, on Apple's MLX (Apple Silicon only).

Why not Ollama for this: running in-process gives direct control of every next-word choice.
- The shared instructions are read once: the cache keeps the longest common start of the
  prompt and only the new part of each request is processed.
- Cliché words can be made impossible (logit bias) instead of rejected afterwards.
- A sentence can be started by code (an opening the model completes).
- Each sentence comes back with its average log-probability, for best-of-N scoring.
- Memory is freed the moment the engine is closed; nothing lingers in a separate server.

Ollama stays the fallback on machines without Apple Silicon.
"""

import contextlib
import gc
import json
import os
import re
import urllib.request

DEFAULT_MODEL = "mlx-community/Qwen3-4B-4bit"
MIN_FREE_PERCENT = 25  # refuse to load below this; the model needs about 2.5 GB
# Qwen3's own recommendation for non-thinking mode
QWEN_SAMPLING = {"temp": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0.0}
PRESENCE_PENALTY = 1.0
BOOST = 0.6  # log-odds lift for words from the facts and the ad (about 1.8x as likely)
SOFTEN = 4.0  # log-odds push-down for filler words (about 55x less likely, still possible)

_engine = None


def free_percent():
    """macOS's 'System-wide memory free percentage' (Windows: available memory), or None when
    it cannot be read."""
    from .. import desktop  # noqa: PLC0415

    return desktop.free_percent(timeout=20)


def _unload_ollama():
    """One model in memory at a time: free anything Ollama still holds before MLX loads."""
    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
    with contextlib.suppress(Exception):
        with urllib.request.urlopen(f"{host}/api/ps", timeout=5) as response:
            loaded = [m["name"] for m in json.load(response).get("models", [])]
        for name in loaded:
            request = urllib.request.Request(
                f"{host}/api/generate",
                json.dumps({"model": name, "keep_alive": 0}).encode(),
                {"Content-Type": "application/json"},
            )
            urllib.request.urlopen(request, timeout=30).read()


class Engine:
    def __init__(self, model=DEFAULT_MODEL):
        from mlx_lm import load
        from mlx_lm.models.cache import make_prompt_cache

        _unload_ollama()
        free = free_percent()
        if free is not None and free < MIN_FREE_PERCENT:
            raise RuntimeError(
                f"only {free}% memory free; close some apps (need {MIN_FREE_PERCENT}%)"
            )
        self.name = model
        self.model, self.tokenizer = load(model)
        self.cache = make_prompt_cache(self.model)
        self.tokens = []  # what the cache currently holds
        self.banned_ids = {}
        self._digit_mask = None

    def ban(self, words):
        """Token ids that can never be chosen: single-token words only (banning the first
        piece of a longer word would ban unrelated words too)."""
        ids = {}
        for word in words:
            for form in (word, " " + word, word.capitalize(), " " + word.capitalize()):
                pieces = self.tokenizer.encode(form, add_special_tokens=False)
                if len(pieces) == 1:
                    ids[pieces[0]] = -1e9
        self.banned_ids = ids

    def _no_number_first(self):
        """A logits processor that bans, for the first word only, tokens that start with a
        digit or bracket: after a code-written opening ('At Northwind Tech, ') small models
        like to continue with a date ('2023-present'), which breaks the sentence."""
        import mlx.core as mx

        if self._digit_mask is None:
            vocab = self.tokenizer.vocab_size if hasattr(self.tokenizer, "vocab_size") else None
            vocab = vocab or len(self.tokenizer.get_vocab())
            bad = [i for i in range(vocab)
                   if re.match(r"\s*[\d(\[]", self.tokenizer.decode([i]) or "")]
            mask = [0.0] * vocab
            for i in bad:
                mask[i] = -1e9
            self._digit_mask = mx.array(mask)
        state = {"first": True}

        def processor(tokens, logits):
            if state["first"]:
                state["first"] = False
                width = logits.shape[-1]
                bias = self._digit_mask[:width]
                if bias.shape[0] < width:
                    bias = mx.concatenate([bias, mx.zeros((width - bias.shape[0],))])
                return logits + bias
            return logits

        return processor

    def _single_ids(self, word):
        """Token ids that are this whole word (with and without a leading space, any case)."""
        ids = set()
        for form in {word, " " + word, word.capitalize(), " " + word.capitalize()}:
            pieces = self.tokenizer.encode(form, add_special_tokens=False)
            if len(pieces) == 1:
                ids.add(pieces[0])
        return ids

    def steering_bias(self, boost=(), soften=()):
        """The maths on the next-word choice, as additive log-odds: words from the candidate's
        facts and the ad get a small lift (specific beats generic), filler words a push down,
        banned words are impossible. Small values on purpose: a big lift becomes stuffing."""
        bias = {}
        for word in boost:
            for i in self._single_ids(word):
                bias[i] = BOOST
        for word in soften:
            for i in self._single_ids(word):
                bias[i] = -SOFTEN
        bias.update(self.banned_ids)  # banned always wins
        return bias

    def _blocker(self, phrases):
        """Live repetition blocking: when the last words written match the start of a phrase
        the letter already used (three words), the word that would complete it is not allowed.
        The finished-sentence check still runs; this just stops most repeats before they
        happen, so fewer tries are wasted."""
        rules = []
        for words in phrases:
            head = self.tokenizer.encode(" " + " ".join(words[:-1]), add_special_tokens=False)
            nxt = self.tokenizer.encode(" " + words[-1], add_special_tokens=False)
            if head and nxt:
                rules.append((head, nxt[0]))
        if not rules:
            return None
        longest = max(len(h) for h, _ in rules)

        def processor(tokens, logits):
            if tokens is None or tokens.size == 0:
                return logits
            tail = tokens[-longest:].tolist()
            ban = [n for h, n in rules if tail[-len(h):] == h]
            if ban:
                logits[..., ban] = -1e9
            return logits

        return processor

    def _prompt(self, system, user, opening=""):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        text = self.tokenizer.apply_chat_template(
            messages, add_generation_prompt=True, tokenize=False, enable_thinking=False
        )
        return self.tokenizer.encode(text + opening, add_special_tokens=False)

    def generate(
        self, system, user, *, opening="", max_tokens=90, stop_at_newline=True, seed=0,
        sampling=None, boost=(), soften=(), block=(),
    ):
        """-> (text, mean log-probability). `opening` is written by code; the model goes on."""
        import mlx.core as mx
        from mlx_lm import stream_generate
        from mlx_lm.models.cache import trim_prompt_cache
        from mlx_lm.sample_utils import make_logits_processors, make_sampler

        ids = self._prompt(system, user, opening)
        common = 0
        for a, b in zip(self.tokens, ids):
            if a != b:
                break
            common += 1
        common = min(common, len(ids) - 1)  # at least one new token must be processed
        held = self.cache[0].offset
        if held > common:
            trim_prompt_cache(self.cache, held - common)
        mx.random.seed(seed)
        s = {**QWEN_SAMPLING, **(sampling or {})}
        sampler = make_sampler(temp=s["temp"], top_p=s["top_p"], top_k=s["top_k"],
                               min_p=s["min_p"])
        bias = self.steering_bias(boost, soften) if (boost or soften) else self.banned_ids
        processors = make_logits_processors(
            logit_bias=bias or None, presence_penalty=PRESENCE_PENALTY
        )
        if opening:
            processors = [*processors, self._no_number_first()]
        blocker = self._blocker(block) if block else None
        if blocker:
            processors = [*processors, blocker]
        text, logprobs = "", []
        for step in stream_generate(
            self.model, self.tokenizer, mx.array(ids[common:]), max_tokens=max_tokens,
            sampler=sampler, logits_processors=processors, prompt_cache=self.cache,
        ):
            text += step.text
            logprobs.append(float(step.logprobs[step.token]))
            if stop_at_newline and "\n" in text:
                text = text.split("\n")[0]
                break
        # keep only the prompt in the cache: the next request shares its start, not this answer
        held = self.cache[0].offset
        if held > len(ids):
            trim_prompt_cache(self.cache, held - len(ids))
        self.tokens = ids
        mean = sum(logprobs) / len(logprobs) if logprobs else float("-inf")
        return opening + text, mean


def engine(model=DEFAULT_MODEL):
    """The loaded engine, loading it on first use (one at a time)."""
    global _engine
    if _engine is None or _engine.name != model:
        close()
        _engine = Engine(model)
    return _engine


def close():
    """Free the model's memory now."""
    global _engine
    if _engine is None:
        return
    _engine = None
    gc.collect()
    with contextlib.suppress(Exception):
        import mlx.core as mx

        mx.clear_cache()


def available():
    """MLX runs only on Apple Silicon Macs."""
    import platform

    if platform.system() != "Darwin" or platform.machine() != "arm64":
        return False
    with contextlib.suppress(Exception):
        import mlx.core  # noqa: F401
        import mlx_lm  # noqa: F401

        return True
    return False
