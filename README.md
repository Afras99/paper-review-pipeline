# paper-review-pipeline

Reviews your paper the way a tough referee would, and drafts papers from your notes and experiment log. Python 3.9+, no Python packages to install. Reading PDFs needs `pdftotext` (Mac: `brew install poppler`; Ubuntu: `sudo apt-get install poppler-utils`). Supports five backends: `claude` CLI (default, runs on your Claude Code sign-in), `gemini`, `anthropic`, `openai` (including OpenAI-compatible `--base-url`), and `manual`.

## Review a paper

```bash
python3 -m paperpipe review paper/main.tex --pdf paper/main.pdf --venue workshop-short --out out/v1
```

Read `out/v1/review.md`. It opens with ready or not ready, then what to fix first. `review.json` holds everything, in fixed fields. It also covers:

- **References:** each one looked up in Crossref, OpenAlex and arXiv, and the eight most important opened to see if they support the sentence.
- **Similar work:** who did the same method, setup or finding before, and what is still new here.
- **Reproduction:** hardware, time, software and data needed, and what the paper leaves out.

Options:

- `--venue`: a file in `venues/` (`workshop-short`, or CORE A* ML venues `aaai-main`, `iclr-main`, `neurips-main`, `icml-main`). It sets the bar, so pick the right one.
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
python3 -m paperpipe doctor
```

`check` runs fast static checks on your paper. `doctor` validates your local environment, prompt files, venue profiles, calibration files and git tracking hygiene.

## The agents

Each agent is one prompt in `paperpipe/prompts/`. They never see each other's work until the merge.

| Step | Agent | Job |
|---|---|---|
| 1 | Program checks (no model) | Abstract length, broken references, missing figures or `\input` files, leftover TODO or AI text, reference lookup (DOI/arXiv + Crossref/OpenAlex/arXiv) |
| 2 | arXiv moderator | Sees only the front of the paper. Would it be posted? |
| 2 | Experimentalist | Do the experiments establish the claims? 10-item design check (incl. capability-floor confounds & hyperparameter sweeps) and reproduction needs |
| 2 | Auditor | Traces every number, equation, symbol and table; does the paper agree with itself and with your logs? |
| 2 | Reader | An outsider with ten minutes. Where do they get lost? |
| 2 | Prior-work & baseline searcher (web) | Who did something similar, and which SOTA baselines or standard benchmarks are missing? |
| 2 | Citation checker (web) | Are the references real, and do they say what the paper claims? |
| 3 | Merger | Joins findings with one root cause |
| 4 | Author's advocate | Tries to refute each finding. Can lower a severity, never raise it |
| 5 | Three referees (hybrid) | Score separately: with 3+ referees, referee 1 scores independently from the manuscript (unanchored) and referees 2+ score with the verified findings |
| 6 | Chair | Closing summary, venue fit, format audit (plus deterministic `norm_notes` vs venue norms) and an ordered to-do list |
| 7 | Rechecker | Only with `--previous`: what is fixed, partly fixed or open |

## The harness

The code around the agents, in `paperpipe/llm.py` and `paperpipe/review.py`:

- Checks every reply against a fixed JSON shape (including typed lists and finite numbers), prefers fenced JSON blocks, and asks again if it is wrong.
- Neutralizes embedded closing XML tags (`</paper>`) so text inside papers cannot break out of data blocks.
- Throws out any finding whose quote is not in the paper (with PDF ligature normalization).
- Saves each finished step atomically (plus `stages/telemetry.json`) and recovers cleanly from corrupt cache files. The same command continues after a stop or a usage limit.
- Never calls a reference missing on the lookup alone; the web check must agree. HTTP 429 skips retries and moves to the next index.
- Excludes `"split": "test"` benchmark papers from `learn`, so held-out test sets stay untouched.

## How a draft works

Outline, related work, sections, then review and revise in a loop. Every number must be in your log and come with the log line it was taken from. A revision is kept only if it adds no unsupported number or citation and does not leave the paper with more serious problems.

## Test it on papers with real reviews

```bash
python3 -m paperpipe.fetch_set --build-iclr2026 --out out/iclr2026/set.json --pdfs out/iclr2026/pdfs --count 40 --test-frac 0.3
python3 -m paperpipe.fetch_set list.json set.json pdfs/
python3 -m paperpipe bench set.json --pdfs pdfs/ --out out/bench
python3 -m paperpipe learn out/bench/bench.json --out out/learn
python3 -m paperpipe calibrate out/bench/bench.json --venue iclr-main --split dev
```

`fetch_set --build-iclr2026` builds a stratified ML review-time set (RL/MLLM/3D tracks) with `dev`/`test` splits and `as_of` dates. `bench` reviews one paper at a time and compares scores, decision and main points with real reviewers (reporting `quote_drop_rate`, `nitpick_rate`, and `by_split`). `learn` keeps every missed point from `dev` papers in `bench/misses.jsonl` (ignoring `"split": "test"` papers) and turns those seen on two or more papers into rules that later reviews read. `calibrate` accepts either `bench.json` or a CSV (`avg_score,accepted`), supports `--split dev|test`, reports cross-validated AUC, ECE, Brier score and empirical accept rates by score band (`>= 6`, `>= 7`, `>= 8`), and supports `--target-accept-rate` (e.g. `0.23`) for cross-venue strictness adjustment.

**Not calibrated at scale yet.** See `docs/design.md` for small-`n` trial results on ICLR 2026 dev/test papers and why absolute scores should be used only for relative draft comparison until calibrated on 40+ papers. No lessons have been learned yet.

## Limits

- **The score is for comparing your own drafts.** Absolute scores run harsh; it is not an accept prediction until calibrated. For an accept probability, review 40+ papers with known decisions and run `python3 -m paperpipe calibrate out/bench/bench.json --venue iclr-main --split dev`.
- **The arXiv screen is an imitation** built from arXiv's public pages. arXiv does not publish its full rules.
- `venues/iclr-main.json` norms were measured on 14 accepted `dev`-split ICLR 2026 review-time PDFs (`python3 -m paperpipe norms folder/`; test split excluded). The AAAI norms were quoted from another review, not measured.
- It cannot see figures, only captions and text.
- Even with one independent referee and two audit-grounded referees, all scores come from one model family. A narrow range does not mean the score is certain.
- What it says about other papers comes from web search. Open the paper before you act on it.
- AI reviewers are weak at judging novelty and importance. Ask a person for that.

## Backends and flags

Pick a backend with `--backend` (shared by `review`, `draft`, `bench`, and `learn`):

- `claude` (default model `opus`): local Claude CLI.
- `gemini` (default `gemini-4-carbon`, fast `gemini-3.8-flash`): Gemini REST API via stdlib `urllib` (**not tested live**). Refuses blinded `bench` runs because Search grounding cannot enforce blocked domains (`openreview.net`).
- `anthropic` (default `claude-opus-5-6`, fast `claude-haiku-5-5`): Anthropic Messages API via stdlib `urllib` (**not tested live**). Handles `pause_turn` continuations and fails loudly on `max_tokens`.
- `openai` (default `gpt-6.2-sol`, fast `gpt-6-luna`): OpenAI Chat Completions API via stdlib `urllib` (**not tested live**; supports `--base-url` for compatible endpoints). Refuses `web=True` stages (`2-prior`, `2-references`) rather than answering from memory.
- `manual`: writes `<stage>.prompt.txt` + `<stage>.prompt.sha256` and reads `<stage>.answer.txt` beside it (rejecting stale answers if the prompt changed), so you can run with any chat model.

Useful flags: `--model <name>`, `--fast-model <name>` (cheaper model for light stages like `1-refs`), `--base-url <url>`, `--workers <n>`.

## Layout

```
paperpipe/            the tool
  cli.py              commands (including `doctor`)
  review.py           review steps and report
  draft.py            drafting steps
  llm.py              harness: 5 backends, JSON checks, atomic saved steps, telemetry
  refs.py             reference lookup (DOI/arXiv + Crossref/OpenAlex/arXiv)
  checks.py           program checks and deterministic norm_notes()
  numbers.py          traces drafted numbers to the log
  ingest.py           reads .tex, .pdf and .md
  bench.py            comparison with real reviews, by_split metrics, and lessons
  fetch_set.py        builds stratified ML benchmark sets (incl. --build-iclr2026)
  calibrate.py        cross-validated score-to-accept-probability calibration
  prompts/            one file per agent
venues/               what each venue expects (iclr-main.json measured on 14 dev accepted PDFs)
tests/                unit tests with made-up answers, no model needed
docs/design.md        where each design choice came from and dated experiment logs
.agents/              environment.json and 3 workflow skills (harness, benchmark, review)
AGENTS.md             rules, architecture and protocol for coding agents
```

`out/`, `bench/`, `calibration/` and all PDFs stay out of git, because they hold private drafts and reviews.

## Tests

```bash
python3 -m unittest discover tests
python3 -m paperpipe doctor
```

They also run on GitHub after every push.
