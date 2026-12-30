"""Test the reviewer on papers that have real reviews and decisions, and learn from what it missed.

A set file is a JSON list: {paper_id, title, decision, avg_score, scores, human_reviews: [{strengths, weaknesses, questions, rating}]}.
PDFs sit in a folder as <paper_id>.pdf."""
import json, re, statistics
from pathlib import Path

from .ingest import clean_pdf, pdf_text
from .llm import LimitError, LLMError
from .review import block, load_venue, prompt, review, to_markdown

BLOCK = ("openreview.net", "api.openreview.net", "api2.openreview.net")
KINDS = ("novelty", "baselines", "breadth of experiments", "ablation", "statistics", "correctness", "theory", "clarity",
         "reproducibility", "cost", "significance", "motivation", "other")


def blind(pdf, title):
    """The paper without authors, running heads or acknowledgments, which can give away the decision."""
    text = clean_pdf(pdf_text(pdf))
    m = re.search(r"^\s*ABSTRACT\s*$", text, re.M | re.I)
    text = f"# {title}\n\nAbstract\n{text[m.end():]}" if m else f"# {title}\n\n{text}"
    text = re.sub(r"^\s*(?:Anonymous authors?|Paper under double-blind review)\s*$\n?", "", text, flags=re.M | re.I)
    return re.sub(r"^\s*(?:ACKNOWLEDGE?MENTS?|Acknowledge?ments?)\s*$.*?(?=^\s*(?:REFERENCES|References|REPRODUCIBILITY.*|ETHICS.*)\s*$)", "", text, flags=re.M | re.S)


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
        "points": [{"point": str, "kind": KINDS, "raised_by": float, "weight": ("main", "side"), "match": ("full", "partly", "none"), "ids": []}],
        "tool_only": [{"id": str, "view": ("fair", "nitpick", "contradicted by reviewers")}]})


def row(p, rev, cmp):
    main = [x for x in cmp["points"] if x["weight"] == "main"]
    shared = [x for x in cmp["points"] if x["raised_by"] >= 2]
    hit = lambda xs: sum(x["match"] != "none" for x in xs)
    used = {i for x in cmp["points"] if x["match"] != "none" for i in x["ids"]}
    ids = [f["id"] for f in rev["weaknesses"]]
    return {"paper_id": p["paper_id"], "title": p["title"], "real_decision": p["decision"], "real_score": round(p["avg_score"], 2), "real_scores": p["scores"],
            "tool_score": rev["avg_score"], "tool_says": rev["recommendation"], "fatal": sum(f["severity"] == "fatal" for f in rev["weaknesses"]),
            "major": sum(f["severity"] == "major" for f in rev["weaknesses"]), "findings": len(ids), "main_points": len(main), "main_found": hit(main),
            "shared_points": len(shared), "shared_found": hit(shared), "findings_shared_with_reviewers": sum(i in used for i in ids),
            "missed": [{k: x[k] for k in ("point", "kind", "raised_by")} for x in main if x["match"] == "none"],
            "nitpicks": [x["id"] for x in cmp["tool_only"] if x["view"] == "nitpick"], "contradicted": [x["id"] for x in cmp["tool_only"] if x["view"] != "nitpick" and x["view"] != "fair"]}


def summary(rows):
    acc = lambda r: r["real_decision"].lower().startswith("accept")
    a, b = [r["tool_score"] for r in rows if acc(r)], [r["tool_score"] for r in rows if not acc(r)]
    pairs = [(x > y) + .5 * (x == y) for x in a for y in b]
    tot = lambda k: sum(r[k] for r in rows)
    out = {"papers": len(rows), "decision_agrees": sum((r["tool_says"] == "accept") == acc(r) for r in rows),
           "tool_accepts": sum(r["tool_says"] == "accept" for r in rows), "auc": round(statistics.mean(pairs), 2) if pairs else None,
           "score_order_vs_reviewers": spearman([r["tool_score"] for r in rows], [r["real_score"] for r in rows]),
           "mean_score_accepted": round(statistics.mean(a), 2) if a else None, "mean_score_rejected": round(statistics.mean(b), 2) if b else None,
           "main_points_found": f"{tot('main_found')}/{tot('main_points')}", "points_by_2_or_more_found": f"{tot('shared_found')}/{tot('shared_points')}",
           "tool_findings_also_raised_by_reviewers": f"{tot('findings_shared_with_reviewers')}/{tot('findings')}"}
    miss = {}
    for r in rows:
        for m in r["missed"]:
            miss.setdefault(m["kind"], []).append(r["paper_id"])
    out["missed_by_kind"] = {k: len(v) for k, v in sorted(miss.items(), key=lambda kv: -len(kv[1]))}
    return out


def run(set_file, pdfs, out, make_runner, venue="iclr-main", only=None, tag="", log=print):
    """One paper after another. Stops cleanly at the usage limit; the same command continues."""
    out = Path(out)
    rows = []
    for p in json.loads(Path(set_file).read_text()):
        if only and p["paper_id"] not in only:
            continue
        d = out / f"{p['paper_id']}{tag}"
        d.mkdir(parents=True, exist_ok=True)
        paper = d / "paper.md"
        if not paper.exists():
            paper.write_text(blind(Path(pdfs) / f"{p['paper_id']}.pdf", p["title"]))
        log(f"\n== {p['paper_id']}{tag} {p['title'][:70]}")
        try:
            rn = make_runner(d)
            if (d / "review.json").exists():
                rev = json.loads((d / "review.json").read_text())
            else:
                rev = review(paper, rn, load_venue(venue), as_of=p.get("as_of"), log=log)
                (d / "review.json").write_text(json.dumps(rev, indent=1, ensure_ascii=False))
                (d / "review.md").write_text(to_markdown(rev))
            r = row(p, rev, compare(rev, p["human_reviews"], rn))
        except LimitError as e:
            log(f"\nstopped at the usage limit, {len(rows)} papers done. Run the same command later. {e}")
            break
        except (LLMError, SystemExit) as e:
            log(f"  skipped: {e}")
            continue
        (d / "row.json").write_text(json.dumps(r, indent=1, ensure_ascii=False))
        rows.append(r)
        log(f"  tool {r['tool_score']} {r['tool_says']} | real {r['real_score']} {r['real_decision']} | main points {r['main_found']}/{r['main_points']}")
    done = {"summary": summary(rows) if rows else {}, "rows": rows}
    (out / f"bench{tag}.json").write_text(json.dumps(done, indent=1, ensure_ascii=False))
    return done


def learn(rows, runner, folder, today):
    """Turn misses seen on two or more papers into short rules, and keep every miss on file."""
    folder = Path(folder)
    log_file, lessons_file = folder / "misses.jsonl", Path(__file__).parent / "prompts" / "lessons.json"
    old = [json.loads(x) for x in log_file.read_text().splitlines()] if log_file.exists() else []
    known = {(x["paper_id"], x["point"]) for x in old}
    new = [{"date": today, "paper_id": r["paper_id"], **m} for r in rows for m in r["missed"] if (r["paper_id"], m["point"]) not in known]
    folder.mkdir(parents=True, exist_ok=True)
    log_file.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in old + new))
    current = json.loads(lessons_file.read_text())["lessons"] if lessons_file.exists() else []
    got = runner.json(f"9-learn-{today}", prompt("base"), f"{block('misses', old + new)}\n\n{block('current_lessons', current)}\n\n{prompt('learn')}", {
        "lessons": [{"role": ("experimentalist", "auditor", "reader", "prior", "score"), "text": str, "papers": []}]})["lessons"]
    seen = {x["paper_id"] for x in old + new}
    kept = [{**x, "papers": sorted(set(x["papers"]) & seen)} for x in got]
    kept = [x for x in kept if len(x["papers"]) >= 2][:10]
    lessons_file.write_text(json.dumps({"updated": today, "lessons": kept}, indent=1, ensure_ascii=False) + "\n")
    return kept
