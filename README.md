# paper-pipeline

Reviews your paper the way a tough referee would, and drafts papers from your notes and experiment log. Python 3.9+, no packages to install. It calls the `claude` command, so it runs on your existing Claude Code sign-in and counts toward that plan's usage.

## Review a paper

```bash
python3 -m paperpipe review paper/main.tex --pdf paper/main.pdf --venue workshop-short --out out/v1
```

Read `out/v1/review.md`. It opens with ready or not ready, then what to fix first. `review.json` holds everything, with the same fields as the mentor review this was modelled on.

- `--venue`: a file in `venues/` (`workshop-short`, `aaai-main`, `iclr-main`). It sets the bar, so pick the right one.
- `--evidence notes.md log.txt`: checks the paper against your own logs. This is the most useful option. Always use it if you can.
- 11 model calls. If it stops, run the same command again and finished stages are reused.

## Fix and check again

```bash
python3 -m paperpipe review paper/main.tex --previous out/v1/review.json --out out/v2
```

Each earlier problem comes back as fixed, partly fixed or open. "Fixed" needs a quote from the paper as proof. Repeat until nothing is blocking. `--previous` also accepts your mentor's JSON.

## Draft a paper

```bash
python3 -m paperpipe draft --idea idea.md --log experiment_log.md --venue workshop-short --out out/draft
```

`idea.md` says what you did and why. `experiment_log.md` holds every result, one per line, with its run and step. You get `paper.tex`, `references.bib` and `TODO.md`. Read `TODO.md` first: it opens with the facts missing from your log. Adding those facts helps more than extra rounds. The draft is a starting point to rewrite in your own words. arXiv and many venues ask you to report significant AI use.

## Quick checks, no model

```bash
python3 -m paperpipe check paper/main.tex
```

## How a review works

1. **Program checks.** Abstract length, broken references, citations with no entry, missing figures, leftover AI or TODO text.
2. **Five readers, each working alone.** An arXiv moderator who sees only the front of the paper, an experimentalist, an auditor who traces numbers, a field expert with web search who also looks up every reference, and an outsider with ten minutes.
3. **Merge, then the author's advocate** tries to refute each finding. The advocate can lower a severity, never raise it. Findings whose quote is not in the paper are thrown out.
4. **Three separate scores**, then a chair writes the closing parts.

## How a draft works

Outline, related work, sections, then review and revise in a loop. Every number must be in your log and come with the log line it was taken from. A revision is kept only if it adds no unsupported number or citation and does not leave the paper with more serious problems.

## Limits

- **The score is for comparing your own drafts.** It is not a prediction. For an accept probability, review 40+ papers with known decisions and run `python3 -m paperpipe calibrate scores.csv --venue iclr-main`.
- **The arXiv screen is an imitation** built from arXiv's public pages. arXiv does not publish its full rules.
- The AAAI norms come from the mentor's review, not from measurement. `python3 -m paperpipe norms folder/` measures a folder of accepted PDFs.
- It cannot see figures, only captions and text.
- The three scores come from one model reading the same findings, so they often agree. A narrow range does not mean the score is certain.
- What it says about other papers comes from web search. Open the paper before you act on it.
- AI reviewers are weak at judging novelty and importance. Ask a person for that.

## Without the claude command

`--backend manual` writes each prompt to a file. Paste it into any chat model, save the reply beside it, and run again.

## Tests

```bash
python3 -m unittest tests.test_pipeline
```

Where each design choice came from: [docs/design.md](docs/design.md).
