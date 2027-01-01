"""Checks a program can settle, run before any model. Limits come from arXiv's help pages:
info.arxiv.org/help/prep.html, /policies/format_requirements.html and /moderation."""
import re
from pathlib import Path

from .ingest import load

LEFTOVERS = (r"as an ai language model|as a large language model|i hope this helps|certainly[!,] here|"
             r"here is (?:the|a) revised|\[insert [^\]]+\]|lorem ipsum|regenerate response")
UNFINISHED = (r"[^.\n]*\b(?:is the next step|are the next step|we plan to|we are currently|work in progress|"
              r"preliminary (?:results|draft|version)|will be added|to be completed)\b[^.\n]*")
NOT_UNFINISHED = re.compile(r"\b(?:in the future|future work|looking ahead|what is the next step|beyond the scope)\b", re.I)


def cite_keys(tex):
    return {k.strip() for g in re.findall(r"\\(?:text|paren|auto|foot|full|super)?cite\w*\*?(?:\[[^\]]*\])*\{([^}]+)\}", tex) for k in g.split(",")}


def bib_keys(bib):
    return set(re.findall(r"@(?!comment|string|preamble)\w+\s*\{\s*([^,\s]+)\s*,", bib, re.I))


def _extract_abstract(text):
    m = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", text, re.S)
    if m:
        return " ".join(m.group(1).split()), True
    start = re.search(r"^#*\s*Abstract(?:\s*[:.]\s*|\s*$)", text, re.M | re.I)
    if not start:
        return "", False
    rest = text[start.end():start.end() + 6000]
    end = re.search(
        r"^(?:#*\s*(?:(?:1|I)\.?\s+)?(?i:Introduction|I\s?ntroduction|Background|Motivation)\b[^\n]{0,60}$"
        r"|\s*(?:1|I)\.?\s*\n+\s*(?:[A-Z][A-Z0-9 :\-]{4,}|(?i:Introduction))\b[^\n]*$"
        r"|\s*(?:1|I)\.?\s+[A-Z][A-Z0-9 ,:\-]{5,}\s*$"
        r"|\s*(?i:Keywords|Index Terms)\s*[:.]"
        r"|\s*(?i:Figure|Fig\.)\s+1\s*[:.|])",
        rest, re.M,
    )
    if not end:
        return "", False
    raw_ab = rest[:end.start()].strip()
    long_paras = [p for p in re.split(r"\n\s*\n", raw_ab) if len(p.strip()) > 60]
    unclear = (
        bool(re.search(r"arXiv:\d{4}\.\d{4,5}", raw_ab, re.I))
        or bool(re.match(r"^[a-z]", raw_ab))
        or len(long_paras) > 1
    )
    return " ".join(raw_ab.split()), not unclear


def abstract_of(text):
    return _extract_abstract(text)[0]


def headings(text):
    h = re.findall(r"\\(?:sub)*section\*?\{([^}]*)\}", text)
    return h or [x.strip("# ").strip() for x in re.findall(r"^#+ .+$|^\d+(?:\.\d+)*\s+[A-Z][^\n]{2,60}$", text, re.M)]


def bib_text(path, text):
    names = [n.strip() for g in re.findall(r"\\bibliography\{([^}]+)\}", text) for n in g.split(",")]
    names += [n.strip() for n in re.findall(r"\\addbibresource(?:\[[^\]]*\])?\{([^}]+)\}", text)]
    files = [Path(path).parent / (n if n.endswith(".bib") else n + ".bib") for n in dict.fromkeys(names)]
    return "\n".join(f.read_text(errors="replace") for f in files if f.exists())


def ai_statement(text):
    """The sentence (or heading + following sentence) that reports AI use, or an empty string."""
    m = re.search(r"[^.\n]*(?:\b(?:AI|LLM|language model|ChatGPT|Claude|Gemini)\b[^.]{0,80}\b(?:assist\w*|drafting|editing|writing)\b"
                  r"|use of (?:generative )?AI|\bAI(?: use| tools?)\b)[^.\n]*", text, re.I)
    if not m:
        return ""
    snippet = " ".join(m.group(0).split())
    clean = re.sub(r"\\(?:paragraph|subparagraph|subsubsection|subsection|section)\*?\{|\}", "", snippet).strip(" .:")
    if len(clean) < 40 or snippet.rstrip().endswith("}"):
        rest = " ".join(text[m.end():m.end() + 450].lstrip(" .:\n}").split())
        nxt = re.match(r"(.{20,350}?[.!?])(?:\s|$)", rest)
        if nxt:
            return f"{clean}. {nxt.group(1)}" if clean else nxt.group(1)
    return snippet


def run(path):
    """Return [{check, level, detail}] for problems only. level: 'must fix' or 'look'."""
    path = Path(path)
    text, out = load(path), []

    def add(check, level, detail):
        out.append({"check": check, "level": level, "detail": detail})

    ab, exact = _extract_abstract(text)
    if not ab:
        add("abstract", "look", "no abstract found by the program")
    else:
        if len(ab) > 1920:
            if exact:
                add("abstract length", "must fix", f"{len(ab)} characters; arXiv rejects more than 1,920")
            else:
                add("abstract length", "look", f"{len(ab)} characters (abstract boundary unclear in extracted text; check real length against arXiv's 1,920-character limit)")
        n = len(re.findall(r"(?<![\w.-])\d[\d,.]*%?", re.sub(r"\\(?:text|paren|auto|foot|full|super)?cite\w*\*?(?:\[[^\]]*\])*\{[^}]*\}", "", ab)))
        if n > 8:
            add("abstract is dense", "look", f"{n} numbers in the abstract; this tool's own limit is 8")
    for m in list(re.finditer(LEFTOVERS, text, re.I))[:5]:
        add("leftover AI or template text", "must fix", m.group(0))
    marks = re.findall(r"\\todo\{[^}]*\}|\bTODO\b|\bTBD\b|\bXXX\b|\?\?",
                       re.sub(r"\\(?:re)?newcommand.*", "", text))
    if marks:
        add("unfinished marks", "must fix", f"{len(marks)}, first: {marks[0][:80]}")
    for s in [x for x in re.findall(UNFINISHED, text, re.I) if not NOT_UNFINISHED.search(x)][:4]:
        add("reads as unfinished", "look", " ".join(s.split())[:200])
    if not ai_statement(text):
        add("AI use statement", "look", "none found; arXiv and many venues ask you to report significant AI use")
    if not re.search(r"github\.com|gitlab\.com|huggingface\.co|zenodo\.org|anonymous\.4open", text, re.I):
        add("code or data link", "look", "none found")

    if path.suffix == ".tex":
        for missing_in in re.findall(r"\\(?:input|include)\{([^}]+)\}", text):
            add("missing input file", "must fix", missing_in)
        labels = set(re.findall(r"\\label\{([^}]+)\}", text))
        refs = {r.strip() for g in re.findall(r"\\(?:eq|auto|c|C|v|page|name)?ref\{([^}]+)\}", text) for r in g.split(",")}
        if refs - labels:
            add("broken references", "must fix", ", ".join(sorted(refs - labels)))
        for f in re.findall(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", text):
            base = path.parent / f
            if not any(p.exists() for p in [base] + [Path(str(base) + e) for e in (".pdf", ".png", ".jpg", ".jpeg", ".eps")]):
                add("missing figure file", "must fix", f)
        if re.search(r"\\usepackage(?:\[[^\]]*\])?\{lineno\}|\\linenumbers", text):
            add("line numbers", "must fix", "arXiv asks for none; remove lineno for the arXiv version")
        bib = bib_text(path, text)
        if bib:
            missing = cite_keys(text) - bib_keys(bib) - {"*"}
            if missing:
                add("citations with no entry", "must fix", ", ".join(sorted(missing)))
        elif cite_keys(text) and "\\bibitem" not in text:
            add("bibliography", "look", "the .bib file was not found, so references were not checked by the program")
    return out


def norm_notes(counts, venue):
    """Compare measured counts against venue norms. Informational only, never blocking."""
    norms = (venue or {}).get("norms") or {}
    notes = []
    if "tables_mean" in norms and "tables" in counts:
        notes.append(f"tables: {counts['tables']} vs venue mean {norms['tables_mean']}")
    if "figures_mean" in norms and "figures" in counts:
        notes.append(f"figures: {counts['figures']} vs venue mean {norms['figures_mean']}")
    if "papers_with_ablation_table_pct" in norms and "ablation_table" in counts:
        state = "present" if counts["ablation_table"] else "absent"
        notes.append(f"ablation table: {state} ({norms['papers_with_ablation_table_pct']}% of accepted papers have one)")
    if "papers_with_error_bar_words_pct" in norms and "error_bar_words" in counts:
        state = "present" if counts["error_bar_words"] else "none detected"
        notes.append(f"error-bar/uncertainty terms: {state} ({norms['papers_with_error_bar_words_pct']}% of accepted papers mention them)")
    return notes

