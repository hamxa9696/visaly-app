# The letter writer: outline, bridges, checks

A small model (Gemini 3.5 Flash-Lite, medium reasoning) writes the letter. Everything that needs
judgement is decided before it is called: by a strong model once per candidate (bridge lines),
and by code once per job (the outline). The small model only turns the outline into prose.

## 1. Bridge lines (once per candidate, confirmed by them)

`python -m ja.writer.bridges` asks the top tier, for every confirmed story, what it **proves**
("This shows I can …") and what it **means** in each kind of role ("In a delivery role, I would
…"). Code checks them (no figures or names beyond the story, no clichés, lengths). They are
stored in `writer/bridges.yaml` with their own confirmation, tied to the knowledge base they were
built from, and shown on `writer/bridges-review.md`. `--confirm` records the candidate's yes.
Until then the writer goes without them (`--preview-bridges` uses them for a preview only;
previews are never added to the letter history).

## 2. The outline (code, per job)

| Part | What code puts in it |
|---|---|
| Hook | One or two names from this ad (teams, products, customer types), current title and start year |
| Proof ×2 | The ad's top needs (numbers removed), each with the best story and its bridge as "the point to land" |
| Initiative | One or two problem-solving stories not used as proof, preferring stories used for both families and not yet used in letters to this company |
| Transferable + honest | Money results not already cited; the one real gap (ad numbers removed; "N+ years" asks the candidate meets in this family are dropped; a need counts as a gap only if nothing in the knowledge base touches it) and the completed learning that bridges it |
| Value | The "means" bridge lines of the proof stories |
| Why | The company fact from the ad and the candidate's motivation |

The style file (`skill/standards/writer/letter-style.yaml`) holds the six moves, rules and a
**skeleton**: the shape of each paragraph, with no reusable sentences. There is no prose example,
so there is nothing to copy.

## 3. Checks

**Hard (a draft that fails is rewritten):** length, the company named, every figure, amount and
year claim in the facts (US$100K also matches 100,000), no invented names, no employer claims,
no apologies, no clichés, and **no ad name used as the candidate's experience**: a team, product
or method from the ad that is not in the facts may only appear as the employer's ("your Applied ML
team").

**Style (scored, never rejected):** among drafts that pass the hard checks, the one with the
fewest style problems wins; a clean one stops early. Style problems go back to the model as the
rewrite instruction.

1. No 6-word run shared with an earlier letter (the candidate's own fact wording aside).
2. No habit phrases: 4-word phrases in over a quarter of earlier letters, plus phrases banned by
   the weekly review.
3. Fresh openings: paragraph openers and the first sentence differ from the last 10 letters.
4. Story rotation: stories already used in letters to the same company are chosen last.
5. Rhythm: varied sentence length; at most two sentences in a row starting with the same word.
6. No checklist cadence: the same two-word sentence start repeated.
7. No phrase repeated within the letter.
8. Bridges rephrased, not pasted (8 words in a row).
9. Tailored: at least two names from this ad, one in the opening; never three in one sentence.
10. Every outline point covered.

Letters that are kept are stored in `writer/history/` (0600) for checks 1–4.

## 4. Weekly review

`python -m ja.writer.style_review` gives the top tier the last five letters and asks whether a
recruiter would notice a formula. The phrases it flags are kept only if they really occur in the
sample and are not the candidate's facts, then added to `writer/style-banned.yaml`.

## Commands

    python -m ja.writer.cli --job J-… [--preview-bridges] [--drafts 3] [--no-history] [--no-remember]
    python -m ja.writer.cli --job J-… --letter my-letter.md   # render a finished letter through the checks
