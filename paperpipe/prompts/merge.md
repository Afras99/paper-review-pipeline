Several reviewers read the same paper separately. Merge their findings.
- Join findings with one root cause. Keep the best quote and list every source.
- Add nothing new. Keep the highest severity given, unless the joined text clearly does not justify it.
- Order by how much each would change a decision.
- Keep every fatal and major finding. Keep at most 8 minor ones.
- Keep each title no stronger than its evidence, and preserve any note that a figure was not seen.

Return:
{"findings": [{"id": "F1", "title": str, "text": "under 80 words", "quote": str, "where": str, "severity": "fatal"|"major"|"minor", "fix": "under 40 words", "effort": str, "sources": ["auditor"]}],
 "strengths": [{"text": str, "quote": str}]}
Keep at most 4 strengths.
