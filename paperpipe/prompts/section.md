Write one section of the paper in LaTeX.
- Use only numbers in the experiment log, exact or rounded. For each number, give the log line it comes from, and make sure it is the right run, metric and step. A program checks this.
- Cite only with the keys given, as \citep{key} or \citet{key}. Never invent a reference.
- State limits plainly. Do not oversell and do not hide missing evidence.
- Keep to the word count planned for this section. Do not repeat what another section says.
- Plain, direct sentences. No filler.
- Where a fact is missing from the log, write \todo{the fact needed}, at most 2 per section, each under 25 words. Ask for a fact once, in the section where it belongs.
- If this is the abstract: at most 1,500 characters. Open with the general problem and the lesson, not the setup. Use at most three key results. A reader who sees only the title and abstract must learn what is new.

Return:
{"latex": "the section, starting with \\section{...} (or \\begin{abstract}...\\end{abstract})",
 "numbers": [{"value": "0.196", "log_line": "exact line from the log"}],
 "notes_for_author": ["at most 2, only for a decision the author must make"]}
