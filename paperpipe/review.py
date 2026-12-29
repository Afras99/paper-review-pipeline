"""The review stages. Output keeps the field names of the review this was modelled on."""
import hashlib, json, statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import calibrate
from .ingest import load, measure, norm_text, quote_found

HERE = Path(__file__).parent
SEV = ("fatal", "major", "minor")
FINDING = {"title": str, "text": str, "quote": str, "where": str, "severity": SEV, "fix": str, "effort": str}
STRENGTH = {"text": str, "quote": str}


def prompt(name):
    return (HERE / "prompts" / f"{name}.md").read_text()


def block(tag, body):
    if not isinstance(body, str):
        body = json.dumps(body, indent=1, ensure_ascii=False)
    return f"<{tag}>\n{body}\n</{tag}>"


def load_venue(name):
    p = Path(name) if str(name).endswith(".json") else HERE.parent / "venues" / f"{name}.json"
    if not p.exists():
        have = sorted(x.stem for x in (HERE.parent / "venues").glob("*.json"))
        raise SystemExit(f"unknown venue {name!r}. Have: {', '.join(have)}")
    return json.loads(p.read_text())


def apply_verdicts(findings, verdicts, paper_norm):
    """Apply the defender's verdicts. A finding with no quote in the paper never survives."""
    by_id = {v["id"]: v for v in verdicts}
    kept, dropped = [], []
    for f in findings:
        v = by_id.get(f["id"])
        f = dict(f)
        if v:
            f["check"] = v["reason"]
            if v.get("corrected_quote"):
                f["quote"] = v["corrected_quote"]
            if v.get("corrected_text"):
                f["text"] = v["corrected_text"]
            if v["verdict"] == "drop":
                dropped.append({**f, "why_dropped": v["reason"]})
                continue
            # the defender may lower a severity, never raise it
            if SEV.index(v["severity"]) > SEV.index(f["severity"]):
                f["severity"] = v["severity"]
        else:
            f["check"] = "the checking pass gave no verdict"
        if not quote_found(f["quote"], paper_norm):
            dropped.append({**f, "why_dropped": "its quote is not in the paper"})
            continue
        kept.append(f)
    kept.sort(key=lambda f: SEV.index(f["severity"]))
    return kept, dropped


def combine_scores(samples, findings):
    keys = ("rigor", "novelty", "clarity_impact", "confidence_1to5")
    out = {k: statistics.median(s[k] for s in samples) for k in keys}
    out = {k: min(5 if k == "confidence_1to5" else 10, max(1, v)) for k, v in out.items()}
    if any(f["severity"] == "fatal" for f in findings):
        out["rigor"] = min(out["rigor"], 4)
    avgs = [statistics.mean(s[k] for k in keys[:3]) for s in samples]
    return out, round(statistics.mean(out[k] for k in keys[:3]), 1), [round(min(avgs), 1), round(max(avgs), 1)]


def review(paper_path, runner, venue, pdf=None, evidence=None, passes=None, score_runs=3, workers=4, log=print):
    paper = load(paper_path)
    paper_norm = norm_text(paper)
    counts = measure(paper_path, pdf)
    base = prompt("base")
    ctx = [block("paper", paper), block("venue_profile", venue), block("measured_format", counts)]
    if evidence:
        ctx.append(block("author_evidence_notes", evidence))
    ctx = "\n\n".join(ctx)

    log("1. claims ledger")
    ledger = runner.json("1-claims", base, f"{ctx}\n\n{prompt('claims')}", {
        "title": str, "paper_type": str, "summary": str, "central_claim": str,
        "claims": [{"id": str, "claim": str, "quote": str, "support": ("strong", "partial", "none")}],
        "experiments": [{"name": str}], "own_caveats": []})

    spec = json.loads((HERE / "prompts" / "passes.json").read_text())
    names = passes or list(spec)
    log(f"2. {len(names)} separate passes")

    def one(name):
        q = (f"{ctx}\n\n{block('claims_ledger', ledger['claims'])}\n\nYour focus, and only this: "
             f"{spec[name]['focus']}\n\n{prompt('finding_format')}")
        return name, runner.json(f"2-{name}", base, q, {"strengths": [STRENGTH], "findings": [FINDING]},
                                 web=spec[name].get("web", False))

    with ThreadPoolExecutor(workers) as ex:
        raw = dict(ex.map(one, names))

    log("3. merge")
    merged = runner.json("3-merge", base, f"{block('pass_results', raw)}\n\n{prompt('merge')}", {
        "findings": [{"id": str, **FINDING, "sources": []}], "strengths": [STRENGTH]})
    for f in merged["findings"]:
        f["quote_found"] = quote_found(f["quote"], paper_norm)

    log("4. try to refute each finding")
    verdicts = runner.json("4-verify", base, f"{ctx}\n\n{block('findings', merged['findings'])}\n\n{prompt('verify')}", {
        "verdicts": [{"id": str, "verdict": ("keep", "downgrade", "drop"), "severity": SEV, "reason": str}]})
    kept, dropped = apply_verdicts(merged["findings"], verdicts["verdicts"], paper_norm)
    strengths = [s for s in merged["strengths"] if quote_found(s["quote"], paper_norm)]

    log(f"5. score {score_runs} times")
    # rigor and novelty are scored on scientific findings; presentation is shown apart
    science = [f for f in kept if set(f.get("sources", [])) != {"presentation"}]
    style = [f for f in kept if f not in science]
    q = (f"{ctx}\n\n{block('verified_findings', science)}\n\n{block('presentation_findings', style)}\n\n"
         f"{block('strengths', strengths)}\n\n{prompt('score')}")
    shape = {"rigor": float, "novelty": float, "clarity_impact": float, "confidence_1to5": float, "why": str}

    def score(i):
        return runner.json(f"5-score-{i + 1}", base, f"{q}\n\nScoring run {i + 1}.", shape)

    with ThreadPoolExecutor(workers) as ex:
        samples = list(ex.map(score, range(score_runs)))
    scores, avg, spread = combine_scores(samples, kept)

    log("6. closing parts")
    end = runner.json("6-synthesis", base, f"{ctx}\n\n{block('verified_findings', kept)}\n\n{prompt('synthesis')}", {
        "missing_experiment": str,
        "format_audit": {"ablation_table": str, "teaser_figure": str, "error_bars": str, "verdict_vs_norms": str},
        "venue_fit": {"verdict": ("good", "partial", "poor"), "reasoning": str},
        "what_would_move_to_accept": [{"change": str, "effort": str, "fixes": []}]})

    prob, note = calibrate.probability(avg, venue["name"])
    return {
        "title": ledger["title"], "paper_type": ledger["paper_type"], "venue": venue["name"],
        "source": {"file": Path(paper_path).name, "sha256": hashlib.sha256(paper.encode()).hexdigest()[:16]},
        "summary": ledger["summary"], "central_claim": ledger["central_claim"],
        "strengths": [s["text"] for s in strengths],
        "weaknesses": kept,
        "missing_experiment": end["missing_experiment"],
        "format_audit": {**end["format_audit"], "measured": counts},
        "venue_fit": end["venue_fit"],
        "scores": scores, "avg_score": avg, "score_spread": spread, "score_reasons": [s["why"] for s in samples],
        "accept_probability_pct": prob, "calibration_note": note,
        "what_would_move_to_accept": end["what_would_move_to_accept"],
        "claims_ledger": ledger["claims"],
        "dropped_findings": dropped,
    }


def to_markdown(r):
    s = r["scores"]
    prob = "not given" if r["accept_probability_pct"] is None else f"{r['accept_probability_pct']}%"
    L = [f"# Review: {r['title']}", "",
         f"Judged as: **{r['venue']}**. Average score **{r['avg_score']}/10** "
         f"(rigor {s['rigor']:g}, novelty {s['novelty']:g}, clarity and impact {s['clarity_impact']:g}; "
         f"confidence {s['confidence_1to5']:g}/5; runs ranged {r['score_spread'][0]} to {r['score_spread'][1]}).",
         f"Accept probability: **{prob}**. {r['calibration_note']}", "",
         "## Central claim", r["central_claim"], "", "## What to change, best value first"]
    for i, c in enumerate(r["what_would_move_to_accept"], 1):
        L.append(f"{i}. {c['change']} *Effort: {c['effort']}. Fixes {', '.join(c['fixes']) or 'none listed'}.*")
    L += ["", "## What is wrong"]
    minor = [f for f in r["weaknesses"] if f["severity"] == "minor"]
    for f in r["weaknesses"]:
        if f["severity"] == "minor":
            continue
        L += [f"### {f['id']} ({f['severity']}): {f['title']}", f["text"], "",
              f"> {' '.join(f['quote'].split())}", "", f"Where: {f['where']}. Fix: {f['fix']} Effort: {f['effort']}.", ""]
    if minor:
        L += [f"### Minor points ({len(minor)}; full text in review.json)"]
        L += [f"- {f['id']} {f['title']}. Fix: {f['fix']}" for f in minor] + [""]
    L += ["## Missing experiment", r["missing_experiment"], "", "## Strengths"]
    L += [f"- {x}" for x in r["strengths"]]
    fa = r["format_audit"]
    L += ["", "## Format", f"Ablation table {fa['ablation_table']}, teaser figure {fa['teaser_figure']}, "
          f"error bars {fa['error_bars']}. {fa['verdict_vs_norms']}", "",
          "## Venue fit", f"**{r['venue_fit']['verdict']}**. {r['venue_fit']['reasoning']}", "", "## Claims and support",
          "| Claim | Support |", "|---|---|"]
    L += [f"| {c['claim'].replace('|', '/')} | {c['support']} |" for c in r["claims_ledger"]]
    if r["dropped_findings"]:
        L += ["", "## Raised, then dropped after checking"]
        L += [f"- {f['title']}: {f['why_dropped']}" for f in r["dropped_findings"]]
    return "\n".join(L) + "\n"
