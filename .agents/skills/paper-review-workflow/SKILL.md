---
name: paper-review-workflow
description: Run cost-efficient, iterative pre-submission reviews of ML research papers with paperpipe — from zero-cost static checks to full multi-agent reviews and quote-verified rechecks.
---
# ML Paper Review Workflow

Use this staged workflow to get high-signal, reproducible feedback on an ML paper draft while minimizing token usage.

## 1. Zero-Cost Checks First (Always Run Before Any Model Call)
```bash
python3 -m paperpipe doctor
python3 -m paperpipe check paper/main.tex
python3 -m paperpipe measure paper/main.tex --pdf paper/main.pdf
```
Fix any `must fix` issues (`abstract length` > 1,920 chars, `broken references`, `missing figure file`, `missing input file`, `unfinished marks`, `line numbers`, `citations with no entry`) before spending model tokens.

## 2. Draft Iteration Reviews (Low Cost)
Pass `--evidence` with your experiment log or notes whenever possible — this catches real numbers attached to the wrong run, step, or metric:
```bash
python3 -m paperpipe review paper/main.tex --pdf paper/main.pdf \
  --venue workshop-short --evidence notes.md log.txt \
  --score-runs 1 --fast-model haiku --out out/v1
```
(Alternative backends: `--backend gemini --model gemini-2.5-pro --fast-model gemini-2.5-flash`, `--backend anthropic`, `--backend openai --base-url ...`, or `--backend manual`.)

## 3. Final Pre-Submission Review
Use the exact target venue (`workshop-short`, `aaai-main`, `iclr-main`, or a custom `.json`) and 3–5 referees for hybrid scoring (referee 1 scores unanchored directly from the manuscript; referees 2+ score with verified audit findings):
```bash
python3 -m paperpipe review paper/main.tex --pdf paper/main.pdf \
  --venue aaai-main --evidence notes.md log.txt \
  --score-runs 5 --out out/final
```

## 4. Fix and Verify with `--previous`
After revising, verify every earlier finding (`fixed` requires an exact quote in the revised paper as proof):
```bash
python3 -m paperpipe review paper/main.tex --pdf paper/main.pdf \
  --venue aaai-main --previous out/v1/review.json --out out/v2
```

## Reading the Output
- Start with `out/v1/review.md`: readiness verdict, ordered `Do these, in this order` fixes, `Serious problems`, `Experiment design gaps`, `Who did something similar` (open linked papers before citing), `What it takes to reproduce`, `Venue fit and format audit`, `arXiv screen`, and `Automatic checks`.
- Inspect `out/v1/review.json` for full structured fields and `out/v1/stages/telemetry.json` for stage latency, retries, and prompt/reply sizes.
- Treat `avg_score` as a draft-comparison signal unless `calibration/<venue>.json` exists from 40+ calibrated papers.
