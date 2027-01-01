import argparse, datetime, json, shutil, statistics, subprocess, sys
from pathlib import Path

from . import bench, calibrate, checks
from .draft import draft
from .ingest import measure
from .llm import AnthropicAPI, ClaudeCLI, GeminiAPI, LLMError, Manual, OpenAIAPI, Runner
from .review import HERE, load_venue, review, to_markdown

REQUIRED_PROMPTS = (
    "base.md", "personas.json", "finding.md", "design.md", "reproduce.md",
    "moderator.md", "prior.md", "references.md", "refs_extract.md", "merge.md",
    "advocate.md", "score.md", "chair.md", "recheck.md", "compare.md",
    "learn.md", "outline.md", "literature.md", "section.md", "revise.md",
)


def doctor(repo_root=None):
    """Validate local harness, prompt files, venue profiles, calibration files, and git hygiene without calling a model."""
    root = Path(repo_root) if repo_root else HERE.parent
    prompts_dir = HERE / "prompts"
    venues_dir = root / "venues"
    issues, notes = [], []

    if sys.version_info < (3, 9):
        issues.append(f"Python 3.9+ required, found {sys.version.split()[0]}")
    else:
        notes.append(f"ok: Python {sys.version.split()[0]}")

    for tool, why in (("pdftotext", "needed for reading PDFs"), ("claude", "needed for --backend claude; API and --backend manual still work")):
        if shutil.which(tool):
            notes.append(f"ok: {tool} found")
        else:
            notes.append(f"warn: {tool} not found ({why})")

    for name in REQUIRED_PROMPTS:
        p = prompts_dir / name
        if not p.exists():
            issues.append(f"missing prompt file: {name}")
        elif name.endswith(".json"):
            try:
                data = json.loads(p.read_text())
                if name == "personas.json":
                    for k, v in data.items():
                        if not isinstance(v, dict) or not v.get("role") or not v.get("job"):
                            issues.append(f"personas.json entry {k!r} must have role and job")
            except ValueError as e:
                issues.append(f"invalid JSON in {name}: {e}")
    lessons_file = prompts_dir / "lessons.json"
    if lessons_file.exists():
        try:
            d = json.loads(lessons_file.read_text())
            if not isinstance(d.get("lessons"), list):
                issues.append("lessons.json missing 'lessons' list")
        except ValueError as e:
            issues.append(f"invalid JSON in lessons.json: {e}")

    venue_files = sorted(venues_dir.glob("*.json")) if venues_dir.exists() else []
    if not venue_files:
        issues.append("no venue profiles found in venues/")
    for vf in venue_files:
        try:
            v = json.loads(vf.read_text())
            for req in ("name", "bar", "norms"):
                if req not in v:
                    issues.append(f"venue {vf.name} missing {req!r}")
        except ValueError as e:
            issues.append(f"invalid JSON in {vf.name}: {e}")
    notes.append(f"ok: {len(venue_files)} venue profiles checked")

    if calibrate.STORE.exists():
        for cf in sorted(calibrate.STORE.glob("*.json")):
            try:
                c = json.loads(cf.read_text())
                for req in ("a", "b", "mean", "sd", "papers", "accepted"):
                    if req not in c:
                        issues.append(f"calibration {cf.name} missing {req!r}")
            except ValueError as e:
                issues.append(f"invalid JSON in calibration/{cf.name}: {e}")

    if (root / ".git").exists() and shutil.which("git"):
        r = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True)
        if r.returncode == 0:
            leaked = [f for f in r.stdout.splitlines() if f.startswith(("out/", "bench/", "calibration/", "papers/", "drafts/")) or f.endswith(".pdf")]
            if leaked:
                issues.append(f"private files tracked in git: {', '.join(leaked[:5])}")
            else:
                notes.append("ok: git tracking hygiene clean")

    return issues, notes


DEFAULT_MODELS = {
    "claude": "opus",
    "gemini": "gemini-4-carbon",
    "anthropic": "claude-opus-5-6",
    "openai": "gpt-6.2-sol",
    "manual": "manual",
}


def make_runner(a, out, block=()):
    model = a.model or DEFAULT_MODELS[a.backend]
    fast = getattr(a, "fast_model", None)
    base_url = getattr(a, "base_url", None)
    if a.backend == "manual":
        backend = Manual(out / "manual")
    elif a.backend == "gemini":
        backend = GeminiAPI(model=model, fast_model=fast, block=block)
    elif a.backend == "anthropic":
        backend = AnthropicAPI(model=model, fast_model=fast, block=block)
    elif a.backend == "openai":
        backend = OpenAIAPI(model=model, fast_model=fast, base_url=base_url, block=block)
    else:
        backend = ClaudeCLI(model, block=block, fast_model=fast)
    return Runner(backend, out / "stages", f"{a.backend}:{model}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="paperpipe", description="Review and draft research papers.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(s):
        s.add_argument("--out", required=True, type=Path)
        s.add_argument("--backend", choices=["claude", "gemini", "anthropic", "openai", "manual"], default="claude")
        s.add_argument("--model", default=None, help="model name (defaults per backend)")
        s.add_argument("--fast-model", default=None, help="cheaper model for light stages such as 1-refs")
        s.add_argument("--base-url", default=None, help="optional OpenAI-compatible base URL for --backend openai")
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

    s = sub.add_parser("calibrate", help="fit accept probability from a CSV (avg_score,accepted) or bench.json")
    s.add_argument("csv", type=Path, help="CSV with avg_score,accepted or a bench.json file")
    s.add_argument("--venue", required=True)
    s.add_argument("--target-accept-rate", type=float, default=None, help="optional venue accept rate (0.01-0.99) for prior-odds strictness adjustment")
    s.add_argument("--split", choices=["dev", "test"], default=None, help="optional split filter so calibration fits on dev only")

    sub.add_parser("doctor", help="validate prompts, venues, tools and git hygiene; no model used")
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
            path, m = calibrate.build(a.csv, load_venue(a.venue)["name"], a.target_accept_rate, split=a.split)
            bands = ", ".join(f">={b['min_score']:g}: {b['accept_rate_pct']}% ({b['accepted']}/{b['papers']})" for b in m.get("bands", []))
            print(f"{path}: {m['papers']} papers, CV-AUC {m['cv_auc']}, ECE {m['ece']}, Brier {m['brier']}" + (f" | {bands}" if bands else ""))
            if m.get("warning"):
                print(f"WARN: {m['warning']}", file=sys.stderr)
        elif a.cmd == "doctor":
            issues, notes = doctor()
            for n in notes:
                print(n)
            for err in issues:
                print(f"FAIL: {err}", file=sys.stderr)
            return 1 if issues else 0
    except LLMError as e:
        print(f"stopped: {e}", file=sys.stderr)
        return 1
    return 0
