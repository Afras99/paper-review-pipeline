"""The review stages. Output keeps the field names of the mentor review this was modelled on."""
import hashlib, json, re, statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import calibrate, checks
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


def readiness(findings, moderator, problems, references):
    """What still blocks submission, in plain words. Empty means nothing the pipeline can see."""
    out = [f"{f['id']} ({f['severity']}): {f['title']}" for f in findings if f["severity"] != "minor"]
    out += [f"{p['check']}: {p['detail']}" for p in problems if p["level"] == "must fix"]
    if moderator["verdict"] != "likely to post":
        bad = ", ".join(r["rule"] for r in moderator["rules"] if r["verdict"] != "pass")
        out.append(f"arXiv screen: {moderator['verdict']}" + (f" ({bad})" if bad else ""))
    out += [f"reference {r['entry']}: {r['status'].replace('_', ' ')}" for r in references if r["status"] in ("not_found", "mismatch")]
    return out


def review(paper_path, runner, venue, pdf=None, evidence=None, previous=None, score_runs=3, workers=4,
           category="cs.LG", log=print):
    paper = load(paper_path)
    bib = checks.bib_text(paper_path, paper)
    paper_norm = norm_text(paper)
    counts = measure(paper_path, pdf)
    problems = checks.run(paper_path)
    base = prompt("base")
    ctx = [block("paper", paper), block("venue_profile", venue), block("measured_format", counts)]
    if bib:
        ctx.insert(1, block("bibliography", bib))
    if evidence:
        ctx.append(block("author_records", evidence))
    ctx = "\n\n".join(ctx)

    title = re.search(r"\\title\{((?:[^{}]|\{[^{}]*\})*)\}", paper)
    front = {"title": title.group(1) if title else paper.strip()[:300], "abstract": checks.abstract_of(paper) or paper[:2500],
             "category": category, "section_headings": checks.headings(paper), "counts": counts, "program_checks": problems,
             "ai_use_statement": checks.ai_statement(paper) or "none found in the full text"}
    team = json.loads((HERE / "prompts" / "personas.json").read_text())

    def moderate():
        m = runner.json("1-moderator", base, f"{block('submission', front)}\n\n{prompt('moderator')}", {
            "takeaway": str, "verdict": ("likely to post", "at risk", "likely declined"), "first_fix": str,
            "rules": [{"rule": str, "verdict": ("pass", "risk", "fail"), "why": str}]})
        if any(r["verdict"] == "fail" for r in m["rules"]) and m["verdict"] == "likely to post":
            m["verdict"] = "at risk"
        return m

    def persona(name):
        p = team[name]
        shape = {"findings": [FINDING], "strengths": [STRENGTH]}
        ask = f"{ctx}\n\n{p['role']}\n{p['job']}\n\n{prompt('finding')}"
        if name == "expert":
            shape["references"] = [{"entry": str, "status": ("ok", "mismatch", "not_found", "not_checked"), "note": str}]
            ask += ('\nAlso return "references": [{"entry": "first author, year, short title", "status": "ok"|"mismatch"|"not_found"|'
                    '"not_checked", "note": "the URL you opened, and what differs if it does"}]')
        if name == "experimentalist":
            shape["design_check"] = [{"item": str, "status": ("ok", "problem", "not_applicable"), "note": str}]
            ask += "\n" + prompt("design")
        return runner.json(f"2-{name}", base, ask, shape, web=p.get("web", False))

    log("1. moderator and four reviewers, each working alone")
    with ThreadPoolExecutor(workers) as ex:
        mod = ex.submit(moderate)
        raw = dict(zip(team, ex.map(persona, team)))
        moderator = mod.result()
    references = raw["expert"].pop("references")
    design = raw["experimentalist"].pop("design_check")

    log("2. merge, then try to refute each finding")
    merged = runner.json("3-merge", base, f"{block('reviewer_findings', raw)}\n\n{prompt('merge')}", {
        "findings": [{"id": str, **FINDING, "sources": []}], "strengths": [STRENGTH]})
    for f in merged["findings"]:
        f["quote_found"] = quote_found(f["quote"], paper_norm)
        if set(f["sources"]) == {"reader"} and f["severity"] == "fatal":
            f["severity"] = "major"
    verdicts = runner.json("4-advocate", base, f"{ctx}\n\n{block('findings', merged['findings'])}\n\n{prompt('advocate')}", {
        "verdicts": [{"id": str, "verdict": ("keep", "downgrade", "drop"), "severity": SEV, "reason": str}]})
    kept, dropped = apply_verdicts(merged["findings"], verdicts["verdicts"], paper_norm)
    strengths = [s for s in merged["strengths"] if quote_found(s["quote"], paper_norm)]

    log(f"3. {score_runs} separate scores, then the chair")
    science = [f for f in kept if set(f["sources"]) != {"reader"}]
    q = (f"{ctx}\n\n{block('verified_findings', science)}\n\n{block('reading_problems', [f for f in kept if f not in science])}\n\n"
         f"{block('strengths', strengths)}\n\n{prompt('score')}")
    shape = {"rigor": float, "novelty": float, "clarity_impact": float, "confidence_1to5": float, "why": str}

    def score(i):
        return runner.json(f"5-score-{i + 1}", base, f"{q}\n\nYou are referee {i + 1}.", shape)

    def chair():
        return runner.json("6-chair", base, f"{ctx}\n\n{block('verified_findings', kept)}\n\n{prompt('chair')}", {
            "title": str, "paper_type": str, "summary": str, "central_claim": str,
            "claims": [{"claim": str, "support": ("strong", "partial", "none")}], "missing_experiment": str,
            "format_audit": {"ablation_table": str, "teaser_figure": str, "error_bars": str, "verdict_vs_norms": str},
            "venue_fit": {"verdict": ("good", "partial", "poor"), "reasoning": str},
            "what_would_move_to_accept": [{"change": str, "effort": str, "fixes": []}]})

    with ThreadPoolExecutor(workers) as ex:
        end = ex.submit(chair)
        samples = list(ex.map(score, range(score_runs)))
        end = end.result()
    scores, avg, spread = combine_scores(samples, kept)

    recheck = None
    if previous:
        log("4. check the earlier review's points")
        old = {k: previous[k] for k in ("weaknesses", "missing_experiment", "blocking") if k in previous} or previous
        recheck = runner.json("7-recheck", base, f"{ctx}\n\n{block('earlier_review', old)}\n\n{block('new_findings', kept)}\n\n{prompt('recheck')}", {
            "earlier": [{"weakness": str, "status": ("fixed", "partly", "open"), "quote": str, "left": str, "matches": []}], "new": []})
        for e in recheck["earlier"]:
            if e["status"] == "fixed" and not quote_found(e["quote"], paper_norm):
                e["status"], e["left"] = "open", "marked fixed, but the quote given as proof is not in the paper"

    prob, note = calibrate.probability(avg, venue["name"])
    return {
        "title": end["title"], "paper_type": end["paper_type"], "venue": venue["name"],
        "source": {"file": Path(paper_path).name, "sha256": hashlib.sha256(paper.encode()).hexdigest()[:16]},
        "blocking": readiness(kept, moderator, problems, references),
        "summary": end["summary"], "central_claim": end["central_claim"], "claims": end["claims"],
        "strengths": [s["text"] for s in strengths],
        "weaknesses": kept,
        "missing_experiment": end["missing_experiment"],
        "design_check": design, "arxiv_screen": moderator, "program_checks": problems, "references": references,
        "format_audit": {**end["format_audit"], "measured": counts},
        "venue_fit": end["venue_fit"],
        "scores": scores, "avg_score": avg, "score_spread": spread, "score_reasons": [s["why"] for s in samples],
        "accept_probability_pct": prob, "calibration_note": note,
        "what_would_move_to_accept": end["what_would_move_to_accept"],
        "recheck": recheck, "dropped_findings": dropped,
    }


def to_markdown(r):
    """The short report. Everything else stays in review.json."""
    s, a = r["scores"], r["arxiv_screen"]
    serious = [f for f in r["weaknesses"] if f["severity"] != "minor"]
    minor = [f for f in r["weaknesses"] if f["severity"] == "minor"]
    L = [f"# {r['title']}", "",
         f"**{'Not ready' if r['blocking'] else 'Nothing blocking found'}** for {r['venue']}. "
         f"Score {r['avg_score']}/10 (rigor {s['rigor']:g}, novelty {s['novelty']:g}, clarity {s['clarity_impact']:g}; "
         f"referees ranged {r['score_spread'][0]} to {r['score_spread'][1]}). arXiv screen: {a['verdict']}."]
    if r["accept_probability_pct"] is not None:
        L.append(f"Accept probability {r['accept_probability_pct']}%. {r['calibration_note']}")
    L += ["", "## Do these, in this order"]
    for i, c in enumerate(r["what_would_move_to_accept"], 1):
        L.append(f"{i}. {c['change']} *({c['effort']}; {', '.join(c['fixes']) or 'general'})*")
    if r["recheck"]:
        L += ["", "## Since the last review"]
        L += [f"- **{e['status']}**: {e['weakness']}" + (f". Left: {e['left']}" if e["left"] else "") for e in r["recheck"]["earlier"]]
    L += ["", f"## Serious problems ({len(serious)})"]
    for f in serious:
        L += [f"**{f['id']}, {f['severity']}: {f['title']}** ({f['where']})  ", f"{f['text']}  ",
              f"> {' '.join(f['quote'].split())}", "", f"Fix: {f['fix']}", ""]
        if "expert" in f["sources"] and "http" in f["text"] + f["fix"] + f.get("check", ""):
            L += ["*Uses web search. Open the paper it names before you cite it or act on this.*", ""]
    if minor:
        L += [f"## Minor ({len(minor)})"] + [f"- {f['id']} {f['title']}. {f['fix']}" for f in minor] + [""]
    gaps = [x for x in r["design_check"] if x["status"] == "problem"]
    if gaps:
        L += ["## Experiment design gaps"] + [f"- {x['item']}: {x['note']}" for x in gaps] + [""]
    L += ["## arXiv screen", f"What a moderator would take from the abstract: {a['takeaway']}", ""]
    L += [f"- {x['rule'].replace('_', ' ')}: **{x['verdict']}**. {x['why']}" for x in a["rules"] if x["verdict"] != "pass"]
    L += [f"- First fix: {a['first_fix']}"]
    bad = [x for x in r["references"] if x["status"] in ("not_found", "mismatch")]
    left = sum(x["status"] == "not_checked" for x in r["references"])
    L += ["", "## Automatic checks"] + [f"- {p['level']}: {p['check']}. {p['detail']}" for p in r["program_checks"]]
    L += [f"- reference {x['status'].replace('_', ' ')}: {x['entry']}. {x['note']}" for x in bad]
    L += [f"- references: {len(r['references'])} listed, {len(bad)} with a problem, {left} not checked"]
    L += ["", "## Missing experiment", r["missing_experiment"], "", "## Strengths"] + [f"- {x}" for x in r["strengths"]]
    return "\n".join(L) + "\n"
