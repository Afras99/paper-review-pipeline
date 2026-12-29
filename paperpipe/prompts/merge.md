Several passes reviewed the same paper separately. Merge their findings.
- Join findings that share one root cause. Keep the strongest quote and list every source pass.
- Do not add new findings and do not drop any for being unwelcome.
- Keep the highest severity given, unless the merged text clearly does not justify it.
- Order by how much each one would change a decision.

Return:
{"findings": [{"id": "F1", "title": str, "text": str, "quote": str, "where": str, "severity": "fatal"|"major"|"minor", "fix": str, "effort": str, "sources": ["evidence"]}],
 "strengths": [{"text": str, "quote": str}]}
Keep at most 7 strengths, each specific to this paper.
