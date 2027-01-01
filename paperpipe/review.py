"""The review stages. Output keeps the field names of the review this was modelled on."""
import hashlib, json, re, statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import calibrate, checks, refs
from .ingest import load, measure, norm_text, quote_found, shorten
from .llm import atomic_write

HERE = Path(__file__).parent
SEV = ("fatal", "major", "minor")
FINDING = {"title": str, "text": str, "quote": str, "where": str, "severity": SEV, "fix": str, "effort": str}
STRENGTH = {"text": str, "quote": str}


def prompt(name):
    return (HERE / "prompts" / f"{name}.md").read_text()


def lessons(role):
    """Points earlier versions missed on papers with real reviews. See `paperpipe learn`."""
    f = HERE / "prompts" / "lessons.json"
    mine = [x["text"] for x in json.loads(f.read_text())["lessons"] if x["role"] == role] if f.exists() else []
    return "\n\nEarlier versions of you got these wrong. Check them:\n" + "\n".join(f"- {x}" for x in mine) if mine else ""


def references(paper, bib, runner, base, look_up=refs.look_up_all, log=print):
    """Read the reference list, then look every entry up without a model."""
    if bib:
        found = refs.parse_bib(bib, checks.cite_keys(paper))
    else:
        section = refs.reference_section(paper)
        found = runner.json("1-refs", base, f"{block('reference_list', section)}\n\n{prompt('refs_extract')}", {
            "references": [{"key": str, "title": str, "author": str, "year": str}]})["references"] if section else []
    f = runner.dir / "lookup.json"
    key = hashlib.sha256(json.dumps(found, sort_keys=True).encode()).hexdigest()
    if f.exists():
        try:
            saved = json.loads(f.read_text())
            if isinstance(saved, dict) and saved.get("key") == key and isinstance(saved.get("data"), list):
                return saved["data"]
        except (ValueError, OSError):
            pass
    data = look_up(found, log=log)
    atomic_write(f, json.dumps({"key": key, "data": data}, indent=1, ensure_ascii=False))
    return data


def after(work, as_of):
    """True if a paper came out after the date the review is judged at. work: {year, url}."""
    as_of = str(as_of or "")
    ym = re.match(r"(\d{4})(?:-(\d{2}))?", as_of)
    if not ym:
        return False
    cut_y, cut_m = int(ym.group(1)), int(ym.group(2) or 12)
    url = str(work.get("url") or "")
    m = re.search(r"(?:arxiv\.org/\S*?|arxiv:)(\d\d)(\d\d)\.\d{4,5}", url, re.I)
    if m and 1 <= int(m[2]) <= 12:
        return (2000 + int(m[1]), int(m[2])) > (cut_y, cut_m)
    year = re.search(r"\d{4}", str(work.get("year") or ""))
    return bool(year) and int(year[0]) > cut_y


def settle(lookup, existence):
    """The web check overrides the program where it looked. Nothing is called missing on the program's word alone."""
    out = {x["key"]: {"entry": f"{x['key']}: {x['title']}", "status": x["status"], "note": x["note"] or x["url"]} for x in lookup}
    for e in existence:
        words = refs.plain(e["entry"])
        tokens = set(words.split())
        key = next((x["key"] for x in lookup if (
            (refs.plain(x["key"]) and (refs.plain(x["key"]) == words or (len(refs.plain(x["key"])) >= 3 and refs.plain(x["key"]) in tokens)))
            or (len(refs.plain(x["title"])) > 15 and refs.plain(x["title"]) in words)
        )), None)
        if key:
            out[key].update(status=e["status"], note=e["note"])
        elif e["status"] != "ok":
            out[e["entry"]] = dict(e)
    for x in lookup:
        if x["status"] in ("not_found", "mismatch") and out[x["key"]]["note"] == (x["note"] or x["url"]):
            out[x["key"]].update(status="not_checked", note=f"program lookup: {x['status'].replace('_', ' ')} ({x['note']}); not confirmed by a web search")
    return list(out.values())


def block(tag, body):
    if not isinstance(body, str):
        body = json.dumps(body, indent=1, ensure_ascii=False)
    # Neutralize embedded closing tags so untrusted paper text cannot break out of its block.
    safe = re.sub(rf"</\s*{re.escape(tag)}\s*>", f"</{tag}_in_text>", body, flags=re.I)
    return f"<{tag}>\n{safe}\n</{tag}>"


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
            if v.get("corrected_quote") and v["corrected_quote"].strip():
                f["quote"] = v["corrected_quote"]
            if v.get("corrected_text") and v["corrected_text"].strip():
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
    has_fatal = any(f["severity"] == "fatal" for f in findings)
    clamped = []
    for s in samples:
        c = {k: min(5 if k == "confidence_1to5" else 10, max(1, s[k])) for k in keys}
        if has_fatal:
            c["rigor"] = min(c["rigor"], 4)
        clamped.append(c)
    out = {k: statistics.median(c[k] for c in clamped) for k in keys}
    avgs = [statistics.mean(c[k] for k in keys[:3]) for c in clamped]
    return out, round(statistics.mean(out[k] for k in keys[:3]), 1), [round(min(avgs), 1), round(max(avgs), 1)]


def recommend(samples):
    """Majority recommendation; ties break conservatively to reject."""
    acc = sum(s["recommendation"] == "accept" for s in samples)
    rej = len(samples) - acc
    return ("accept" if acc > rej else "reject"), {"accept": acc, "reject": rej}


def readiness(findings, moderator, problems, references, support=()):
    """What still blocks submission, in plain words. Empty means nothing the pipeline can see."""
    out = [f"{f['id']} ({f['severity']}): {f['title']}" for f in findings if f["severity"] != "minor"]
    out += [f"{p['check']}: {p['detail']}" for p in problems if p["level"] == "must fix"]
    if moderator["verdict"] != "likely to post":
        bad = ", ".join(r["rule"] for r in moderator["rules"] if r["verdict"] != "pass")
        out.append(f"arXiv screen: {moderator['verdict']}" + (f" ({bad})" if bad else ""))
    out += [f"reference {r['entry']}: {r['status'].replace('_', ' ')}" for r in references if r["status"] in ("not_found", "mismatch")]
    out += [f"citation {c['entry']}: the source contradicts the sentence citing it" for c in support if c["verdict"] == "contradicts"]
    return out


def review(paper_path, runner, venue, pdf=None, evidence=None, previous=None, score_runs=3, workers=4,
           category="cs.LG", look_up=refs.look_up_all, as_of=None, log=print):
    paper = load(paper_path)
    full = paper
    bib = checks.bib_text(paper_path, paper)
    paper_norm = norm_text(paper)
    counts = measure(paper_path, pdf)
    problems = checks.run(paper_path)
    base = prompt("base")
    paper = shorten(paper)
    ctx = [block("paper", paper), block("venue_profile", venue), block("measured_format", counts)]
    if bib:
        ctx.insert(1, block("bibliography", bib))
    if as_of:
        ctx.append(block("judged_as_of", f"{as_of}. Judge the paper as a reviewer would have on that date. Work that first appeared later is not a gap, a missing citation or a missing baseline."))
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
        ask = f"{ctx}\n\n{p['role']}\n{p['job']}{lessons(name)}\n\n{prompt('finding')}"
        if name == "experimentalist":
            shape["design_check"] = [{"item": str, "status": ("ok", "problem", "not_applicable"), "note": str}]
            shape["reproduce"] = {"hardware": str, "time_and_cost": str, "software_and_data": str, "missing": [str], "smallest_check": str,
                                  "verdict": ("easy", "possible with effort", "not possible from the paper")}
            ask += "\n" + prompt("design") + "\n" + prompt("reproduce")
        return runner.json(f"2-{name}", base, ask, shape)

    def prior():
        return runner.json("2-prior", base, f"{ctx}\n\n{prompt('prior')}{lessons('prior')}\n\n{prompt('finding')}", {
            "findings": [FINDING], "strengths": [STRENGTH], "prior": [{"title": str, "year": str, "url": str, "same": str, "differs": str,
            "cited": bool, "overlap": ("same method", "same setup", "same finding", "related")}]}, web=True)

    def cite_check():
        return runner.json("2-references", base, f"{ctx}\n\n{block('lookup', [x for x in lookup if x['status'] != 'ok'])}\n\n{prompt('references')}", {
            "existence": [{"entry": str, "status": ("ok", "mismatch", "not_found"), "note": str}],
            "support": [{"entry": str, "claim": str, "verdict": ("supports", "partly", "wrong source", "contradicts", "unclear"), "note": str, "url": str}]}, web=True)

    log("1. references, then six readers, each working alone")
    lookup = references(full, bib, runner, base, look_up, log)
    with ThreadPoolExecutor(workers) as ex:
        mod, pri, cit = ex.submit(moderate), ex.submit(prior), ex.submit(cite_check)
        raw = dict(zip(team, ex.map(persona, team)))
        moderator, raw["prior"], cited = mod.result(), pri.result(), cit.result()
    refs_out = settle(lookup, cited["existence"])
    similar = raw["prior"].pop("prior")
    if as_of:
        similar = [x for x in similar if not after(x, as_of)]
        raw["prior"]["findings"] = [f for f in raw["prior"]["findings"] if not any(after({"url": u, "year": ""}, as_of) for u in re.findall(r"\S*arxiv\.org/\S+|arxiv:\d{4}\.\d{4,5}", f["text"] + " " + f["fix"], re.I))]
    design, reproduce = raw["experimentalist"].pop("design_check"), raw["experimentalist"].pop("reproduce")
    for c in cited["support"]:
        c["claim_found"] = quote_found(c["claim"], paper_norm)

    log("2. merge, then try to refute each finding")
    merged = runner.json("3-merge", base, f"{block('reviewer_findings', raw)}\n\n{prompt('merge')}", {
        "findings": [{"id": str, **FINDING, "sources": [str]}], "strengths": [STRENGTH]})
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
    score_prompt = prompt("score") + lessons("score")
    q_grounded = (f"{ctx}\n\n{block('verified_findings', science)}\n\n{block('reading_problems', [f for f in kept if f not in science])}\n\n"
                  f"{block('strengths', strengths)}\n\n{score_prompt}")
    q_direct = (f"{ctx}\n\n{score_prompt}\n\nYou are an independent referee reading the paper directly without seeing other reviewers' findings. "
                "Weigh strengths and weaknesses on your own against this venue's bar.")
    shape = {"recommendation": ("accept", "reject"), "rigor": float, "novelty": float, "clarity_impact": float, "confidence_1to5": float, "why": str}

    def score(i):
        # Hybrid scoring (MARF-style): when 3+ referees run, referee 1 scores directly from the manuscript
        # to reduce negative anchoring, while the remaining referees score with the verified audit list.
        if score_runs >= 3 and i == 0:
            return runner.json("5-score-1", base, f"{q_direct}\n\nYou are referee 1.", shape)
        return runner.json(f"5-score-{i + 1}", base, f"{q_grounded}\n\nYou are referee {i + 1}.", shape)

    def chair():
        return runner.json("6-chair", base, f"{ctx}\n\n{block('verified_findings', kept)}\n\n{prompt('chair')}", {
            "title": str, "paper_type": str, "summary": str, "central_claim": str,
            "claims": [{"claim": str, "support": ("strong", "partial", "none")}], "missing_experiment": str,
            "format_audit": {"ablation_table": str, "teaser_figure": str, "error_bars": str, "verdict_vs_norms": str},
            "venue_fit": {"verdict": ("good", "partial", "poor"), "reasoning": str},
            "what_would_move_to_accept": [{"change": str, "effort": str, "fixes": [str]}]})

    with ThreadPoolExecutor(workers) as ex:
        end = ex.submit(chair)
        samples = list(ex.map(score, range(score_runs)))
        end = end.result()
    scores, avg, spread = combine_scores(samples, kept)
    rec, votes = recommend(samples)
    perspectives = ["independent" if (score_runs >= 3 and i == 0) else "audit-grounded" for i in range(score_runs)]

    recheck = None
    if previous:
        log("4. check the earlier review's points")
        old = {k: previous[k] for k in ("weaknesses", "missing_experiment", "blocking") if k in previous} or previous
        recheck = runner.json("7-recheck", base, f"{ctx}\n\n{block('earlier_review', old)}\n\n{block('new_findings', kept)}\n\n{prompt('recheck')}", {
            "earlier": [{"weakness": str, "status": ("fixed", "partly", "open"), "quote": str, "left": str, "matches": [str]}], "new": [str]})
        for e in recheck["earlier"]:
            if e["status"] == "fixed" and not quote_found(e["quote"], paper_norm):
                e["status"], e["left"] = "open", "marked fixed, but the quote given as proof is not in the paper"

    prob, note = calibrate.probability(avg, venue["name"])
    return {
        "title": end["title"], "paper_type": end["paper_type"], "venue": venue["name"],
        "source": {"file": Path(paper_path).name, "sha256": hashlib.sha256(full.encode()).hexdigest()[:16]},
        "blocking": readiness(kept, moderator, problems, refs_out, cited["support"]),
        "summary": end["summary"], "central_claim": end["central_claim"], "claims": end["claims"],
        "strengths": [s["text"] for s in strengths],
        "weaknesses": kept,
        "missing_experiment": end["missing_experiment"],
        "design_check": design, "arxiv_screen": moderator, "program_checks": problems, "references": refs_out,
        "citation_support": cited["support"], "similar_work": similar, "reproduce": reproduce,
        "format_audit": {**end["format_audit"], "measured": counts, "norm_notes": checks.norm_notes(counts, venue)},
        "venue_fit": end["venue_fit"],
        "scores": scores, "avg_score": avg, "score_spread": spread, "recommendation": rec, "score_votes": votes,
        "score_perspectives": perspectives, "score_reasons": [s["why"] for s in samples],
        "accept_probability_pct": prob, "calibration_note": note,
        "what_would_move_to_accept": end["what_would_move_to_accept"],
        "recheck": recheck, "dropped_findings": dropped,
    }


def to_markdown(r):
    """The short report. Everything else stays in review.json."""
    s, a = r["scores"], r["arxiv_screen"]
    serious = [f for f in r["weaknesses"] if f["severity"] != "minor"]
    minor = [f for f in r["weaknesses"] if f["severity"] == "minor"]
    n_ref = len(r.get("score_reasons") or []) or 3
    L = [f"# {r['title']}", "",
         f"**{'Not ready' if r['blocking'] else 'Nothing blocking found'}** for {r['venue']}. "
         f"Score {r['avg_score']}/10 (rigor {s['rigor']:g}, novelty {s['novelty']:g}, clarity {s['clarity_impact']:g}; "
         f"{n_ref} referees ranged {r['score_spread'][0]} to {r['score_spread'][1]}). They lean {r['recommendation']}. arXiv screen: {a['verdict']}."]
    if r["accept_probability_pct"] is not None:
        L.append(f"Accept probability {r['accept_probability_pct']}%. {r['calibration_note']}")
    if r.get("summary"):
        L += ["", "## Summary", r["summary"]]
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
        if "prior" in f["sources"] and "http" in f["text"] + f["fix"] + f.get("check", ""):
            L += ["*Uses web search. Open the paper it names before you cite it or act on this.*", ""]
    if minor:
        L += [f"## Minor ({len(minor)})"] + [f"- {f['id']} {f['title']}. {f['fix']}" for f in minor] + [""]
    gaps = [x for x in r["design_check"] if x["status"] == "problem"]
    if gaps:
        L += ["## Experiment design gaps"] + [f"- {x['item']}: {x['note']}" for x in gaps] + [""]
    if r["similar_work"]:
        L += ["## Who did something similar"]
        L += [f"- [{x['title']}]({x['url']}) ({x['year']}, {x['overlap']}{'' if x['cited'] else ', **not cited**'}). Shared: {x['same']} New here: {x['differs']}" for x in r["similar_work"]] + [""]
    p = r["reproduce"]
    L += ["## What it takes to reproduce", f"**{p['verdict'].capitalize()}.**", f"- Hardware: {p['hardware']}", f"- Time and cost: {p['time_and_cost']}",
          f"- Software and data: {p['software_and_data']}", f"- Not given in the paper: {'; '.join(p['missing']) or 'nothing found'}",
          f"- Cheapest useful check: {p['smallest_check']}", ""]
    vf, fa = r.get("venue_fit"), r.get("format_audit")
    if vf or fa:
        L += ["## Venue fit and format audit"]
        if vf:
            L.append(f"- Venue fit: **{vf['verdict']}**. {vf['reasoning']}")
        if fa:
            L.append(f"- Format audit: ablation table {fa['ablation_table']}, teaser figure {fa['teaser_figure']}, error bars {fa['error_bars']}. {fa['verdict_vs_norms']}")
            if fa.get("norm_notes"):
                L.append("- Compared with venue norms: " + "; ".join(fa["norm_notes"]))
        L.append("")
    L += ["## arXiv screen", f"What a moderator would take from the abstract: {a['takeaway']}", ""]
    L += [f"- {x['rule'].replace('_', ' ')}: **{x['verdict']}**. {x['why']}" for x in a["rules"] if x["verdict"] != "pass"]
    L += [f"- First fix: {a['first_fix']}"]
    bad = [x for x in r["references"] if x["status"] in ("not_found", "mismatch")]
    left = sum(x["status"] == "not_checked" for x in r["references"])
    L += ["", "## Automatic checks"] + [f"- {p['level']}: {p['check']}. {p['detail']}" for p in r["program_checks"]]
    L += [f"- reference {x['status'].replace('_', ' ')}: {x['entry']}. {x['note']}" for x in bad]
    L += [f"- citation {c['verdict']}: {c['entry']}. Paper says: \"{c['claim']}\". Source: {c['note']} {c['url']}" for c in r["citation_support"] if c["verdict"] in ("partly", "wrong source", "contradicts")]
    L += [f"- citations read at the source: {len(r['citation_support'])}, {sum(c['verdict'] == 'supports' for c in r['citation_support'])} support the sentence"]
    L += [f"- references: {len(r['references'])} listed, {len(bad)} with a problem, {left} not checked"]
    L += ["", "## Missing experiment", r["missing_experiment"], "", "## Strengths"] + [f"- {x}" for x in r["strengths"]]
    return "\n".join(L) + "\n"
