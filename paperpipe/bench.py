"""Test the reviewer on papers that have real reviews and decisions, and learn from what it missed.

A set file is a JSON list: {paper_id, title, decision, avg_score, scores, human_reviews: [{strengths, weaknesses, questions, rating}]}.
PDFs sit in a folder as <paper_id>.pdf."""
import json, re, statistics
from pathlib import Path

from .ingest import clean_pdf, pdf_text
from .llm import LimitError, LLMError, atomic_write
from .review import block, load_venue, prompt, review, to_markdown

BLOCK = ("openreview.net", "api.openreview.net", "api2.openreview.net")
KINDS = ("novelty", "baselines", "breadth of experiments", "ablation", "statistics", "correctness", "theory", "clarity",
         "reproducibility", "cost", "significance", "motivation", "other")


_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_AFFIL_LINE_RE = re.compile(
    r"(?:^\s*\d+\s*\n+)?^\s*(?:\d+\s+(?:University of|Institute of|Max Planck|ELLIS Institute|Department of|School of|"
    r"Google|DeepMind|Meta AI|Microsoft Research|Sakana AI|ETH Zurich|MIT|Stanford|UC Berkeley|CMU)\b[^\n]*$\n?"
    r"|(?:University of|Institute of|Max Planck|ELLIS Institute|Department of|School of)\b[^\n]{0,120}\s+\d+\s+[A-Z][^\n]{0,80}$\n?)",
    re.M,
)
_CORR_FOLLOW_RE = re.compile(
    r"^(?:[ \t]*|[ \t]*\d+[ \t]*|[ \t]*(?:to:?|and|or|,|;|∗|\*)[ \t]*|[^\n]*"
    + _EMAIL_RE.pattern
    + r"[^\n]*)$",
    re.I,
)


def _strip_standalone_correspondence(text):
    lines = text.splitlines(keepends=True)
    out = []
    i = 0
    while i < len(lines):
        if re.match(r"^\s*[∗*†‡§]?\s*Correspondence\s*$", lines[i]):
            i += 1
            while i < len(lines) and _CORR_FOLLOW_RE.match(lines[i].rstrip("\r\n")):
                i += 1
            continue
        out.append(lines[i])
        i += 1
    return "".join(out)


def blind_text(text, title, log=print):
    """Strip authors, emails, affiliations, venue lines, repo URLs, and acknowledgments without touching body prose or references."""
    # Support both standalone ("Abstract\n...") and inline ("Abstract— ...") headings.
    ab = re.search(r"^\s*#*\s*Abstract(?:\s*(?:—|--|–|:|\.)\s*|\s*$)", text, re.M | re.I)
    if ab:
        text = f"# {title}\n\nAbstract\n{text[ab.end():]}"
    else:
        intro = re.search(r"^\s*(?:1|I)\.?\s+Introduction\b", text, re.M | re.I)
        text = f"# {title}\n\n{text[intro.start():]}" if intro else f"# {title}\n\n{text}"

    # Never modify anything from the final References heading onward.
    ref_match = None
    for ref_match in re.finditer(r"^\s*(?:\d+\.?\s+)?(?:R\s?EFERENCES|References|Bibliography)\s*$", text, re.M):
        pass
    body, refs_part = (text[:ref_match.start()], text[ref_match.start():]) if ref_match else (text, "")

    body = re.sub(r"^\s*(?:Anonymous authors?|Paper under double-blind review)\s*$\n?", "", body, flags=re.M | re.I)
    body = re.sub(r"^\s*arXiv:\d{4}\.\d{4,5}(?:v\d+)?\s*\[[^\]]+\][^\n]*$\n?", "", body, flags=re.M | re.I)
    # Full venue headers/footers only (case-sensitive; never match bare first words).
    body = re.sub(
        r"^\s*(?:Under review|Published|Accepted|To appear|Appearing|Presented)\s+"
        r"(?:as a |at |in )(?:the\s+)?(?:conference|workshop|journal|proceedings|"
        r"ICLR|NeurIPS|ICML|AAAI|ACL|EMNLP|CVPR|ICCV|ECCV|COLM|AISTATS|UAI)[^\n]*$\n?",
        "", body, flags=re.M,
    )
    body = re.sub(
        r"^\s*(?:Preprint\.\s*Under review[^\n]*|Proceedings of the \d+(?:st|nd|rd|th)?\s+(?:International\s+)?Conference[^\n]*)$\n?",
        "", body, flags=re.M,
    )
    body = re.sub(
        r"^\s*(?:ICLR|NeurIPS|ICML|AAAI|ACL|EMNLP|CVPR|ICCV|ECCV|COLM|AISTATS|UAI)\s+20\d{2}\s+"
        r"(?:Workshop|Conference|Main|Track|Poster|Oral|Spotlight|Submission)[^\n]*$\n?",
        "", body, flags=re.M,
    )
    body = _strip_standalone_correspondence(body)
    body = re.sub(r"^[^\n]*\bCorrespondence(?:\s+to)?\s*:[^\n]*$\n?", "", body, flags=re.M)
    body = re.sub(r"^\s*[∗*†‡§]?\s*Equal contribution[^\n]*$\n?", "", body, flags=re.M)
    body = re.sub(r"Work (?:partially |partly )?done (?:during|while)[^.\n]*\.?[ \t]*", "", body)
    # Strip standalone email / author-email footnote lines without touching metrics like pass@20.
    body = re.sub(
        r"^\s*(?:[∗*†‡§\d]\s*)*[^\n]{0,60}[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}[^\n]{0,40}$\n?",
        lambda m: "" if len(m.group(0).strip()) <= 140 else m.group(0), body, flags=re.M,
    )
    # Strip numbered/footnote affiliation lines within the first 12,000 characters of body.
    head, tail = body[:12000], body[12000:]
    head = _AFFIL_LINE_RE.sub("", head)
    body = head + tail
    # Redact identifying repo URLs, including URLs wrapped across a newline after '/' or '-'.
    body = re.sub(
        r"https?://(?:www\.)?(?:github\.com|gitlab\.com|huggingface\.co)/(?:[^\s)\]>]*[/-]\s*\n\s*[^\s)\]>]+|[^\s)\]>]+)",
        "[redacted-url]", body, flags=re.I,
    )
    # Stop Acknowledgements removal at the first reference-style entry or major section heading.
    body = re.sub(
        r"^\s*(?:ACKNOWLEDGE?MENTS?|Acknowledge?ments?)\s*$.*?"
        r"(?=^\s*(?:REPRODUCIBILITY.*|ETHICS.*|APPENDIX.*|Appendix.*|(?:\[\d+\]\s+)?[A-Z][A-Za-z'\-]+,\s+[A-Z]\.)|\Z)",
        "", body, flags=re.M | re.S,
    )
    emails = _EMAIL_RE.findall(body)
    if emails and log:
        log(f"  warning: email still present after blinding: {', '.join(emails[:3])}")
    return body + refs_part


def blind(pdf, title, log=print):
    """The paper without authors, running heads or acknowledgments, which can give away the decision."""
    return blind_text(clean_pdf(pdf_text(pdf)), title, log=log)


def ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    out = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in order[i:j + 1]:
            out[k] = (i + j) / 2
        i = j + 1
    return out


def spearman(a, b):
    if len(a) < 3:
        return None
    ra, rb = ranks(a), ranks(b)
    ma, mb = statistics.mean(ra), statistics.mean(rb)
    va, vb = sum((x - ma) ** 2 for x in ra), sum((y - mb) ** 2 for y in rb)
    return round(sum((x - ma) * (y - mb) for x, y in zip(ra, rb)) / (va * vb) ** .5, 2) if va and vb else None


def compare(rev, human, runner, stage="8-compare"):
    """Match real reviewers' points to the tool's findings. The paper is not shown."""
    mine = [{k: f[k] for k in ("id", "title", "text", "severity")} for f in rev["weaknesses"]]
    mine += [{"id": f"G{i}", "title": x["item"], "text": x["note"], "severity": "gap"} for i, x in enumerate(rev["design_check"], 1) if x["status"] == "problem"]
    real = [{k: h.get(k, "") for k in ("strengths", "weaknesses", "questions", "rating")} for h in human]
    return runner.json(stage, prompt("base"), f"{block('real_reviews', real)}\n\n{block('tool_findings', mine)}\n\n{prompt('compare')}", {
        "points": [{"point": str, "kind": KINDS, "raised_by": float, "weight": ("main", "side"), "match": ("full", "partly", "none"), "ids": [str]}],
        "tool_only": [{"id": str, "view": ("fair", "nitpick", "contradicted by reviewers")}]})


def row(p, rev, cmp):
    main = [x for x in cmp["points"] if x["weight"] == "main"]
    shared = [x for x in cmp["points"] if x["raised_by"] >= 2]
    hit = lambda xs: sum(x["match"] != "none" for x in xs)
    used = {i for x in cmp["points"] if x["match"] != "none" for i in x["ids"]}
    ids = [f["id"] for f in rev["weaknesses"]]
    dropped = rev.get("dropped_findings") or []
    quote_dropped = sum("quote is not in the paper" in str(d.get("why_dropped", "")) for d in dropped)
    cit_bad = sum(r.get("status") in ("not_found", "mismatch") for r in (rev.get("references") or []))
    return {"paper_id": p["paper_id"], "title": p["title"], "split": p.get("split", "dev"), "real_decision": p["decision"], "real_score": round(p["avg_score"], 2), "real_scores": p["scores"],
            "tool_score": rev["avg_score"], "tool_says": rev["recommendation"], "fatal": sum(f["severity"] == "fatal" for f in rev["weaknesses"]),
            "major": sum(f["severity"] == "major" for f in rev["weaknesses"]), "findings": len(ids), "dropped_findings": len(dropped),
            "quote_dropped": quote_dropped, "citation_problems": cit_bad, "main_points": len(main), "main_found": hit(main),
            "shared_points": len(shared), "shared_found": hit(shared), "findings_shared_with_reviewers": sum(i in used for i in ids),
            "missed": [{k: x[k] for k in ("point", "kind", "raised_by")} for x in main if x["match"] == "none"],
            "nitpicks": [x["id"] for x in cmp["tool_only"] if x["view"] == "nitpick"], "contradicted": [x["id"] for x in cmp["tool_only"] if x["view"] != "nitpick" and x["view"] != "fair"]}


def _summary_core(rows):
    acc = lambda r: r["real_decision"].lower().startswith("accept")
    a, b = [r["tool_score"] for r in rows if acc(r)], [r["tool_score"] for r in rows if not acc(r)]
    pairs = [(x > y) + .5 * (x == y) for x in a for y in b]
    tot = lambda k: sum(r.get(k, 0) for r in rows)
    tp = sum(r["tool_says"] == "accept" and acc(r) for r in rows)
    pred_acc = sum(r["tool_says"] == "accept" for r in rows)
    band = lambda t: (f"{sum(acc(r) for r in rows if r['tool_score'] >= t)}/{sum(r['tool_score'] >= t for r in rows)}"
                      if any(r["tool_score"] >= t for r in rows) else None)
    kept_n = tot("findings")
    qdrop_n = tot("quote_dropped")
    nit_n = sum(len(r.get("nitpicks", [])) for r in rows)
    out = {"papers": len(rows), "decision_agrees": sum((r["tool_says"] == "accept") == acc(r) for r in rows),
           "tool_accepts": pred_acc, "accept_precision": round(tp / pred_acc, 2) if pred_acc else None,
           "accept_recall": round(tp / len(a), 2) if a else None,
           "auc": round(statistics.mean(pairs), 2) if pairs else None,
           "score_order_vs_reviewers": spearman([r["tool_score"] for r in rows], [r["real_score"] for r in rows]),
           "mean_score_accepted": round(statistics.mean(a), 2) if a else None, "mean_score_rejected": round(statistics.mean(b), 2) if b else None,
           "accepted_at_score_ge_6": band(6.0), "accepted_at_score_ge_7": band(7.0),
           "main_points_found": f"{tot('main_found')}/{tot('main_points')}", "points_by_2_or_more_found": f"{tot('shared_found')}/{tot('shared_points')}",
           "tool_findings_also_raised_by_reviewers": f"{tot('findings_shared_with_reviewers')}/{kept_n}",
           "quote_drop_rate": round(qdrop_n / (kept_n + qdrop_n), 2) if (kept_n + qdrop_n) else 0.0,
           "nitpick_rate": round(nit_n / kept_n, 2) if kept_n else 0.0}
    miss = {}
    for r in rows:
        for m in r["missed"]:
            miss.setdefault(m["kind"], []).append(r["paper_id"])
    out["missed_by_kind"] = {k: len(v) for k, v in sorted(miss.items(), key=lambda kv: -len(kv[1]))}
    return out


def summary(rows):
    splits = {r.get("split", "dev") for r in rows}
    if "dev" in splits and "test" in splits:
        return {
            "pooled": False,
            "papers": len(rows),
            "note": "dev and test splits are reported separately and not pooled",
            "by_split": {sp: _summary_core([r for r in rows if r.get("split", "dev") == sp]) for sp in ("dev", "test")},
        }
    return _summary_core(rows)


def run(set_file, pdfs, out, make_runner, venue="iclr-main", only=None, tag="", log=print):
    """One paper after another. Stops cleanly at the usage limit; the same command continues."""
    out = Path(out)
    rows = []
    for p in json.loads(Path(set_file).read_text()):
        if only and p["paper_id"] not in only:
            continue
        d = out / f"{p['paper_id']}{tag}"
        d.mkdir(parents=True, exist_ok=True)
        pdf_path = Path(pdfs) / f"{p['paper_id']}.pdf"
        paper = d / "paper.md"
        if not paper.exists():
            paper.write_text(blind(pdf_path, p["title"]))
        log(f"\n== {p['paper_id']}{tag} {p['title'][:70]}")
        try:
            rn = make_runner(d)
            if (d / "review.json").exists():
                rev = json.loads((d / "review.json").read_text())
            else:
                rev = review(paper, rn, load_venue(venue), pdf=pdf_path if pdf_path.exists() else None, as_of=p.get("as_of"), log=log)
                atomic_write(d / "review.json", json.dumps(rev, indent=1, ensure_ascii=False))
                atomic_write(d / "review.md", to_markdown(rev))
            r = row(p, rev, compare(rev, p["human_reviews"], rn))
        except LimitError as e:
            log(f"\nstopped at the usage limit, {len(rows)} papers done. Run the same command later. {e}")
            break
        except (LLMError, SystemExit) as e:
            log(f"  skipped: {e}")
            continue
        atomic_write(d / "row.json", json.dumps(r, indent=1, ensure_ascii=False))
        rows.append(r)
        log(f"  tool {r['tool_score']} {r['tool_says']} | real {r['real_score']} {r['real_decision']} | main points {r['main_found']}/{r['main_points']}")
    done = {"summary": summary(rows) if rows else {}, "rows": rows}
    atomic_write(out / f"bench{tag}.json", json.dumps(done, indent=1, ensure_ascii=False))
    return done


def learn(rows, runner, folder, today):
    """Turn misses seen on two or more dev papers into short rules, and keep every miss on file.
    Papers marked split=='test' are excluded so test sets stay untouched."""
    dev_rows = [r for r in rows if r.get("split", "dev") != "test"]
    folder = Path(folder)
    log_file, lessons_file = folder / "misses.jsonl", Path(__file__).parent / "prompts" / "lessons.json"
    old = [json.loads(x) for x in log_file.read_text().splitlines() if x.strip()] if log_file.exists() else []
    known = {(x["paper_id"], x["point"]) for x in old}
    new = [{"date": today, "paper_id": r["paper_id"], **m} for r in dev_rows for m in r["missed"] if (r["paper_id"], m["point"]) not in known]
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write(log_file, "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in old + new))
    current = json.loads(lessons_file.read_text())["lessons"] if lessons_file.exists() else []
    got = runner.json(f"9-learn-{today}", prompt("base"), f"{block('misses', old + new)}\n\n{block('current_lessons', current)}\n\n{prompt('learn')}", {
        "lessons": [{"role": ("experimentalist", "auditor", "reader", "prior", "score"), "text": str, "papers": [str]}]})["lessons"]
    seen = {x["paper_id"] for x in old + new}
    kept = [{**x, "papers": sorted(set(x["papers"]) & seen)} for x in got]
    kept = [x for x in kept if len(x["papers"]) >= 2][:10]
    atomic_write(lessons_file, json.dumps({"updated": today, "lessons": kept}, indent=1, ensure_ascii=False) + "\n")
    return kept
