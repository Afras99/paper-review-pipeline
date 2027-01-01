---
name: paper-benchmark-calibration
description: Build stratified ML review-time benchmark datasets, run blinded paperpipe bench evaluations, extract dev-only lessons, and fit cross-validated score-to-accept-probability calibrations.
---
# ML Paper Benchmark & Calibration Workflow

Use this workflow to measure whether `paperpipe` scores and findings align with real ML conference reviewers (ICLR, NeurIPS, AAAI) and predict acceptance reliably.

## Rules for Honest Benchmarking
- **ML-focused venues and terminology**: Use real review-time PDFs from ML venues (e.g., ICLR 2026 RL, MLLM, 3D tracks), never camera-ready PDFs that already contain author-rebuttal fixes.
- **Always pass `as_of`**: Set `as_of` to the submission cutoff date (e.g., `2025-09-24` for ICLR 2026) so `2-prior` never blames authors for failing to cite later work.
- **Blind inputs**: `bench.blind()` strips author blocks, running heads, and acknowledgments. Block `openreview.net` / `api.openreview.net` / `api2.openreview.net` in web stages.
- **Strict `dev` / `test` split**: Never inspect held-out `split=="test"` failures when tuning prompts or running `learn`. `bench.learn()` automatically excludes `split=="test"`, and `calibrate` supports `--split dev`.

## Step-by-Step Commands
1. **Build a stratified ML benchmark set (balanced Accept/Reject, deterministic split)**:
   ```bash
   python3 -m paperpipe.fetch_set --build-iclr2026 \
     --out out/bench/set.json --pdfs out/bench/pdfs --count 60 --test-frac 0.3 --seed 42
   ```
   (Or legacy mode: `python3 -m paperpipe.fetch_set list.json set.json pdfs/`.)
2. **Measure real venue format norms from accepted PDFs**:
   ```bash
   python3 -m paperpipe norms out/bench/accepted_pdfs/
   ```
3. **Run `bench` across your set** (supports `--backend claude|gemini|anthropic|openai|manual`, `--fast-model`, `--only`, `--tag`):
   ```bash
   python3 -m paperpipe bench out/bench/set.json --pdfs out/bench/pdfs \
     --venue iclr-main --out out/bench/run1
   ```
4. **Learn general rules from `dev` misses only**:
   ```bash
   python3 -m paperpipe learn out/bench/run1/bench.json --out out/learn
   ```
5. **Fit cross-validated calibration** (requires 40+ papers with 10+ Accept and 10+ Reject):
   ```bash
   python3 -m paperpipe calibrate out/bench/run1/bench.json --venue iclr-main --split dev
   python3 -m paperpipe calibrate out/bench/run1/bench.json --venue aaai-main --split dev --target-accept-rate 0.23
   ```

## Key Metrics to Track
- `auc` / `cv_auc` (out-of-sample ranking quality), `ece` (calibration gap), `brier`.
- `accepted_at_score_ge_6`, `accepted_at_score_ge_7`, and empirical score-band accept rates (`>=6`, `>=7`, `>=8`).
- `main_points_found`, `points_by_2_or_more_found`, `quote_drop_rate`, `nitpick_rate`, and `by_split` (`dev` vs held-out `test`).
