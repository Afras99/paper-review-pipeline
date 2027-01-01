# Why it works this way

Sources checked 29 December 2026.

| Choice | Reason |
|---|---|
| Fixed JSON, severities, missing experiment, format audit, venue fit, average of three scores | An automated review the author was given. Only its output was available, so the inside is our own design |
| No accept probability until calibrated | This tool has not been tested on enough papers with known decisions. Elsewhere, AI scores predicted decisions with an AUC of [0.65 to 0.71](https://arxiv.org/html/2610.19339v1) |
| A moderator who sees only the front of the paper | arXiv moderators usually look at the title and abstract ([2016 paper](https://pmc.ncbi.nlm.nih.gov/articles/PMC5167339/)). The six rules come from arXiv's [moderation page](https://info.arxiv.org/help/moderation/index.html) |
| Program checks | [Abstracts over 1,920 characters are rejected](https://info.arxiv.org/help/prep.html), and [line numbers are not allowed](https://info.arxiv.org/help/policies/format_requirements.html) |
| Reviewers with roles, working alone | Roles find 2 to 4 points more of the known weaknesses at best and do not improve scores. Discussion made reviewers share more errors ([study](https://arxiv.org/html/2612.05742)). So roles find problems, never talk to each other, and do not set the score |
| At most six findings each, then an advocate | The main complaints about AI reviews were [false alarms, nitpicks and unreasonable demands](https://arxiv.org/html/2606.19749), 71% of downvote reasons |
| Quotes checked by code | AI reviewers [raise more incorrect points](https://arxiv.org/html/2605.20668v1) than the best human reviewer |
| Overall scores, not added-up points | Point-by-point rubrics [scored worse](https://arxiv.org/html/2607.22553) against human scores |
| Three scores and a range (hybrid direct + audit-grounded) | One score is noisy; five or more is [steadier](https://arxiv.org/html/2610.19339v1) (`--score-runs 5`). With 3+ referees, referee 1 scores directly from the manuscript while referees 2+ see the verified findings, following [MARF](https://arxiv.org/html/2612.43608v1) which showed combining direct and criterion-grounded scoring improves Spearman alignment and counters negative anchoring |
| Cross-validated calibration + prior-odds venue shift | Raw LLM accept rates are heavily biased by model family ([PaperScorer](https://arxiv.org/html/2610.31791v1)). `calibrate` now reports stratified out-of-sample CV-AUC, ECE, Brier score, score-band accept rates (`>=6`, `>=7`, `>=8`), and optional Bayes prior-odds adjustment (`--target-accept-rate`) |
| Every reference looked up | Most AI reviewers catch [under 30% of citation errors](https://arxiv.org/html/2611.17052) without being told to look. A program looks each one up (direct DOI/arXiv ID first when present, then Crossref/OpenAlex/arXiv); a web check must agree before one is called missing |
| Similar work + baseline scouting | Separate from the citation check, so neither job is rushed; explicitly scouts SOTA baselines on the paper's benchmarks following [ScholarPeer](https://arxiv.org/html/2601.22638) |
| `as_of` date in the benchmark | On trial papers the tool blamed authors for not citing work that came out after they submitted |
| Benchmark PDFs from review time | Final PDFs already contain fixes the reviewers asked for |
| Each drafted number carries its log line | In one study, about [four in five unsupported numbers](https://arxivsignals.io/papers/2610.38691) were real numbers attached to the wrong result |
| Outline, literature, sections, revise, keep only if better | [Google PaperOrchestra](https://arxiv.org/pdf/2604.05018) |
| Limits must be stated | PaperOrchestra tells its reviser not to state them, because it had gamed the score that way. We do the opposite |

Also read: [Google Deep Review](https://research.google/blog/analyzing-technical-documents-with-deep-review/) and its [paper](https://arxiv.org/pdf/2606.28277v1), [Google ScholarPeer](https://arxiv.org/html/2601.22638), [MARF](https://arxiv.org/html/2612.43608v1), [PaperScorer](https://arxiv.org/html/2610.31791v1), the [AAAI-26 pilot](https://arxiv.org/pdf/2604.13940), the [Stanford reviewer](https://paperreview.ai/tech-overview), [Sakana's AI Scientist](https://arxiv.org/pdf/2606.15497), and a study where [wording alone raised AI scores](https://arxiv.org/pdf/2606.13044) by 1.21 points out of 10.

Several of these were read as summaries of the full text, and some long papers only in part. Check a number at its source before quoting it.

## Tests on 29 December 2026

All on one of the author's own drafts, with Claude Opus. The planted mistakes were written by the same assistant that built the tool, so treat them as a smoke test, not proof.

| Test | Result |
|---|---|
| 8 planted mistakes: conflicting numbers, a made-up reference, an unsupported claim | 8 of 8 found, twice |
| 8 harder ones: a cited paper described backwards, wrong co-authors, a wrong formula result, a false significance claim, a missing seed statement | 8 of 8 found |
| An earlier draft against 11 weaknesses from another review | First try 7 of 11, so the eight-item design list was added. Then 9 of 11 |
| Same paper reviewed twice | Same score both times |

The design list was added after seeing which points were missed on this same draft, so 9 of 11 is not a clean measurement.
Not tested: other papers, whether scores predict acceptance, whether the arXiv screen matches arXiv's decisions.

## Trial on 30 December 2026 (initial 2-paper smoke test)

Two public ICLR 2026 papers with real reviews. The tool said reject for both; one was rejected and one accepted. It found 6 of the reviewers' 19 main points. That early trial led to the `as_of` date, review-time PDFs, and stricter citation verdicts, which are exercised in the larger evaluations below.

## Evaluations on 30–31 December 2026

All evaluations below used the `--backend manual` harness with isolated per-stage subagents (keeping referee 1 independent from referees 2+ in hybrid MARF scoring) on public ICLR 2026 review-time PDFs (`iclr-main`).

### Deterministic stress test and measured ICLR 2026 norms
- **Dataset:** 40 public ICLR 2026 review-time PDFs (`20 Accept / 20 Reject` across RL, MLLM, and 3D tracks; stratified `28 dev / 12 test` split; `as_of = 2025-09-24`) built via `fetch_set --build-iclr2026`.
- **Extraction checks:** abstract extraction `40/40`, reference section extraction `40/40`, PDF blinding `40/40`, unfinished-text false positives reduced `4 → 0` via `NOT_UNFINISHED` filtering and updated abstract boundaries.
- **Measured venue norms (`venues/iclr-main.json`):** the initial norms were measured on 20 accepted papers from this same 40-paper set (including 6 `test` papers). To prevent test-split leakage, `venues/iclr-main.json` was rebuilt on 1 January 2027 from the **14 accepted `dev`-split papers only**: total pages median `21.0` (including appendices), body pages median `9.0`, tables mean `7.1`, figures mean `8.7`, ablation table `36%`, mentions ablation `79%`, error-bar/uncertainty words `57%`. (`venues/neurips-main.json` and `venues/icml-main.json` were added with empty `norms` pending measurement.)

### Wave B — ICLR 2026 dev split (`n = 4`, 8-item `design.md` prompt)
Public IDs: `kW0SudrQEQ` (Accept Poster), `1OQKqLFcbB` (Accept Poster), `xjDgITlk7a` (Reject), `gxf1BvFVfW` (Reject).

| Metric | Value (`dev`, `n = 4`) |
|---|---|
| AUC (tool score vs real decision) | `1.00` |
| Spearman (tool score vs mean reviewer rating) | `0.83` |
| Mean tool score (accepted / rejected) | `5.0` / `3.0` |
| Decision agrees / tool accepts | `2/4` / `0/4` |
| Main points found | `23/36` (`63.9%`) |
| Points raised by 2+ reviewers found | `8/12` (`66.7%`) |
| Tool findings also raised by reviewers | `31/73` (`42.5%`) |
| `quote_drop_rate` / `nitpick_rate` | `0.01` / `0.03` |
| Citation mismatches caught | `5` (all on `xjDgITlk7a`) |

Per-paper: `kW0SudrQEQ` tool `5.7` reject (`1 accept / 2 reject` — independent referee 1 gave `6.0 accept`) vs real `6.0` Accept (`6/10` main, `1` quote drop, `F11` contradicted); `1OQKqLFcbB` tool `4.3` reject vs real `5.0` Accept (`6/10` main, `3/6` shared); `xjDgITlk7a` tool `3.0` reject vs real `2.67` Reject (`6/10` main, `3/4` shared, `5` citation mismatches); `gxf1BvFVfW` tool `3.0` reject vs real `5.0` Reject (`5/6` main, `2/2` shared).
- **Data-quality note:** In the public ICLR 2026 dataset, real review #2 (rating `6`) on `gxf1BvFVfW` describes an unrelated paper ("SMD-AR" / adaptive mirror maps).

### Changes applied between dev (Wave B) and held-out test (Wave C)
Based on Wave B `dev` observations (no `test` papers inspected):
1. Expanded `paperpipe/prompts/design.md` from `8` to `10` items, adding capability-floor/baseline-reachability confounds and unjustified hyperparameters or loss weights.
2. Added deterministic, informational `checks.norm_notes(counts, venue)` attached as `format_audit.norm_notes` and printed in `review.md`.

### Wave C — ICLR 2026 held-out test split (`n = 4`, 10-item `design.md` + `norm_notes`)
Public IDs: `ihwAzktmWc` (Accept Poster), `7M6ryCABIc` (Accept Poster), `Q4Nk6PlZYH` (Reject), `LsBPpsZUjD` (Reject). Reported **separately** from `dev`; **no tuning** was performed after viewing these results.

| Metric | Value (`test`, `n = 4`) |
|---|---|
| AUC (tool score vs real decision) | `0.62` |
| Spearman (tool score vs mean reviewer rating) | `0.32` |
| Mean tool score (accepted / rejected) | `4.2` / `3.85` |
| Decision agrees / tool accepts | `2/4` / `0/4` |
| Main points found | `22/31` (`71.0%`) |
| Points raised by 2+ reviewers found | `9/13` (`69.2%`) |
| Tool findings also raised by reviewers | `31/77` (`40.3%`) |
| `quote_drop_rate` / `nitpick_rate` | `0.00` / `0.06` |
| Citation mismatches caught | `5` (`7M6ryCABIc`: `2`, `Q4Nk6PlZYH`: `3`) |
| `norm_notes` emitted | `4/4` papers |

Per-paper: `ihwAzktmWc` tool `4.7` reject vs real `5.0` Accept (`9/10` main, `4/5` shared, `82/82` refs ok); `7M6ryCABIc` tool `3.7` reject vs real `4.5` Accept (`5/7` main, `1/2` shared, `2` citation mismatches; also caught duplicated row in Table 3 verified against arXiv); `Q4Nk6PlZYH` tool `4.0` reject vs real `3.5` Reject (`5/10` main, `1/3` shared, `3` citation mismatches); `LsBPpsZUjD` tool `3.7` reject vs real `4.0` Reject (`3/4` main, `3/3` shared, `51/51` refs ok; also caught a LoRa LPWAN wireless survey cited for LoRA).

### Caveats
- **Always-reject baseline:** All 8 evaluated ICLR papers (`4` accepted, `4` rejected) were called `reject`, so `4/8` decision agreement equals always saying `reject`.
- **Small `n`:** `n = 4` dev and `n = 4` test give wide uncertainty on AUC and Spearman (a single borderline pair shifts AUC by `0.25`). Dev and test are never pooled.
- **Harsh absolute scores:** Tool scores ran roughly `0.3–2.0` points below mean human ratings. Do **not** treat raw scores or `accept`/`reject` votes as calibrated probabilities; use scores only for relative ranking across drafts until `calibrate` is fit on `40+` papers with known decisions (`--split dev`), passing `--target-accept-rate` when the calibration set is balanced (e.g. 50/50).
- **Norms note:** Wave C ran before `venues/iclr-main.json` was rebuilt from `dev` papers only; it used the earlier 20-paper norms (which included 6 `test` papers).
- **Different prompt versions across splits:** Wave B (`dev`) used the 8-item `design.md` prompt without `norm_notes`; Wave C (`test`) used the 10-item prompt with `norm_notes`.
- **Manual-backend telemetry note:** Rejected manual answers were not persisted in `telemetry.json` before the fix in this PR, so retry counts from Waves B and C are not reliable evidence.
- **Single-model manual backend:** All Wave B/C stages were executed with `--backend manual` subagents rather than the local `claude` CLI or REST API backends; API backends are **not tested live** and are covered only by unit tests with mocked responses.
