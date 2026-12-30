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
| Three scores and a range | One score is noisy. Five or more would be [steadier](https://arxiv.org/html/2610.19339v1). Use `--score-runs 5` if you want that |
| Every reference looked up | Most AI reviewers catch [under 30% of citation errors](https://arxiv.org/html/2611.17052) without being told to look. A program looks each one up; a web check must agree before one is called missing |
| Similar work searched by method, setup and finding | Separate from the citation check, so neither job is rushed |
| `as_of` date in the benchmark | On trial papers the tool blamed authors for not citing work that came out after they submitted |
| Benchmark PDFs from review time | Final PDFs already contain fixes the reviewers asked for |
| Each drafted number carries its log line | In one study, about [four in five unsupported numbers](https://arxivsignals.io/papers/2610.38691) were real numbers attached to the wrong result |
| Outline, literature, sections, revise, keep only if better | [Google PaperOrchestra](https://arxiv.org/pdf/2604.05018) |
| Limits must be stated | PaperOrchestra tells its reviser not to state them, because it had gamed the score that way. We do the opposite |

Also read: [Google Deep Review](https://research.google/blog/analyzing-technical-documents-with-deep-review/) and its [paper](https://arxiv.org/pdf/2606.28277v1), [Google ScholarPeer](https://arxiv.org/html/2601.22638), the [AAAI-26 pilot](https://arxiv.org/pdf/2604.13940), the [Stanford reviewer](https://paperreview.ai/tech-overview), [Sakana's AI Scientist](https://arxiv.org/pdf/2606.15497), and a study where [wording alone raised AI scores](https://arxiv.org/pdf/2606.13044) by 1.21 points out of 10.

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

## Trial on 30 December 2026

Two public ICLR 2026 papers with real reviews. The tool said reject for both; one was rejected and one accepted. It found 6 of the reviewers' 19 main points. Two papers are too few to judge it, and at least one PDF looked revised after review. The trial led to the `as_of` date, the review-time PDFs and stricter citation verdicts. Those changes have not been tried in a real review yet.
