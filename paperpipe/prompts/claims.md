Build a ledger of what this paper claims and what supports it.

Return:
{
 "title": str,
 "paper_type": "short label, e.g. method, empirical analysis, negative result, benchmark, theory",
 "summary": "120 to 200 words, with the key numbers",
 "central_claim": "one sentence, as strong as the paper makes it",
 "claims": [{"id": "C1", "claim": str, "quote": "exact words", "where": "section, table or figure", "evidence": "what the paper offers for it", "support": "strong" | "partial" | "none"}],
 "experiments": [{"name": str, "setup": str, "runs_or_seeds": str, "samples": str, "result": str}],
 "own_caveats": ["limits the authors already state"]
}
List every claim in the abstract, introduction and conclusion, and any result the argument depends on.
