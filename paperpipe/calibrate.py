"""Turn a score into an accept probability, only when real decisions back it up."""
import csv, json, math
from pathlib import Path

from .llm import atomic_write

STORE = Path(__file__).parent.parent / "calibration"


def _sigmoid(z):
    z = max(-60.0, min(60.0, z))
    return 1.0 / (1.0 + math.exp(-z))


def fit(rows, steps=5000, lr=0.3, l2=0.01):
    """Logistic regression on one feature. rows: [(score, accepted 0/1)]."""
    mean = sum(s for s, _ in rows) / len(rows)
    sd = math.sqrt(sum((s - mean) ** 2 for s, _ in rows) / len(rows)) or 1.0
    a = b = 0.0
    for _ in range(steps):
        ga = gb = 0.0
        for s, y in rows:
            x = (s - mean) / sd
            e = _sigmoid(a * x + b) - y
            ga += e * x
            gb += e
        a -= lr * (ga / len(rows) + l2 * a)
        b -= lr * gb / len(rows)
    return {"a": a, "b": b, "mean": mean, "sd": sd}


def predict(m, score):
    return _sigmoid(m["a"] * (score - m["mean"]) / m["sd"] + m["b"])


def adjust_prior(p, source_rate, target_rate):
    """Bayes prior-odds adjustment when transferring calibration to a venue with a different accept rate."""
    if not (0 < source_rate < 1 and 0 < target_rate < 1):
        return p
    p = max(1e-6, min(1 - 1e-6, p))
    odds = (p / (1 - p)) * (target_rate / (1 - target_rate)) / (source_rate / (1 - source_rate))
    return odds / (1 + odds)


def auc(rows):
    pos = [s for s, y in rows if y]
    neg = [s for s, y in rows if not y]
    if not pos or not neg:
        return None
    return sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (len(pos) * len(neg))


def cross_validate(rows, folds=5):
    """Deterministic stratified k-fold out-of-sample probabilities."""
    pos = sorted((s, y) for s, y in rows if y)
    neg = sorted((s, y) for s, y in rows if not y)
    k = max(2, min(folds, len(pos), len(neg)))
    buckets = [[] for _ in range(k)]
    for i, r in enumerate(pos):
        buckets[i % k].append(r)
    for i, r in enumerate(neg):
        buckets[i % k].append(r)
    oof = []
    for i in range(k):
        train = [r for j, b in enumerate(buckets) if j != i for r in b]
        m = fit(train)
        for s, y in buckets[i]:
            oof.append((predict(m, s), y))
    return oof


def brier(oof):
    return sum((p - y) ** 2 for p, y in oof) / len(oof)


def ece(oof, bins=5):
    """Expected Calibration Error across equal-width probability bins."""
    n = len(oof)
    total = 0.0
    for i in range(bins):
        lo, hi = i / bins, (i + 1) / bins
        grp = [(p, y) for p, y in oof if (lo <= p <= hi if i == bins - 1 else lo <= p < hi)]
        if grp:
            conf = sum(p for p, _ in grp) / len(grp)
            acc = sum(y for _, y in grp) / len(grp)
            total += (len(grp) / n) * abs(acc - conf)
    return total


def score_bands(rows, thresholds=(5.0, 6.0, 7.0, 8.0)):
    """Empirical accept rates at or above each score threshold."""
    out = []
    for t in thresholds:
        grp = [y for s, y in rows if s >= t]
        if grp:
            out.append({"min_score": t, "papers": len(grp), "accepted": sum(grp),
                        "accept_rate_pct": round(100 * sum(grp) / len(grp))})
    return out


def load_rows(path, split=None):
    """Load [(avg_score, accepted 0/1)] from a CSV or a bench.json file (optionally filtered by split)."""
    path = Path(path)
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text())
        rows = data["rows"] if isinstance(data, dict) and "rows" in data else data
        if split is not None:
            rows = [r for r in rows if r.get("split", "dev") == split]
        return [(float(r["tool_score"]), 1 if str(r["real_decision"]).lower().startswith("accept") else 0) for r in rows]
    with open(path) as f:
        rows = list(csv.DictReader(f))
        if split is not None:
            rows = [r for r in rows if r.get("split", "dev") == split]
        return [(float(r["avg_score"]), int(r["accepted"])) for r in rows]


def build(data_path, venue_name, target_accept_rate=None, split=None):
    rows = load_rows(data_path, split=split)
    good = sum(y for _, y in rows)
    if len(rows) < 40 or min(good, len(rows) - good) < 10:
        raise SystemExit(f"need 40+ papers with 10+ of each outcome; got {len(rows)} with {good} accepted")
    if target_accept_rate is not None and not (0.01 <= target_accept_rate <= 0.99):
        raise SystemExit("target_accept_rate must be between 0.01 and 0.99")
    m = fit(rows)
    oof = cross_validate(rows)
    src_rate = round(good / len(rows), 3)
    warning = (
        f"Calibration set is {round(100 * src_rate)}% accepted (likely balanced/oversampled); "
        "pass --target-accept-rate (e.g. 0.25) for realistic venue probabilities."
        if target_accept_rate is None and src_rate >= 0.40
        else None
    )
    m.update(
        venue=venue_name,
        papers=len(rows),
        accepted=good,
        split=split,
        source_accept_rate=src_rate,
        target_accept_rate=round(target_accept_rate, 3) if target_accept_rate is not None else None,
        warning=warning,
        auc=round(auc(rows), 2),
        cv_auc=round(auc(oof), 2),
        brier=round(brier(oof), 3),
        ece=round(ece(oof), 3),
        bands=score_bands(rows),
    )
    STORE.mkdir(exist_ok=True)
    p = STORE / (slug(venue_name) + ".json")
    atomic_write(p, json.dumps(m, indent=1))
    return p, m


def slug(name):
    return "".join(c if c.isalnum() else "-" for c in name.lower()).strip("-")


def probability(score, venue_name):
    p = STORE / (slug(venue_name) + ".json")
    if not p.exists():
        return None, ("No probability, because this reviewer has not been tested against real decisions "
                      "for this venue. Use the score to compare drafts, not to predict acceptance.")
    m = json.loads(p.read_text())
    prob = predict(m, score)
    adj = ""
    if m.get("target_accept_rate") is not None and m.get("source_accept_rate"):
        prob = adjust_prior(prob, m["source_accept_rate"], m["target_accept_rate"])
        adj = f" Adjusted for a {round(100 * m['target_accept_rate'])}% venue accept rate."
    elif m.get("warning"):
        adj = f" WARNING: {m['warning']}"
    rank_auc = m.get("cv_auc", m["auc"])
    ece_txt = f", ECE {m['ece']}" if "ece" in m else ""
    note = (f"Fitted on {m['papers']} papers with known decisions ({m['accepted']} accepted). "
            f"Out-of-sample AUC {rank_auc}{ece_txt}.{adj}")
    return round(100 * prob), note
