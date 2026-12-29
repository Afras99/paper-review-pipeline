"""Turn a score into an accept probability, only when real decisions back it up."""
import csv, json, math
from pathlib import Path

STORE = Path(__file__).parent.parent / "calibration"


def fit(rows, steps=5000, lr=0.3, l2=0.01):
    """Logistic regression on one feature. rows: [(score, accepted 0/1)]."""
    mean = sum(s for s, _ in rows) / len(rows)
    sd = math.sqrt(sum((s - mean) ** 2 for s, _ in rows) / len(rows)) or 1.0
    a = b = 0.0
    for _ in range(steps):
        ga = gb = 0.0
        for s, y in rows:
            x = (s - mean) / sd
            e = 1 / (1 + math.exp(-(a * x + b))) - y
            ga += e * x
            gb += e
        a -= lr * (ga / len(rows) + l2 * a)
        b -= lr * gb / len(rows)
    return {"a": a, "b": b, "mean": mean, "sd": sd}


def predict(m, score):
    return 1 / (1 + math.exp(-(m["a"] * (score - m["mean"]) / m["sd"] + m["b"])))


def auc(rows):
    pos = [s for s, y in rows if y]
    neg = [s for s, y in rows if not y]
    return sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (len(pos) * len(neg))


def build(csv_path, venue_name):
    with open(csv_path) as f:
        rows = [(float(r["avg_score"]), int(r["accepted"])) for r in csv.DictReader(f)]
    good = sum(y for _, y in rows)
    if len(rows) < 40 or min(good, len(rows) - good) < 10:
        raise SystemExit(f"need 40+ papers with 10+ of each outcome; got {len(rows)} with {good} accepted")
    m = fit(rows)
    m.update(venue=venue_name, papers=len(rows), accepted=good, auc=round(auc(rows), 2))
    STORE.mkdir(exist_ok=True)
    p = STORE / (slug(venue_name) + ".json")
    p.write_text(json.dumps(m, indent=1))
    return p, m


def slug(name):
    return "".join(c if c.isalnum() else "-" for c in name.lower()).strip("-")


def probability(score, venue_name):
    p = STORE / (slug(venue_name) + ".json")
    if not p.exists():
        return None, ("No probability, because this reviewer has not been tested against real decisions "
                      "for this venue. Use the score to compare drafts, not to predict acceptance.")
    m = json.loads(p.read_text())
    return round(100 * predict(m, score)), (
        f"Fitted on {m['papers']} papers with known decisions ({m['accepted']} accepted). "
        f"It ranks an accepted paper above a rejected one {round(100 * m['auc'])}% of the time (AUC {m['auc']}).")
