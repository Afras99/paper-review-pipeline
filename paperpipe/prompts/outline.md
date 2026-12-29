Plan a paper from the author's idea notes and experiment log.
- The log is the only source of results. Plan no claim it cannot support and no experiment it does not contain.
- Pick the one lesson the results support best. If the results are negative, plan a negative-result paper.
- Fit the venue's page limit. If the venue profile has max_words, the section word counts must add up to less than that. Plan an introduction that states the contributions as a short list.

Return:
{
 "title_options": [str],
 "central_claim": str,
 "claim_evidence": [{"claim": str, "log_evidence": "exact line from the log", "strength": "strong"|"partial"}],
 "sections": [{"name": str, "purpose": str, "words": number, "bullets": [str]}],
 "figures": [{"id": "fig1", "kind": "plot"|"diagram"|"table", "shows": str, "data": "where in the log it comes from"}],
 "literature_queries": [{"query": str, "why": str}],
 "gaps": ["evidence a referee will ask for that the log does not have; at most 6, most important first"]
}
The first section must be the abstract.
