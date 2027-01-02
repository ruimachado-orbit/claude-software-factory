"""Signals config, autonomy filtering, dedupe, and never-auto-start invariants."""
import os, pathlib, shutil, sys, tempfile, unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
FACTORY = HERE.parent
sys.path.insert(0, str(FACTORY))

TMP = tempfile.mkdtemp(prefix="factory-signals-test-")
os.environ["FACTORY_HOME"] = TMP

import board  # noqa: E402
import constitution as const  # noqa: E402
import signals  # noqa: E402


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


CONST = """---
version: 1
autonomy_level: 2
signals_per_week: 3
allowed_sources: [web, test]
---

# Constitution for demo

## Mission and non-goals

1.1 Mission: demo product.

## Inviolable rules

2.1 MUST keep data local.
2.4 MUST require evidence links for every improvement signal.

## Definition of ready

3.1 Ready work has criteria.

## Evolution policy

4.1 Fixes allowed.
4.2 Features allowed at level 2.
4.3 Modules need level 3.

## Technical, data, privacy and security constraints

5.1 Local only.
"""


class SignalsConfig(unittest.TestCase):
    def setUp(self):
        self.work = pathlib.Path(tempfile.mkdtemp(prefix="sig-work-"))
        (self.work / ".factory").mkdir()
        (self.work / ".factory" / "constitution.md").write_text(CONST, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def test_validate_default_and_example(self):
        self.assertEqual(signals.validate_config(signals.DEFAULT_CONFIG), [])
        example = const.parse_simple_yaml(signals.example_config_text())
        self.assertIsInstance(example, dict)
        self.assertEqual(signals.validate_config(signals._deep_merge(signals.DEFAULT_CONFIG, example)), [])
        cfg_path = self.work / ".factory" / "signals.yaml"
        cfg_path.write_text("""
enabled: true
web:
  enabled: true
  max_rounds: 1
  max_queries_per_round: 4
  max_pages_per_round: 6
  domain_allowlist: [github.com]
  keywords: [agents]
test:
  enabled: false
  functional: []
""", encoding="utf-8")
        loaded = signals.load_config(self.work)
        self.assertTrue(loaded["exists"])
        self.assertEqual(loaded["errors"], [])

    def test_hard_caps(self):
        cfg = signals._deep_merge(signals.DEFAULT_CONFIG, {"web": {"max_rounds": 99}})
        errs = signals.validate_config(cfg)
        self.assertTrue(any("max_rounds" in e for e in errs))


class AutonomyAndDedupe(unittest.TestCase):
    def test_autonomy_filters_types(self):
        cands = [
            {"title": "a", "type": "fix", "evidence": ["http://x"], "summary": "s", "source": "web"},
            {"title": "b", "type": "feature", "evidence": ["http://x"], "summary": "s", "source": "web"},
            {"title": "c", "type": "module", "evidence": ["http://x"], "summary": "s", "source": "web"},
        ]
        kept0, dropped0 = signals.filter_by_autonomy(cands, 0)
        self.assertEqual(kept0, [])
        self.assertEqual(len(dropped0), 3)
        kept1, dropped1 = signals.filter_by_autonomy(cands, 1)
        self.assertEqual([c["type"] for c in kept1], ["fix"])
        kept2, _ = signals.filter_by_autonomy(cands, 2)
        self.assertEqual([c["type"] for c in kept2], ["fix", "feature"])
        kept3, _ = signals.filter_by_autonomy(cands, 3)
        self.assertEqual(len(kept3), 3)

    def test_dedupe_fingerprint(self):
        a = signals.fingerprint("Title", "Summary", ["http://a"])
        b = signals.fingerprint("title", "summary", ["http://a"])
        c = signals.fingerprint("Title", "Other", ["http://a"])
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_weekly_cap(self):
        cands = [{"title": str(i)} for i in range(5)]
        kept, dropped = signals.apply_weekly_cap(cands, cap=2, already=1)
        self.assertEqual(len(kept), 1)
        self.assertEqual(len(dropped), 4)

    def test_url_allow_deny(self):
        self.assertTrue(signals.url_allowed("https://github.com/x/y", ["github.com"], []))
        self.assertFalse(signals.url_allowed("https://evil.example/x", ["github.com"], []))
        self.assertFalse(signals.url_allowed("https://github.com/x", [], ["github.com"]))


class SignalsBoardInvariants(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        pathlib.Path(TMP).mkdir(parents=True)
        board.HOME = pathlib.Path(TMP)
        board.BOARD = board.HOME / "board"
        board.IDEAS = board.BOARD / "ideas"
        board.CARDS = board.BOARD / "cards"
        signals.HOME = board.HOME
        signals.SIGNALS_HOME = board.HOME / "signals"
        signals.DISMISSED = signals.SIGNALS_HOME / "dismissed.json"
        signals.RUN_LOGS = signals.SIGNALS_HOME / "runs"
        self.work = board.HOME / "project"
        self.work.mkdir()
        (self.work / ".factory").mkdir()
        (self.work / ".factory" / "constitution.md").write_text(CONST, encoding="utf-8")
        (self.work / ".factory" / "signals.yaml").write_text(
            "enabled: true\nweb:\n  enabled: true\n  max_rounds: 1\n  keywords: [demo]\ntest:\n  enabled: false\n",
            encoding="utf-8",
        )

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def test_propose_lands_in_signals_with_approve_spec(self):
        card = signals.propose_signal_card({
            "title": "Add retry on timeout",
            "summary": "Competitor docs show retries. Article 2.4 Article 1.1",
            "evidence": ["https://github.com/example/readme"],
            "confidence": 0.7,
            "type": "improvement",
            "source": "web",
            "constitutionArticles": ["2.4", "1.1"],
        }, self.work)
        self.assertEqual(card["column"], "signals")
        self.assertTrue(card["approveSpec"])
        self.assertTrue(card["fromSignal"])
        self.assertIn("auto-discovered", card["tags"])
        self.assertIn("web", card["tags"])

    def test_signals_never_auto_start(self):
        card = signals.propose_signal_card({
            "title": "Fix flaky test",
            "summary": "Log shows flake. Article 2.4",
            "evidence": ["file:///tmp/log.txt"],
            "confidence": 0.9,
            "type": "fix",
            "source": "test",
            "constitutionArticles": ["2.4"],
        }, self.work)
        with self.assertRaises(RuntimeError):
            board.move_card(card["id"], "development", {})
        # Promote then start would require a spec file — promote alone must not start a run.
        promoted = signals.promote_signal_to_todo(card["id"])
        self.assertEqual(promoted["column"], "todo")
        self.assertTrue(promoted["approveSpec"])
        with mock.patch.object(board, "find_claude", return_value="/usr/bin/claude"), \
             mock.patch("board.subprocess.Popen") as popen:
            with self.assertRaises(RuntimeError):
                # No specPath yet on a raw signal promote — start must refuse.
                board.start_factory_run(promoted)
            self.assertFalse(popen.called)

    def test_run_signals_dry_run_and_dedupe(self):
        pages = [{"url": "https://github.com/example/x", "title": "Retry helpers", "snippet": "library"}]

        def fetcher(queries, cfg, workdir):
            return {"pages": pages, "tokens": 10, "cost": 0.01, "error": None}

        def judge(pages, constitution, workdir):
            return [{
                "title": "Adopt retry helper",
                "summary": "Useful for flaky IO. Article 2.4 Article 1.1",
                "evidence": ["https://github.com/example/x"],
                "confidence": 0.8,
                "type": "improvement",
                "source": "web",
                "constitutionArticles": ["2.4", "1.1"],
            }]

        out = signals.run_signals(self.work, source="web", dry_run=True, fetcher=fetcher, judge_fn=judge)
        self.assertTrue(out["ok"])
        self.assertTrue(out["dryRun"])
        self.assertEqual(len(board.list_cards()), 0)

        out2 = signals.run_signals(self.work, source="web", dry_run=False, fetcher=fetcher, judge_fn=judge)
        self.assertEqual(len(out2["proposed"]), 1)
        out3 = signals.run_signals(self.work, source="web", dry_run=False, fetcher=fetcher, judge_fn=judge)
        self.assertEqual(len(out3["proposed"]), 0)
        self.assertTrue(any(d.get("reason") == "duplicate" for d in out3["dropped"]))

    def test_dismiss_remembered(self):
        card = signals.propose_signal_card({
            "title": "Noise",
            "summary": "Not relevant. Article 2.4",
            "evidence": ["https://github.com/example/noise"],
            "type": "improvement",
            "source": "web",
            "constitutionArticles": ["2.4"],
        }, self.work)
        fp = card["fingerprint"]
        signals.dismiss_signal(card["id"], "out of scope")
        self.assertTrue(signals.is_dismissed(fp))
        self.assertEqual(len(board.list_cards()), 0)

    def test_factory_prompt_forces_approve_spec_for_signals(self):
        prompt = board.factory_prompt({
            "title": "From signal",
            "specPath": "/tmp/spec.md",
            "rounds": 2,
            "approveSpec": False,
            "fromSignal": True,
            "tags": ["auto-discovered", "web"],
        })
        self.assertIn("--approve-spec", prompt)

    def test_autonomy_zero_observe_only(self):
        text = CONST.replace("autonomy_level: 2", "autonomy_level: 0")
        (self.work / ".factory" / "constitution.md").write_text(text, encoding="utf-8")

        def fetcher(queries, cfg, workdir):
            return {"pages": [{"url": "https://github.com/x", "title": "t", "snippet": "s"}], "tokens": 0, "error": None}

        def judge(pages, constitution, workdir):
            return [{
                "title": "Should not land",
                "summary": "Article 2.4",
                "evidence": ["https://github.com/x"],
                "type": "fix",
                "source": "web",
                "constitutionArticles": ["2.4"],
            }]

        out = signals.run_signals(self.work, source="web", fetcher=fetcher, judge_fn=judge)
        self.assertEqual(out["run"]["mode"], "observe")
        self.assertEqual(len(board.list_cards()), 0)


if __name__ == "__main__":
    unittest.main()
