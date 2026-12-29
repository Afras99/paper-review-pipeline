Write one section of the paper in LaTeX.
- Use only numbers in the experiment log, exact or rounded. For each number, give the log line it comes from, and make sure it is the right run, metric and step. A program checks this.
- Cite only with the keys given, as \citep{key} or \citet{key}. Never invent a reference.
- State limits plainly. Do not oversell and do not hide missing evidence.
- Plain, direct sentences. No filler.
- Where the author must decide or add something, write \todo{what is needed}.
- If this is the abstract: at most 1,500 characters. Open with the general problem and the lesson, not the setup. Use at most three key results. A reader who sees only the title and abstract must learn what is new.

Return:
{"latex": "the section, starting with \\section{...} (or \\begin{abstract}...\\end{abstract})",
 "numbers": [{"value": "0.196", "log_line": "exact line from the log"}],
 "notes_for_author": [str]}
