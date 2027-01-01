"""Read a paper (.tex, .pdf, .md, .txt) and measure its format without a model."""
import re, shutil, subprocess
from pathlib import Path


def strip_comments(tex):
    lines = []
    for line in tex.split("\n"):
        cut = re.sub(r"(?<!\\)%.*", "", line)
        if cut.strip() or not line.strip():
            lines.append(cut)
    return "\n".join(lines)


def expand_inputs(path, seen=()):
    path = Path(path)
    if path.resolve() in seen:
        return ""
    seen = (*seen, path.resolve())
    tex = strip_comments(path.read_text(errors="replace"))

    def sub(m):
        name = m.group(1).strip()
        p = path.parent / (name if name.endswith(".tex") else name + ".tex")
        return expand_inputs(p, seen) if p.exists() else m.group(0)

    return re.sub(r"\\(?:input|include)\{([^}]+)\}", sub, tex)


def pdf_text(path):
    if not shutil.which("pdftotext"):
        raise SystemExit("pdftotext is missing. Mac: brew install poppler. Ubuntu: apt install poppler-utils")
    r = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True)
    if r.returncode or not r.stdout.strip():
        raise SystemExit(f"could not read text from {path}; is it a scanned PDF?")
    return r.stdout


def clean_pdf(text):
    """Drop margin line numbers and running heads, which break sentences and quotes."""
    text = re.sub(r"^[ \t]*\d{3}[ \t]*$\n?", "", text, flags=re.M) if len(re.findall(r"^[ \t]*\d{3}[ \t]*$", text, re.M)) > 100 else text
    # small capitals come out as "I NTRODUCTION"; join them on lines that are all capitals
    text = re.sub(r"^[^a-z\n]*[A-Z] [A-Z]{2,}[^a-z\n]*$", lambda m: re.sub(r"\b([A-Z]) (?=[A-Z]{2,})", r"\1", m.group(0)), text, flags=re.M)
    return re.sub(r"^[ \t\f]*(?:Under review as a|Published as a) (?:conference|workshop) paper at .*$\n?", "", text, flags=re.M)


def shorten(text, limit=140000):
    """Very long papers: keep the start, which holds the main text, and say what was cut."""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n\n[The last {len(text) - limit} characters, usually appendix, were cut to save space. Do not report anything as missing if it could be there.]"


def load(path):
    path = Path(path)
    if path.suffix == ".tex":
        return expand_inputs(path)
    if path.suffix == ".pdf":
        return clean_pdf(pdf_text(path))
    return path.read_text(errors="replace")


def pdf_pages(path):
    """Total pages, and the page the reference list starts on."""
    pages = pdf_text(path).split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    ref = next((i + 1 for i in range(len(pages) - 1, -1, -1)
                if re.search(r"^\s*(\d+\.?\s+)?(R\s?eferences|B\s?ibliography)\s*$", pages[i], re.M | re.I)), None)
    return len(pages), ref


def measure(path, pdf=None):
    """Counts a program can get right. Everything else is left to the model."""
    path = Path(path)
    text = load(path)
    m = {"source": path.name, "words": len(re.findall(r"[A-Za-z]{2,}", text))}
    if path.suffix == ".tex":
        body = text.split(r"\begin{document}")[-1]
        m["tables"] = len(re.findall(r"\\begin\{(?:table|longtable)\*?\}", body))
        m["figures"] = len(re.findall(r"\\begin\{(?:figure|wrapfigure)\*?\}", body))
        m["equations"] = len(re.findall(r"\\begin\{(?:equation|align|gather)\*?\}", body))
        m["cited_works"] = len({k.strip() for g in re.findall(r"\\(?:text|paren|auto|foot|full|super)?cite\w*\*?(?:\[[^\]]*\])*\{([^}]+)\}", body)
                                for k in g.split(",")})
        caps = " ".join(re.findall(r"\\caption\{(.{0,600})", body, re.S))
    else:
        m["tables"] = len(set(re.findall(r"^\s*Table\s+(\d+)\s*(?:[:.|]|$)", text, re.M)))
        m["figures"] = len(set(re.findall(r"^\s*(?:Figure|Fig\.)\s+(\d+)\s*(?:[:.|]|$)", text, re.M)))
        caps = " ".join(re.findall(r"^\s*Table\s+\d+\s*(?:[:.|]|$).{0,300}", text, re.M))
    m["ablation_table"] = bool(re.search(r"ablat", caps, re.I))
    m["mentions_ablation"] = bool(re.search(r"ablat", text, re.I))
    m["error_bar_words"] = sorted({w.lower() for w in re.findall(
        r"confidence interval|error bars?|standard (?:error|deviation)|Wilson|bootstrap|\\pm|±", text, re.I)})
    m["seed_mentions"] = [s.strip().replace("\n", " ") for s in re.findall(r"[^.\n]{0,60}\bseeds?\b[^.\n]{0,60}", text)][:6]
    pdf = pdf or (path if path.suffix == ".pdf" else None)
    if pdf:
        m["pages_total"], m["references_start_page"] = pdf_pages(pdf)
    return m


LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st", "\u00ad": ""})


def norm_text(s):
    """Loose form for quote matching: letters and digits only, LaTeX commands removed."""
    s = re.sub(r"\\(?:cite|ref|eqref|label)\w*\*?(?:\[[^\]]*\])*\{[^}]*\}", " ", s)
    s = re.sub(r"\\[A-Za-z]+\*?", " ", s)
    s = s.translate(LIGATURES)
    s = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", s)
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def quote_found(quote, haystack_norm):
    """True if the quote is in the paper. '...' may join pieces; every piece must match."""
    parts = [norm_text(p) for p in re.split(r"\.\.\.|…|\[\.\.\.\]", quote)]
    parts = [p for p in parts if p]
    return bool(parts) and sum(map(len, parts)) >= 12 and all(p in haystack_norm for p in parts)
