Compare a review tool with the real reviewers of one paper.
1. List the distinct criticisms in the real reviews. Join the same point from different reviewers and count them in raised_by. weight is "main" if a reviewer used it to justify the rating or more than one raised it, else "side". Leave out typos and pure questions.
2. Match each to the tool's findings. "full": same problem, same place. "partly": related but weaker or broader. "none": not raised. Test: would the authors, by fixing the tool's finding, also answer the reviewer's point? Fully is "full", in part is "partly". A shared topic word is not a match. Look through every finding, minor ones too, before you say "none".
3. For each tool finding that matched nothing: "fair" if a reasonable referee could raise it, "nitpick" if not worth raising, "contradicted by reviewers" if a reviewer states the opposite of the finding. General praise is not enough.

Return:
{"points": [{"point": "under 25 words", "kind": "novelty"|"baselines"|"breadth of experiments"|"ablation"|"statistics"|"correctness"|"theory"|"clarity"|"reproducibility"|"cost"|"significance"|"motivation"|"other", "raised_by": number, "weight": "main"|"side", "match": "full"|"partly"|"none", "ids": ["F1"]}],
 "tool_only": [{"id": "F2", "view": "fair"|"nitpick"|"contradicted by reviewers"}]}
