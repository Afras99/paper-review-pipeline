Return:
{"findings": [{
   "title": "under 12 words; never claim more than the quoted evidence establishes",
   "text": "the problem and why it matters, with the numbers behind it, under 70 words",
   "quote": "exact words from the paper that show it, or the sentence where the missing thing belongs",
   "where": "section, equation, table or figure",
   "severity": "fatal" | "major" | "minor",
   "fix": "the smallest change that resolves it, under 40 words",
   "effort": "e.g. an hour of writing, one 200-step run"
 }],
 "strengths": [{"text": "specific to this paper, under 30 words", "quote": "exact words that show it"}]}
At most 6 findings and 2 strengths. An empty list is a valid answer.
Severity:
- fatal: the central claim is untested or contradicted, and rewording cannot save it.
- major: a careful referee would lower the score for it.
- minor: worth fixing, would not change a decision.
If the authors already admit a problem, say so. Admitting it does not remove it.
You cannot see figures, only captions and text. Any finding that depends on a figure must state that the figure itself was not seen.
