# Weak-model writer (proof of concept)

Goal: the weakest model can write a good CV profile and cover letter because all thinking is
done before it starts.

1. **Facts**: the confirmed profile (evidence records, each with its source).
2. **Story bank** (private, per candidate, `~/job-apply-data/candidates/<id>/writer/bank.yaml`):
   situation / action / result stories, value statements and motivation lines, each tagged with
   skills and role families. Load fails if a story uses a figure its evidence doesn't contain.
3. **Skills dictionary** (`skill/standards/writer/skills.yaml`): canonical skill → noun phrases.
4. **Job ad** read by code: company intro removed, needs ranked (multi-word phrases count
   double, generic words and tools ignored), one company fact.
5. **Plan** made by code: main story (quantified, right family), a second story covering
   different needs, value statement, motivation line.
6. **Slots** (`skill/standards/writer/letter-anglo.yaml`): opening, evidence, second, fit,
   plus the CV profile. Each prompt is ~300 tokens: goal, shape, the facts, one example.
   Ollama uses schema-constrained decoding; API providers use JSON-schema output.
7. **Checks** per draft: word range, no figures outside the facts, banned clichés, no
   visa/relocation or closing lines (code adds those), company named, no unknown names, no
   repetition. Best of 3 drafts; a rejected draft is retried with its errors.
8. **Fallback**: if no draft passes, a deterministic sentence is built from the same facts.

Run: `python -m ja.writer.cli --job J-... --provider ollama --model qwen2.5:1.5b`
(`--provider none` runs the fallback only; `gemini`/`openai`/`openrouter` read the key from the
environment or the Keychain item `rolecraft-<provider>`). Output and a draft-by-draft report go
to the candidate's private `writer/out/` folder.

## Knowledge base (any candidate)

`python -m ja.writer.build` turns a confirmed profile plus the candidate's documents into
`writer/kb.yaml` (private) and a review page `writer/kb-review.md`:

- **facts**: every confirmed evidence item, tagged by code with canonical skills, plus extra
  facts the build step found (each quoting its source file).
- **stories, values, motivation, inferences, gaps**: drafted once by a strong model
  (`compile_kb` task, top tier; in a Claude Code or Codex session the session answers it) and
  checked in code: every figure must be in the cited evidence, IDs must exist, skills must be
  canonical, motivation lines say whether they come from the candidate's own letters.
- **completeness**: per role family, against targets (3 quantified achievements, 4 stories,
  3 values, 3 motivation lines).

Everything starts unconfirmed. After the candidate approves the review page, `python -m ja.writer.build --confirm` marks it confirmed; the writer refuses an unconfirmed knowledge base and uses confirmed items only. A rebuild that changes nothing keeps the confirmation; any change needs a new one.
