# paper-pipeline

Reviews your paper the way a tough referee would, and drafts papers from your notes and experiment log. Python 3.9+, no packages to install. It calls the `claude` command, so it runs on your existing Claude Code sign-in and counts toward that plan's usage.

## Review a paper

```bash
python3 -m paperpipe review paper/main.tex --pdf paper/main.pdf --venue workshop-short --out out/v57
```

You get `out/v57/review.md` to read and `review.json` with the same fields as the review this was modelled on: strengths, weaknesses by severity, missing experiment, format audit, venue fit, scores, and what would move it to accept.

- `--venue` is a file in `venues/`: `workshop-short`, `aaai-main` or `iclr-main`. This changes the bar the paper is judged against, so set it correctly.
- `--evidence notes.md log.txt` checks the paper's claims against your own logs and notes.
- About 14 model calls. If it stops halfway, run the same command again and finished stages are reused.

## Compare two reviews

```bash
python3 -m paperpipe compare out/v56/review.json out/v57/review.json --paper paper/main.tex --out out/compare
```

## Draft a paper

```bash
python3 -m paperpipe draft --idea idea.md --log experiment_log.md --venue workshop-short --out out/draft
```

`idea.md` says what you did and why. `experiment_log.md` holds every result you want used. You get `paper.tex`, `references.bib` and `TODO.md`. Read `TODO.md` first. Treat the draft as a starting point and rewrite it in your own words. Many venues also ask you to disclose AI use, so check the call.

## How the review works

1. **Claims ledger.** Lists each claim with its evidence.
2. **Seven separate passes.** Evidence, statistics, rival explanations, method, internal consistency, novelty (with web search), presentation.
3. **Merge.** Joins findings with the same root cause.
4. **Refute.** A defender tries to knock down each finding. It can lower a severity but not raise it. A program throws out any finding whose quote is not in the paper.
5. **Score three times** and take the median, with the spread shown.
6. **Closing parts.** Missing experiment, format audit, fixes in order of value.

Page, table and figure counts come from code, not the model.

## How drafting works

Outline, related work (web), sections, then review and revise. A revision is kept only if the score does not drop and it adds no new number missing from your log, no unknown citation and no new fatal finding.

## What it does not do

- **No accept probability by default.** Your mentor's tool was tested on 64 papers with known decisions. This one has not been. To get a probability, review 40+ papers with known outcomes, put `avg_score,accepted` in a CSV and run `python3 -m paperpipe calibrate scores.csv --venue iclr-main`.
- **The AAAI norms are copied from your mentor's review**, not measured. `python3 -m paperpipe norms folder/` measures a folder of accepted PDFs.
- It cannot see figures, only their captions and the text.
- AI reviewers can be swayed by wording alone, so do not chase the score. Fix the findings.

## Without the claude command

`--backend manual` writes each prompt to a file. Paste it into any chat model, save the reply beside it, and run again.

## Tests

```bash
python3 -m unittest tests.test_pipeline
```

Where each design choice came from: [docs/design.md](docs/design.md).
