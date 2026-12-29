"""Find numbers in a draft that the experiment log does not contain."""
import re

NUM = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d+)?%?(?![\w])")


def clean(tex):
    tex = re.sub(r"\\(?:cite|ref|eqref|label|includegraphics|url|href|input|bibliography|usepackage|documentclass"
                 r"|cmidrule|setlength|renewcommand|vspace|hspace|begin|end|definecolor|multicolumn)\w*\*?"
                 r"(?:\([^)]*\))?(?:\[[^\]]*\])*(?:\{[^}]*\})+", " ", tex)
    return tex.replace("{,}", ",").replace(r"\,", "").replace(r"\%", "%").replace("--", " ").replace("−", "-")


def values(text):
    out = {}
    for m in NUM.finditer(clean(text)):
        raw = m.group(0)
        s = raw.strip("+-%").replace(",", "")
        if not s or s == ".":
            continue
        out.setdefault(float(s), raw)
    return out


def unsupported(draft, log, ignore_below=11):
    """Numbers in the draft with no match in the log. A match may be rounded, or a
    percentage of a fraction. Small whole numbers are skipped (counts, section numbers)."""
    known = list(values(log))
    bad = []
    for v, raw in values(draft).items():
        if v == int(v) and v < ignore_below and "%" not in raw:
            continue
        s = raw.strip("+-%").replace(",", "")
        places = len(s.split(".")[1]) if "." in s else 0
        tol = 0.5 * 10 ** -places + 1e-9
        ok = any(abs(k - v) <= (tol if places else 1e-9) for k in known)
        if not ok and "%" in raw:
            ok = any(abs(k - v) <= tol or abs(100 * k - v) <= tol for k in known)
        if not ok:
            bad.append(raw)
    return bad


def untraced(draft, log, sources, ignore_below=11):
    """Numbers in the draft with no source line. A source counts only if its line is in the
    log and holds that number. It makes the writer point at the line, so you can see
    which run a number came from. It cannot tell whether the sentence describes that line correctly."""
    lines = {" ".join(x.split()) for x in log.split("\n") if x.strip()}
    good = []
    for s in sources:
        line = " ".join(str(s.get("log_line", "")).split())
        if line and any(line in x for x in lines) and not unsupported(str(s.get("value", "")), line, ignore_below=0):
            good.append(str(s["value"]))
    return [n for n in unsupported(draft, "\n".join(good), ignore_below) if n not in unsupported(draft, log, ignore_below)]
