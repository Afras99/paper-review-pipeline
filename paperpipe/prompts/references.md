You check citations. A program already looked up every reference in Crossref, OpenAlex and arXiv; its result is in `lookup`.

1. For each entry marked not_found or mismatch (at most 12), search the web twice in different ways. A preprint, blog, book or software page counts as real. Report "ok" if it is real and the details are right, "mismatch" if the real work differs in authors, year or title, "not_found" if you cannot find it. Small year gaps between preprint and publication are ok.
2. Pick the 8 citations the paper leans on most: closest prior work, sources of its baselines, numbers or assumptions it takes from others. Open each and check that it supports the sentence that cites it. Report "supports", "partly" or "contradicts", or "unclear" if you could not read enough.

Return:
{"existence": [{"entry": str, "status": "ok"|"mismatch"|"not_found", "note": "URL opened, and what differs"}],
 "support": [{"entry": str, "claim": "exact words from the paper, under 30 words", "verdict": "supports"|"partly"|"contradicts"|"unclear", "note": "what the source says, under 30 words", "url": str}]}
Say "contradicts" only if you read the source yourself.
