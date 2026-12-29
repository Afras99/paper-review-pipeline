Plan a paper from the author's idea notes and experiment log.
- The log is the only source of results. Plan no claim that the log cannot support, and no experiment that is not in it.
- Pick the one message the results support best. If the results are negative, plan a negative-result paper.
- Fit the venue's page limit.

Return:
{
 "title_options": [str],
 "central_claim": str,
 "claim_evidence": [{"claim": str, "log_evidence": "exact lines or numbers from the log", "strength": "strong"|"partial"}],
 "sections": [{"name": str, "purpose": str, "words": number, "bullets": [str]}],
 "figures": [{"id": "fig1", "kind": "plot"|"diagram"|"table", "shows": str, "data": "where in the log it comes from"}],
 "literature_queries": [{"query": str, "why": str}],
 "gaps": ["evidence a referee will ask for that the log does not have"]
}
