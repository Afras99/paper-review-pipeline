# paper-review-pipeline

Reviews your paper the way a tough referee would, and drafts papers from your notes and experiment log. Python 3.9+, no Python packages to install. Reading PDFs needs `pdftotext` (Mac: `brew install poppler`). It calls the `claude` command, so it runs on your existing Claude Code sign-in and counts toward that plan's usage.

## Review a paper

```bash
python3 -m paperpipe review paper/main.tex --pdf paper/main.pdf --venue workshop-short --out out/v1
```

Read `out/v1/review.md`. It opens with ready or not ready, then what to fix first. `review.json` holds everything, in fixed fields. It also covers:

- **References:** each one looked up in Crossref, OpenAlex and arXiv, and the eight most important opened to see if they support the sentence.
- **Similar work:** who did the same method, setup or finding before, and what is still new here.
- **Reproduction:** hardware, time, software and data needed, and what the paper leaves out.

Options:

- `--venue`: a file in `venues/` (`workshop-short`, `aaai-main`, `iclr-main`). It sets the bar, so pick the right one.
- `--evidence notes.md log.txt`: checks the paper against your own logs. This is the most useful option. Always use it if you can.
- About 12 model calls. If it stops, run the same command again and finished stages are reused.

## Fix and check again

```bash
python3 -m paperpipe review paper/main.tex --previous out/v1/review.json --out out/v2
```

Each earlier problem comes back as fixed, partly fixed or open. "Fixed" needs a quote from the paper as proof. Repeat until nothing is blocking. `--previous` also accepts a review in another JSON format.

## Draft a paper

```bash
python3 -m paperpipe draft --idea idea.md --log experiment_log.md --venue workshop-short --out out/draft
```

`idea.md` says what you did and why. `experiment_log.md` holds every result, one per line, with its run and step. You get `paper.tex`, `references.bib` and `TODO.md`. Read `TODO.md` first: it opens with the facts missing from your log. Adding those facts helps more than extra rounds. The draft is a starting point to rewrite in your own words. arXiv and many venues ask you to report significant AI use.

## Quick checks, no model

```bash
python3 -m paperpipe check paper/main.tex
```

## The agents

Each agent is one prompt in `paperpipe/prompts/`. They never see each other's work until the merge.

| Step | Agent | Job |
|---|---|---|
| 1 | Program checks (no model) | Abstract length, broken references, missing figures, leftover TODO or AI text, reference lookup |
| 2 | arXiv moderator | Sees only the front of the paper. Would it be posted? |
| 2 | Experimentalist | Do the experiments establish the claims? Design gaps, and what reproduction needs |
| 2 | Auditor | Traces every number; does the paper agree with itself and with your logs? |
| 2 | Reader | An outsider with ten minutes. Where do they get lost? |
| 2 | Prior-work searcher (web) | Who did something similar? |
| 2 | Citation checker (web) | Are the references real, and do they say what the paper claims? |
| 3 | Merger | Joins findings with one root cause |
| 4 | Author's advocate | Tries to refute each finding. Can lower a severity, never raise it |
| 5 | Three referees | Score separately |
| 6 | Chair | Closing summary and an ordered to-do list |
| 7 | Rechecker | Only with `--previous`: what is fixed, partly fixed or open |

## The harness

The code around the agents, in `paperpipe/llm.py` and `paperpipe/review.py`:

- Checks every reply against a fixed JSON shape, and asks again if it is wrong.
- Throws out any finding whose quote is not in the paper.
- Saves each finished step. The same command continues after a stop or a usage limit.
- Never calls a reference missing on the lookup alone; the web check must agree.

## How a draft works

Outline, related work, sections, then review and revise in a loop. Every number must be in your log and come with the log line it was taken from. A revision is kept only if it adds no unsupported number or citation and does not leave the paper with more serious problems.

## Test it on papers with real reviews

```bash
python3 -m paperpipe.fetch_set list.json set.json pdfs/
python3 -m paperpipe bench set.json --pdfs pdfs/ --out out/bench
python3 -m paperpipe learn out/bench/bench.json --out out/learn
```

`bench` reviews one paper at a time and compares scores, decision and main points with the real reviewers. `learn` keeps every missed point in `bench/misses.jsonl` and turns those seen on two or more papers into rules that later reviews read.

**Not run at scale yet.** Only two trial papers have been compared, too few to say how good the scores are. No lessons have been learned yet.

## Limits

- **The score is for comparing your own drafts.** It is not a prediction. For an accept probability, review 40+ papers with known decisions and run `python3 -m paperpipe calibrate scores.csv --venue iclr-main`.
- **The arXiv screen is an imitation** built from arXiv's public pages. arXiv does not publish its full rules.
- The AAAI norms were quoted from another review, not measured. `python3 -m paperpipe norms folder/` measures a folder of accepted PDFs.
- It cannot see figures, only captions and text.
- The three scores come from one model reading the same findings, so they often agree. A narrow range does not mean the score is certain.
- What it says about other papers comes from web search. Open the paper before you act on it.
- AI reviewers are weak at judging novelty and importance. Ask a person for that.

## Without the claude command

`--backend manual` writes each prompt to a file. Paste it into any chat model, save the reply beside it, and run again.

## Layout

```
paperpipe/            the tool
  cli.py              commands
  review.py           review steps and report
  draft.py            drafting steps
  llm.py              harness: model calls, JSON checks, saved steps
  refs.py             reference lookup
  checks.py           program checks
  numbers.py          traces drafted numbers to the log
  ingest.py           reads .tex, .pdf and .md
  bench.py            comparison with real reviews, and lessons
  fetch_set.py        builds a benchmark set from public files
  calibrate.py        score to accept probability
  prompts/            one file per agent
venues/               what each venue expects
tests/                tests with made-up answers, no model needed
docs/design.md        where each design choice came from
AGENTS.md             rules for coding agents working on this repo
```

`out/`, `bench/`, `calibration/` and all PDFs stay out of git, because they hold private drafts and reviews.

## Tests

```bash
python3 -m unittest discover tests
```

They also run on GitHub after every push.
