import json, re, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from paperpipe import calibrate
from paperpipe.cli import main
from paperpipe.draft import better, draft
from paperpipe.ingest import load, measure, norm_text, quote_found
from paperpipe.llm import LLMError, Manual, Runner, extract_json
from paperpipe.numbers import unsupported
from paperpipe.review import apply_verdicts, combine_scores, load_venue, review, to_markdown

TEX = r"""\documentclass{article}\begin{document}
% hidden comment about seeds
\begin{abstract}The proposer collapses in 58 of 60 samples.\end{abstract}
\section{Results} We ran a single seed. Accuracy rose from 0.016 to 0.196 \citep{a2020x, b2021y}.
\begin{table}\caption{Audit counts.}\end{table}
\begin{figure*}\caption{Curves.}\end{figure*}
\end{document}"""

F = {"title": "One seed", "text": "Only one seed.", "quote": "We ran a single seed.", "where": "Results",
     "severity": "major", "fix": "Run three.", "effort": "3 runs"}


class Fake:
    """Answers each stage with fixed JSON and records what it was asked."""

    def __init__(self, score=5):
        self.calls, self.score = [], score

    def __call__(self, stage, system, prompt, web=False):
        self.calls.append((stage, web))
        if stage == "1-claims":
            d = {"title": "T", "paper_type": "analysis", "summary": "s", "central_claim": "c", "experiments": [], "own_caveats": [],
                 "claims": [{"id": "C1", "claim": "collapse", "quote": "58 of 60 samples", "support": "partial"}]}
        elif stage.startswith("2-"):
            d = {"strengths": [], "findings": [F]}
        elif stage == "3-merge":
            d = {"findings": [{"id": "F1", **F, "sources": ["statistics"]},
                              {"id": "F2", **F, "quote": "words that are not in the paper", "sources": ["evidence"]},
                              {"id": "F3", **F, "sources": ["evidence"]}],
                 "strengths": [{"text": "clear", "quote": "The proposer collapses"}, {"text": "fake", "quote": "never written here"}]}
        elif stage == "4-verify":
            d = {"verdicts": [{"id": "F1", "verdict": "keep", "severity": "fatal", "reason": "stands"},
                              {"id": "F2", "verdict": "keep", "severity": "major", "reason": "stands"},
                              {"id": "F3", "verdict": "drop", "severity": "minor", "reason": "duplicate"}]}
        elif stage.startswith("5-"):
            d = {"rigor": 4, "novelty": self.score, "clarity_impact": 6, "confidence_1to5": 4, "why": "w"}
        elif stage == "6-synthesis":
            d = {"missing_experiment": "m", "venue_fit": {"verdict": "good", "reasoning": "r"},
                 "format_audit": {"ablation_table": "absent", "teaser_figure": "absent", "error_bars": "absent", "verdict_vs_norms": "v"},
                 "what_would_move_to_accept": [{"change": "seeds", "effort": "3 runs", "fixes": ["F1"]}]}
        elif stage == "d1-outline":
            d = {"title_options": ["T"], "central_claim": "c", "claim_evidence": [], "figures": [], "literature_queries": [], "gaps": ["seeds"],
                 "sections": [{"name": "Results", "purpose": "p", "bullets": []}]}
        elif stage == "d2-literature":
            d = {"papers": [{"key": "a2020x", "title": "A", "authors": ["A B"], "year": 2020, "url": "https://example.org/a", "says": "s", "relation": "r"},
                            {"key": "nolink", "title": "N", "authors": ["C D"], "year": 2020, "url": "", "says": "s", "relation": "r"}], "threads": []}
        elif stage.startswith("d3-"):
            d = {"latex": r"\section{Results} We ran a single seed. The proposer collapses at 0.196 \citep{a2020x}.", "notes_for_author": ["n"]}
        elif stage.startswith("d5-"):
            d = {"latex": r"\section{Results} We ran a single seed. The proposer collapses at 0.777 \citep{ghost}.", "worklog": []}
        return "Here you go:\n```json\n" + json.dumps(d) + "\n```"


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        (self.d / "p.tex").write_text(TEX)
        self.log = lambda *_: None

    def runner(self, fake):
        return Runner(fake, self.d / "stages", "x", self.log)

    def test_measure(self):
        m = measure(self.d / "p.tex")
        self.assertEqual((m["tables"], m["figures"], m["cited_works"], m["ablation_table"]), (1, 1, 2, False))
        self.assertNotIn("hidden", load(self.d / "p.tex"))

    def test_inputs_are_expanded(self):
        (self.d / "m.tex").write_text(r"A \input{part} B")
        (self.d / "part.tex").write_text("INSIDE")
        self.assertIn("INSIDE", load(self.d / "m.tex"))

    def test_quotes(self):
        n = norm_text("It was a \\emph{very} con-\nvincing result~\\citep{x}, at 14 of 60.")
        self.assertTrue(quote_found("a very convincing result", n))
        self.assertTrue(quote_found("It was a very ... at 14 of 60", n))
        self.assertFalse(quote_found("an unconvincing result overall", n))
        self.assertFalse(quote_found("", n))

    def test_review_end_to_end(self):
        fake = Fake()
        r = review(self.d / "p.tex", self.runner(fake), load_venue("workshop-short"), log=self.log)
        self.assertEqual([f["id"] for f in r["weaknesses"]], ["F1"])
        self.assertEqual(r["weaknesses"][0]["severity"], "major", "the defender must not raise severity")
        self.assertEqual({f["id"] for f in r["dropped_findings"]}, {"F2", "F3"})
        self.assertEqual(r["strengths"], ["clear"])
        self.assertEqual(r["avg_score"], 5.0)
        self.assertIsNone(r["accept_probability_pct"])
        self.assertEqual([s for s, web in fake.calls if web], ["2-novelty"])
        self.assertIn("F1 (major)", to_markdown(r))
        again = Fake()
        review(self.d / "p.tex", self.runner(again), load_venue("workshop-short"), log=self.log)
        self.assertEqual(again.calls, [], "a second run should reuse saved stages")

    def test_fields_match_the_mentor_review(self):
        want = {"title", "paper_type", "summary", "central_claim", "strengths", "weaknesses", "missing_experiment", "format_audit",
                "venue_fit", "scores", "avg_score", "accept_probability_pct", "calibration_note", "what_would_move_to_accept"}
        r = review(self.d / "p.tex", self.runner(Fake()), load_venue("aaai-main"), log=self.log)
        self.assertLessEqual(want, set(r))
        self.assertEqual(set(r["scores"]), {"rigor", "novelty", "clarity_impact", "confidence_1to5"})

    def test_fatal_caps_rigor(self):
        s = [{"rigor": 8, "novelty": 6, "clarity_impact": 6, "confidence_1to5": 9}]
        self.assertEqual(combine_scores(s, [{"severity": "fatal"}])[0]["rigor"], 4)
        self.assertEqual(combine_scores(s, [])[0]["confidence_1to5"], 5)

    def test_verdict_can_fix_a_quote(self):
        n = norm_text(TEX)
        kept, _ = apply_verdicts([{"id": "F1", **F, "quote": "nope nope nope"}],
                                 [{"id": "F1", "verdict": "downgrade", "severity": "minor", "reason": "r", "corrected_quote": "We ran a single seed"}], n)
        self.assertEqual(kept[0]["severity"], "minor")

    def test_bad_json_is_retried_then_fails(self):
        n = []
        def bad(stage, system, prompt, web=False):
            n.append(prompt)
            return "no json"
        with self.assertRaises(LLMError):
            Runner(bad, self.d / "s2", "x", self.log).json("s", "sys", "ask", {"a": str})
        self.assertEqual(len(n), 3)
        self.assertIn("rejected", n[1])
        self.assertEqual(extract_json('x {not} {"a": {"b": 1}} y'), {"a": {"b": 1}})

    def test_manual_backend(self):
        m = Manual(self.d / "man")
        with self.assertRaises(LLMError):
            m("s", "sys", "ask")
        (self.d / "man" / "s.answer.txt").write_text("hi")
        self.assertEqual(m("s", "sys", "ask"), "hi")

    def test_numbers(self):
        log = "rose from 0.0163 to 0.198; 8,096 tokens; share 0.434; 221 programs"
        self.assertEqual(unsupported(r"from .016 to 0.198, 8{,}096 tokens, 43\%, 221 programs, 3 runs \citep{x2024}", log), [])
        self.assertEqual(unsupported("reached 0.35 and 47 programs", log), ["0.35", "47"])

    def test_calibration(self):
        import csv
        f = self.d / "c.csv"
        with open(f, "w", newline="") as h:
            w = csv.writer(h)
            w.writerow(["avg_score", "accepted"])
            w.writerows([(3 + i % 3, 0) for i in range(30)] + [(5 + i % 3, 1) for i in range(30)])
        old, calibrate.STORE = calibrate.STORE, self.d / "cal"
        try:
            _, m = calibrate.build(f, "V")
            self.assertGreater(m["auc"], 0.9)
            self.assertLess(calibrate.probability(3, "V")[0], 30)
            self.assertGreater(calibrate.probability(7, "V")[0], 70)
            f.write_text("avg_score,accepted\n5,1\n")
            with self.assertRaises(SystemExit):
                calibrate.build(f, "V")
        finally:
            calibrate.STORE = old

    def test_draft_rejects_a_revision_with_invented_numbers(self):
        r = draft("idea", "score 0.196", self.runner(Fake()), load_venue("workshop-short"), self.d / "out", log=self.log)
        tex = r["paper"].read_text()
        self.assertIn("0.196", tex)
        self.assertNotIn("0.777", tex)
        self.assertEqual([h["kept"] for h in r["history"]], [True, False])
        self.assertEqual(r["history"][1]["hard_problems"], {"numbers_not_in_log": ["0.777"], "unknown_citations": ["ghost"]})
        self.assertNotIn("nolink", (self.d / "out" / "references.bib").read_text())
        self.assertIn("seeds", (self.d / "out" / "TODO.md").read_text())

    def test_better(self):
        ok = {"numbers_not_in_log": [], "unknown_citations": []}
        a, b = {"avg_score": 5, "weaknesses": []}, {"avg_score": 6, "weaknesses": []}
        self.assertTrue(better(a, b, ok, ok))
        self.assertFalse(better(b, a, ok, ok))
        self.assertFalse(better(a, {"avg_score": 9, "weaknesses": [{"severity": "fatal"}]}, ok, ok))

    def test_cli_measure(self):
        self.assertEqual(main(["measure", str(self.d / "p.tex")]), 0)


if __name__ == "__main__":
    unittest.main()
