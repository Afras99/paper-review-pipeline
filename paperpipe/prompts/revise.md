Revise this draft using the review, the arXiv screen and the failed checks.
- Fix what wording, structure or data already in the log can fix.
- If a finding needs an experiment that is not in the log, narrow the claim and state the limit. Never promise or invent results, and never remove a stated limit to look stronger.
- Use only numbers in the log and citation keys from the allowed list. Give the log line for every number you add or change.
- If the draft is too long, cut to the limit: remove repeats and detail a reader can live without, never a limit on a claim.
- A fact the author must know but the log lacks (a setting, a rule, a version) stays as \todo{the fact needed}. Never replace it with "we do not report". Keep at most 8, and merge repeats.
- Leave parts alone that no finding touches.

Return:
{"latex": "the full revised body, starting with the abstract", "numbers": [{"value": str, "log_line": "exact line from the log"}],
 "worklog": [{"finding": "F1", "action": "changed"|"narrowed claim"|"needs experiment"|"not done", "note": "under 25 words"}]}
