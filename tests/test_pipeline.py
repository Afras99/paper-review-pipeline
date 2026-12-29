import json, re, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from paperpipe import calibrate, checks
from paperpipe.cli import main
from paperpipe.draft import better, draft
from paperpipe.ingest import load, measure, norm_text, quote_found
from paperpipe.llm import LLMError, Manual, Runner, extract_json
from paperpipe.numbers import unsupported, untraced
from paperpipe.review import apply_verdicts, combine_scores, load_venue, readiness, review, to_markdown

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

    def __init__(self, score=5, screen="at risk"):
        self.calls, self.score, self.screen = [], score, screen

    def __call__(self, stage, system, prompt, web=False):
        self.calls.append((stage, web))
        if stage == "1-moderator":
            d = {"takeaway": "t", "verdict": self.screen, "first_fix": "f", "rules": [{"rule": "finished", "verdict": "risk", "why": "w"}]}
        elif stage.startswith("2-"):
            d = {"strengths": [], "findings": [F]}
            if stage == "2-experimentalist":
                d["design_check"] = [{"item": "ablation", "status": "problem", "note": "three changes at once"}, {"item": "seeds", "status": "ok", "note": ""}]
            if stage == "2-expert":
                d["references"] = [{"entry": "A 2020", "status": "ok", "note": "u"}, {"entry": "Ghost 2025", "status": "not_found", "note": "two searches"}]
        elif stage == "3-merge":
            d = {"findings": [{"id": "F1", **F, "sources": ["experimentalist"]},
                              {"id": "F2", **F, "quote": "words that are not in the paper", "sources": ["auditor"]},
                              {"id": "F3", **F, "sources": ["auditor"]},
                              {"id": "F4", **F, "severity": "fatal", "sources": ["reader"]}],
                 "strengths": [{"text": "clear", "quote": "The proposer collapses"}, {"text": "fake", "quote": "never written here"}]}
        elif stage == "4-advocate":
            d = {"verdicts": [{"id": "F1", "verdict": "keep", "severity": "fatal", "reason": "stands"},
                              {"id": "F2", "verdict": "keep", "severity": "major", "reason": "stands"},
                              {"id": "F3", "verdict": "drop", "severity": "minor", "reason": "duplicate"},
                              {"id": "F4", "verdict": "downgrade", "severity": "minor", "reason": "small"}]}
        elif stage.startswith("5-"):
            d = {"rigor": 4, "novelty": self.score, "clarity_impact": 6, "confidence_1to5": 4, "why": "w"}
        elif stage == "6-chair":
            d = {"title": "T", "paper_type": "analysis", "summary": "s", "central_claim": "c", "claims": [{"claim": "x", "support": "partial"}],
                 "missing_experiment": "m", "venue_fit": {"verdict": "good", "reasoning": "r"},
                 "format_audit": {"ablation_table": "absent", "teaser_figure": "absent", "error_bars": "absent", "verdict_vs_norms": "v"},
                 "what_would_move_to_accept": [{"change": "seeds", "effort": "3 runs", "fixes": ["F1"]}]}
        elif stage == "7-recheck":
            d = {"earlier": [{"weakness": "seed", "status": "open", "quote": "", "left": "seeds", "matches": ["F1"]},
                             {"weakness": "length", "status": "fixed", "quote": "text that is not there at all", "left": "", "matches": []}], "new": []}
        elif stage == "d1-outline":
            d = {"title_options": ["T"], "central_claim": "c", "claim_evidence": [], "figures": [], "literature_queries": [], "gaps": ["seeds"],
                 "sections": [{"name": "Results", "purpose": "p", "bullets": []}]}
        elif stage == "d2-literature":
            d = {"papers": [{"key": "a2020x", "title": "A", "authors": ["A B"], "year": 2020, "url": "https://example.org/a", "says": "s", "relation": "r"},
                            {"key": "nolink", "title": "N", "authors": ["C D"], "year": 2020, "url": "", "says": "s", "relation": "r"}], "threads": []}
        elif stage.startswith("d3-"):
            d = {"latex": r"\section{Results} We ran a single seed. The proposer collapses at 0.196 \citep{a2020x}.", "notes_for_author": ["n"],
                 "numbers": [{"value": "0.196", "log_line": "score 0.196"}]}
        elif stage.startswith("d5-"):
            d = {"latex": r"\section{Results} We ran a single seed. The proposer collapses at 0.777 \citep{ghost}.", "worklog": [], "numbers": []}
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
        self.assertEqual([f["id"] for f in r["weaknesses"]], ["F1", "F4"])
        self.assertEqual(r["weaknesses"][0]["severity"], "major", "the defender must not raise severity")
        self.assertEqual({f["id"] for f in r["dropped_findings"]}, {"F2", "F3"})
        self.assertEqual(r["strengths"], ["clear"])
        self.assertEqual(r["avg_score"], 5.0)
        self.assertIsNone(r["accept_probability_pct"])
        self.assertEqual([s for s, web in fake.calls if web], ["2-expert"])
        self.assertIn("F1, major", to_markdown(r))
        self.assertEqual(len(fake.calls), 11)
        self.assertEqual(len(r["blocking"]), 3, r["blocking"])
        self.assertIn("Ghost 2025", " ".join(r["blocking"]))
        self.assertIn("**Not ready**", to_markdown(r))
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
        self.assertEqual(r["history"][1]["hard_problems"],
                         {"numbers_not_in_log": ["0.777"], "numbers_without_a_source_line": [], "unknown_citations": ["ghost"], "too_long": []})
        self.assertIn("a2020x", (self.d / "out" / "references.bib").read_text())
        self.assertNotIn("nolink", (self.d / "out" / "references.bib").read_text())
        self.assertIn("seeds", (self.d / "out" / "TODO.md").read_text())

    def test_better(self):
        ok = {"numbers_not_in_log": [], "unknown_citations": []}
        def r(avg, *sev, screen="at risk"):
            return {"avg_score": avg, "weaknesses": [{"severity": s} for s in sev], "arxiv_screen": {"verdict": screen}}
        self.assertTrue(better(r(5), r(6), ok, ok))
        self.assertFalse(better(r(6), r(5), ok, ok))
        self.assertFalse(better(r(5), r(9, "fatal"), ok, ok))
        self.assertTrue(better(r(5, "major", "major"), r(4.8, "major"), ok, ok), "fewer serious problems beats a small score dip")
        self.assertFalse(better(r(5), r(5, screen="likely declined"), ok, ok))
        self.assertFalse(better(r(5), r(9), ok, {**ok, "unknown_citations": ["x"]}))

    def test_recheck_needs_proof(self):
        r = review(self.d / "p.tex", self.runner(Fake()), load_venue("workshop-short"), previous={"weaknesses": []}, log=self.log)
        self.assertEqual([e["status"] for e in r["recheck"]["earlier"]], ["open", "open"])
        self.assertIn("Since the last review", to_markdown(r))

    def test_ready_when_nothing_blocks(self):
        post = {"verdict": "likely to post", "rules": []}
        self.assertEqual(readiness([{"severity": "minor"}], post, [{"level": "look"}], [{"status": "ok"}]), [])

    def test_program_checks(self):
        bad = TEX.replace("single seed.", r"single seed, see Table \ref{tab:gone}. More seeds is the next step. \todo{x} \includegraphics{nofig}")
        bad = bad.replace("samples.\\end{abstract}", "samples. " + "word " * 400 + r"\end{abstract}").replace(r"\end{document}", r"\bibliography{refs}\end{document}")
        (self.d / "refs.bib").write_text("@article{a2020x, title={A}}")
        (self.d / "bad.tex").write_text(bad)
        got = {c["check"] for c in checks.run(self.d / "bad.tex") if c["level"] == "must fix"}
        self.assertEqual(got, {"broken references", "missing figure file", "citations with no entry", "unfinished marks", "abstract length"})
        self.assertEqual([c for c in checks.run(self.d / "p.tex") if c["level"] == "must fix"], [])

    def test_number_on_the_wrong_result(self):
        log = "baseline step 200 score 0.196\nfix step 200 score 0.169"
        good = [{"value": "0.196", "log_line": "baseline step 200 score 0.196"}]
        self.assertEqual(untraced("the baseline reached 0.196", log, good), [])
        self.assertEqual(untraced("the baseline reached 0.169", log, good), ["0.169"])
        self.assertEqual(untraced("0.169", log, [{"value": "0.169", "log_line": "a line I made up 0.169"}]), ["0.169"])
        self.assertEqual(untraced("0.169", log, [{"value": "0.169", "log_line": "baseline step 200 score 0.196"}]), ["0.169"])

    def test_cli_measure(self):
        self.assertEqual(main(["measure", str(self.d / "p.tex")]), 0)


class TestCheckFalseAlarms(unittest.TestCase):
    def found(self, tex):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "p.tex"
            f.write_text(tex)
            return [x["check"] for x in checks.run(f)]

    def test_todo_macro_alone_is_not_unfinished(self):
        macro = "\\newcommand{\\todo}[1]{\\textcolor{red}{[TODO: #1]}}\n"
        self.assertNotIn("unfinished marks", self.found(macro + "Text."))
        self.assertIn("unfinished marks", self.found(macro + "\\todo{add seeds}"))

    def test_ai_statement_is_quoted(self):
        self.assertIn("AI tools", checks.ai_statement("We ran it.\nAI tools were used for editing this manuscript. The end."))

    def test_naming_a_model_is_not_an_ai_statement(self):
        self.assertIn("AI use statement", self.found("The language model we used has 0.5B parameters."))
        self.assertNotIn("AI use statement", self.found("We used AI assistance for editing the text."))


if __name__ == "__main__":
    unittest.main()
