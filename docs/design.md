# Where the design comes from

Checked 29 December 2026.

## The mentor's review

Only its JSON output was available, not the system. What the output shows:

| Seen in the output | Read as |
|---|---|
| Fixed fields, severity tags | A set output schema |
| "64-paper blind validation", "AUC 0.84", "strictness adjustment for AAAI" | Score mapped to a probability from known decisions |
| "median 9 pages", "mean 3.4 tables", "63% have an ablation table" | A table of counts from accepted papers |
| Average 3.7 from 3, 4 and 4 | Plain mean of the three scores |
| Fisher p recomputed, the 26 of 60 figure traced | Separate close checks of statistics and claims |

The number of passes, the prompts and the model are guesses. This repo is a new design with the same output, not a copy.

## Published systems

| System | What it does | Used here |
|---|---|---|
| [Google Paper Assistant Tool](https://arxiv.org/pdf/2606.28277v1), now [Deep Review](https://research.google/blog/analyzing-technical-documents-with-deep-review/) | Splits the paper, spends more effort on dense parts, reviews parts in parallel with full context, then merges and checks. Found 89.7% of 29 known errors, against 55.2% for one plain prompt | Parallel focused passes that all see the full paper, then a merge and check. Not used: splitting by section |
| [Google ScholarPeer](https://arxiv.org/html/2601.22638) | Summary, literature, missing-baseline search and a question-and-answer check. Removing the question step hurt most | The claims ledger, the baseline search, the refute stage |
| [AAAI-26 pilot](https://arxiv.org/pdf/2604.13940) | Story, presentation, evaluation, correctness and significance stages, then self-critique. Found 0.639 of planted weaknesses, against 0.429 for one prompt | One focus per pass and a critique before the final review |
| [Stanford Agentic Reviewer](https://paperreview.ai/tech-overview) | arXiv search, seven rated dimensions, regression to an ICLR score. AUC 0.75 for acceptance | Fitting scores to decisions instead of asking a model for a probability |
| [Sakana AI Scientist](https://arxiv.org/pdf/2606.15497) | Five reviews and a meta-review. Accepted 52% of 2025 papers that people rejected | Several scoring runs. Also a warning about trusting the verdict |
| [Google PaperOrchestra](https://arxiv.org/pdf/2604.05018) | Outline, plots, literature, sections, then revision against a simulated reviewer, keeping only revisions that score at least as well | The whole drafting flow |

## Known traps

- [Reviewer panels study, NeurIPS 2026 workshop](https://neurips.cc/virtual/2026/166253): scores order papers fairly well but mean little as absolute grades, and rerunning moves them. So the spread is shown.
- [Presentation-only edits](https://arxiv.org/pdf/2606.13044) raised AI scores by 1.21 points out of 10 on average. So rigor and novelty are scored from the science first, and presentation findings are kept apart.
- PaperOrchestra tells its reviser never to state a limitation, because the reviser had gamed the score by listing them. This repo does the opposite: limits must be stated, and code checks numbers and citations.

## Not read

The page of [nuran/agentic-paper-reviewer](https://github.com/nuran/agentic-paper-reviewer), an open-source version of the Stanford design, could not be loaded.
