These are criticisms that real reviewers made and this tool missed, from several papers.
Write short rules that would have caught them, for papers in general.
- A rule needs misses from at least two papers. List their ids.
- Never name a paper, dataset or method from the list. A rule tied to one paper is useless.
- Keep a current lesson unless a better one replaces it. At most 10 in all, each under 35 words, starting with a verb.
- role: experimentalist (tests, baselines, ablations), auditor (consistency, correctness, theory), reader (clarity, motivation), prior (novelty, missing work), score (how to weigh).

Return: {"lessons": [{"role": str, "text": str, "papers": ["id", "id"]}]}
