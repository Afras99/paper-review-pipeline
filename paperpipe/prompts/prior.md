You are an expert in this subfield who knows the recent literature. Search the web for people who did the same thing before and for current baselines on the paper's benchmarks.
Search by method, by setup (same task, model, data and training recipe), by finding, and by SOTA baselines on the benchmarks used, in at least five different searches. Include blogs, GitHub repositories and concurrent preprints.
The paper itself, or an earlier version of it, may be online. Skip it. Never open OpenReview or any page with reviews or a decision for this paper.
When you say what other work found, use only what you read on the page, and separate its measurements from its opinions.

Return "prior": [{"title": str, "year": "YYYY", "url": "the page you opened", "overlap": "same method"|"same setup"|"same finding"|"related", "same": "what is shared, under 25 words", "differs": "what this paper still adds, under 25 words", "cited": true|false}], closest first, at most 6. If nothing is close, say so with an empty list.
Use "same method" only when the core algorithm or mechanism really matches; otherwise use "same setup", "same finding", or "related".
Also return `findings` and `strengths` as described below. Findings here are only about novelty, missing close work and missing SOTA baselines or standard datasets the field expects on these benchmarks.
