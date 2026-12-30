import argparse, datetime, json, statistics, sys
from pathlib import Path

from . import bench, calibrate, checks
from .draft import draft
from .ingest import measure
from .llm import ClaudeCLI, LLMError, Manual, Runner
from .review import load_venue, review, to_markdown


def make_runner(a, out, block=()):
    backend = Manual(out / "manual") if a.backend == "manual" else ClaudeCLI(a.model, block=block)
    return Runner(backend, out / "stages", f"{a.backend}:{a.model}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="paperpipe", description="Review and draft research papers.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(s):
        s.add_argument("--out", required=True, type=Path)
        s.add_argument("--backend", choices=["claude", "manual"], default="claude")
        s.add_argument("--model", default="opus")
        s.add_argument("--workers", type=int, default=4)

    s = sub.add_parser("review", help="review a paper (.tex, .pdf, .md)")
    s.add_argument("paper", type=Path)
    s.add_argument("--venue", default="workshop-short", help="a name in venues/ or a path to a .json")
    s.add_argument("--pdf", type=Path, help="compiled PDF, for page counts when the paper is .tex")
    s.add_argument("--evidence", type=Path, nargs="*", default=[], help="your logs or notes to check claims against")
    s.add_argument("--previous", type=Path, help="an earlier review.json; shows what is fixed and what is open")
    s.add_argument("--category", default="cs.LG", help="arXiv category for the moderator's check")
    s.add_argument("--score-runs", type=int, default=3)
    common(s)

    s = sub.add_parser("draft", help="draft a paper from idea notes and an experiment log")
    s.add_argument("--idea", type=Path, required=True)
    s.add_argument("--log", type=Path, required=True)
    s.add_argument("--bib", type=Path)
    s.add_argument("--venue", default="workshop-short")
    s.add_argument("--rounds", type=int, default=1)
    common(s)

    s = sub.add_parser("bench", help="review papers that have real reviews, and compare")
    s.add_argument("set", type=Path, help="JSON list of papers with their real reviews and decisions")
    s.add_argument("--pdfs", type=Path, required=True)
    s.add_argument("--venue", default="iclr-main")
    s.add_argument("--only", nargs="*", help="paper ids")
    s.add_argument("--tag", default="", help="suffix for a repeat run, for example -b")
    common(s)

    s = sub.add_parser("learn", help="turn misses from a bench run into rules for later reviews")
    s.add_argument("bench", type=Path, help="a bench.json")
    s.add_argument("--records", type=Path, default=Path("bench"))
    common(s)

    s = sub.add_parser("check", help="the program's own checks only; no model used")
    s.add_argument("paper", type=Path)

    s = sub.add_parser("measure", help="count pages, tables and figures; no model used")
    s.add_argument("paper", type=Path)
    s.add_argument("--pdf", type=Path)

    s = sub.add_parser("norms", help="measure a folder of accepted PDFs to build venue norms")
    s.add_argument("folder", type=Path)

    s = sub.add_parser("calibrate", help="fit accept probability from a CSV with avg_score,accepted")
    s.add_argument("csv", type=Path)
    s.add_argument("--venue", required=True)
    a = p.parse_args(argv)

    try:
        if a.cmd == "review":
            a.out.mkdir(parents=True, exist_ok=True)
            ev = "\n\n".join(f"# {e.name}\n{e.read_text()}" for e in a.evidence) or None
            r = review(a.paper, make_runner(a, a.out), load_venue(a.venue), a.pdf, ev,
                       json.loads(a.previous.read_text()) if a.previous else None, a.score_runs, a.workers, a.category)
            (a.out / "review.json").write_text(json.dumps(r, indent=1, ensure_ascii=False))
            (a.out / "review.md").write_text(to_markdown(r))
            print(f"\n{'not ready' if r['blocking'] else 'nothing blocking found'}: average {r['avg_score']}/10, "
                  f"{len(r['blocking'])} blocking, {len(r['weaknesses'])} findings, {len(r['dropped_findings'])} dropped, "
                  f"arXiv screen {r['arxiv_screen']['verdict']}\n{a.out / 'review.md'}")
        elif a.cmd == "draft":
            r = draft(a.idea.read_text(), a.log.read_text(), make_runner(a, a.out), load_venue(a.venue), a.out,
                      a.bib.read_text() if a.bib else None, a.rounds, a.workers)
            print(f"\naverage {r['score']}/10\n{r['paper']}\nRead TODO.md in the same folder first.")
        elif a.cmd == "bench":
            a.out.mkdir(parents=True, exist_ok=True)
            r = bench.run(a.set, a.pdfs, a.out, lambda d: make_runner(a, d, bench.BLOCK), a.venue, a.only, a.tag)
            print(json.dumps(r["summary"], indent=1))
        elif a.cmd == "learn":
            a.out.mkdir(parents=True, exist_ok=True)
            for x in bench.learn(json.loads(a.bench.read_text())["rows"], make_runner(a, a.out), a.records, str(datetime.date.today())):
                print(f"{x['role']}: {x['text']} ({len(x['papers'])} papers)")
        elif a.cmd == "check":
            found = checks.run(a.paper)
            print("\n".join(f"{x['level']}: {x['check']}. {x['detail']}" for x in found) or "no problems found")
        elif a.cmd == "measure":
            print(json.dumps(measure(a.paper, a.pdf), indent=1))
        elif a.cmd == "norms":
            ms = [measure(f) for f in sorted(a.folder.glob("*.pdf"))]
            if not ms:
                raise SystemExit("no PDFs in that folder")
            print(json.dumps({"papers": len(ms), "pages_median": statistics.median(m["pages_total"] for m in ms),
                              "tables_mean": round(statistics.mean(m["tables"] for m in ms), 1),
                              "figures_mean": round(statistics.mean(m["figures"] for m in ms), 1),
                              "papers_with_ablation_table_pct": round(100 * statistics.mean(m["ablation_table"] for m in ms))}, indent=1))
        elif a.cmd == "calibrate":
            path, m = calibrate.build(a.csv, load_venue(a.venue)["name"])
            print(f"{path}: {m['papers']} papers, AUC {m['auc']}")
    except LLMError as e:
        print(f"stopped: {e}", file=sys.stderr)
        return 1
    return 0
