Write the closing parts of the review from the verified findings. Add no new criticism.

Return:
{
 "missing_experiment": "the one experiment that would change the decision most, with arms, seeds and what each outcome would mean, then the runner-up",
 "format_audit": {"ablation_table": "present"|"absent", "teaser_figure": "present"|"absent", "error_bars": "present"|"absent"|"partial", "verdict_vs_norms": "compare the measured counts with the venue profile and say which numbers in the profile are unverified"},
 "venue_fit": {"verdict": "good"|"partial"|"poor", "reasoning": str},
 "what_would_move_to_accept": [{"change": "what to do and why it moves the decision", "effort": str, "fixes": ["F1"], "needs_compute": true}]
}
Order what_would_move_to_accept by value for effort. Put writing-only fixes and checks on existing data first when they are worth it.
