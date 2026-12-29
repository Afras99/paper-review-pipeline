Return:
{
 "strengths": [{"text": "a specific strength within your focus", "quote": "exact words that show it"}],
 "findings": [{
   "title": "under 12 words",
   "text": "the problem, why it matters for a named claim, and the numbers behind it",
   "quote": "exact words from the paper that show the problem, or the sentence that should contain the missing thing",
   "where": "section, equation, table or figure",
   "severity": "fatal" | "major" | "minor",
   "fix": "the smallest change that resolves it",
   "effort": "e.g. an hour of writing, one 200-step run, two weeks"
 }]
}
Severity:
- fatal: the central claim is not tested or is contradicted, and rewording cannot save it.
- major: a careful referee would lower the score for it.
- minor: worth fixing, would not change a decision.
If the authors already admit the problem, say so in the text. Admitting it does not remove it. An empty findings list is a valid answer.
