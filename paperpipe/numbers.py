"""Find numbers in a draft that the experiment log does not contain."""
import re

NUM = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d+)?%?(?![\w])")


def clean(tex):
    tex = re.sub(r"\\(?:cite|ref|eqref|label|includegraphics|url|href|input|bibliography|usepackage|documentclass"
                 r"|cmidrule|setlength|renewcommand|vspace|hspace|begin|end|definecolor|multicolumn)\w*\*?"
                 r"(?:\([^)]*\))?(?:\[[^\]]*\])*(?:\{[^}]*\})+", " ", tex)
    return tex.replace("{,}", ",").replace(r"\,", "").replace(r"\%", "%").replace("--", " ").replace("−", "-")


def entries(text):
    """Return distinct (float_val, raw, is_pct, places) entries in order of first appearance."""
    seen, out = set(), []
    for m in NUM.finditer(clean(text)):
        raw = m.group(0)
        s = raw.strip("+-%").replace(",", "")
        if not s or s == ".":
            continue
        v = float(s)
        is_pct = "%" in raw
        places = len(s.split(".")[1]) if "." in s else 0
        key = (v, is_pct, places)
        if key not in seen:
            seen.add(key)
            out.append((v, raw, is_pct, places))
    return out


def values(text):
    out = {}
    for v, raw, _, _ in entries(text):
        out.setdefault(v, raw)
    return out


def unsupported(draft, log, ignore_below=11):
    """Numbers in the draft with no match in the log. A match may be rounded, or a
    percentage of a fraction. Small whole numbers are skipped (counts, section numbers)."""
    known = [v for v, _, _, _ in entries(log)]
    bad = []
    for v, raw, is_pct, places in entries(draft):
        if v == int(v) and v < ignore_below and not is_pct:
            continue
        tol = 0.5 * 10 ** -places + 1e-9
        ok = any(abs(k - v) <= (tol if places else 1e-9) for k in known)
        if not ok and is_pct:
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
