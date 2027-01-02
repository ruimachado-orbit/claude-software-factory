"""Signals routines, migration, hops, duration, autonomy, usage, never-auto-start."""
import json, os, pathlib, shutil, sys, tempfile, time, unittest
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
        self.assertEqual(signals.validate_config(signals.migrate_config({})), [])
        example = const.parse_simple_yaml(signals.example_config_text())
        self.assertIsInstance(example, dict)
        cfg = signals.migrate_config(example)
        self.assertEqual(signals.validate_config(cfg), [])
        self.assertIn("github-top-vs-us", cfg["routines"])

    def test_legacy_2_1_migrates_to_default_routine(self):
        cfg_path = self.work / ".factory" / "signals.yaml"
        cfg_path.write_text("""
enabled: true
schedule:
  cron: "0 9 * * 1"
  cockpit_interval_seconds: 86400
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
        self.assertEqual(loaded["config"]["_migratedFrom"], "2.1-flat")
        self.assertIn("default", loaded["config"]["routines"])
        r = loaded["config"]["routines"]["default"]
        self.assertEqual(r["seeds"]["keywords"], ["agents"])
        self.assertEqual(r["cadence"]["interval_seconds"], 86400)

    def test_hard_caps(self):
        cfg = signals.migrate_config({"routines": {"x": {"max_rounds": 99}}})
        errs = signals.validate_config(cfg)
        self.assertTrue(any("max_rounds" in e for e in errs))

    def test_routines_cli_list_validate(self):
        (self.work / ".factory" / "signals.yaml").write_text(signals.example_config_text(), encoding="utf-8")
        listed = signals.list_routines(self.work)
        self.assertGreaterEqual(len(listed["routines"]), 1)
        with mock.patch("sys.stdout", new_callable=lambda: __import__("io").StringIO()):
            self.assertEqual(signals.main(["--workdir", str(self.work), "routines", "list"]), 0)
            self.assertEqual(signals.main(["--workdir", str(self.work), "routines", "validate"]), 0)
            self.assertEqual(signals.main(["routines", "list", "--workdir", str(self.work)]), 0)
            self.assertEqual(signals.main(["routines", "validate", "--workdir", str(self.work)]), 0)
            self.assertEqual(signals.main(["validate-config", "--workdir", str(self.work)]), 0)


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

    def test_routine_autonomy_capped_by_constitution(self):
        self.assertEqual(signals.effective_autonomy(2, {"max_autonomy": 3}), 2)
        self.assertEqual(signals.effective_autonomy(3, {"max_autonomy": 1}), 1)
        self.assertEqual(signals.effective_autonomy(2, {"max_autonomy": None}), 2)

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


class DivergenceAndBudget(unittest.TestCase):
    def test_enforce_divergence_hops(self):
        pages = [
            {"url": "https://github.com/a", "title": "a", "hop": 0, "hopPath": ["seed:a"]},
            {"url": "https://github.com/b", "title": "b", "hop": 1, "hopPath": ["seed:a", "link:b"]},
            {"url": "https://github.com/c", "title": "c", "hop": 2, "hopPath": ["seed:a", "related:c"]},
            {"url": "https://github.com/d", "title": "d", "hop": 3, "hopPath": ["seed:a", "open:d"]},
            {"url": "https://evil.example/x", "title": "x", "hop": 0, "hopPath": ["seed:x"]},
        ]
        kept0, dropped0 = signals.enforce_divergence(pages, 0, ["github.com"], [])
        self.assertEqual([p["url"] for p in kept0], ["https://github.com/a"])
        self.assertTrue(any("hop_1" in (d.get("reason") or "") for d in dropped0))
        kept1, _ = signals.enforce_divergence(pages, 1, ["github.com"], [])
        self.assertEqual([p["hop"] for p in kept1], [0, 1])
        kept3, dropped3 = signals.enforce_divergence(pages, 3, ["github.com"], [])
        self.assertEqual([p["hop"] for p in kept3], [0, 1, 2, 3])
        self.assertTrue(any(d.get("reason") == "domain_blocked" for d in dropped3))

    def test_hop3_requires_allowlist(self):
        pages = [{"url": "https://github.com/x", "hop": 3, "hopPath": ["open"]}]
        kept, dropped = signals.enforce_divergence(pages, 3, [], [])
        self.assertEqual(kept, [])
        self.assertTrue(any(d.get("reason") == "hop3_requires_domain_allowlist" for d in dropped))

    def test_budget_clock_duration_and_tokens(self):
        clock = signals.BudgetClock(max_duration_seconds=30, token_budget=100, usd_budget=0.05)
        self.assertIsNone(clock.check())
        clock.add_usage(50, 0.01)
        self.assertIsNone(clock.check())
        clock.add_usage(60, None)
        self.assertEqual(clock.check(), "token_budget")
        clock2 = signals.BudgetClock(30, 10000, 0.01)
        clock2.add_usage(1, 0.02)
        self.assertEqual(clock2.check(), "usd_budget")
        clock3 = signals.BudgetClock(30, None, None)
        clock3.deadline = time.monotonic() - 1
        self.assertEqual(clock3.check(), "max_duration")

    def test_parse_claude_usage(self):
        raw = json.dumps({
            "type": "result",
            "result": '{"pages":[]}',
            "usage": {"input_tokens": 100, "output_tokens": 20},
            "total_cost_usd": 0.004,
        })
        parsed = board.parse_claude_json_result(raw)
        self.assertEqual(parsed["tokens"], 120)
        self.assertEqual(parsed["cost"], 0.004)
        self.assertIn("pages", parsed["text"])

    def test_usage_excludes_cache_reads_from_token_budget(self):
        usage = {
            "input_tokens": 100,
            "output_tokens": 20,
            "cache_read_input_tokens": 5000,
            "cache_creation_input_tokens": 50,
        }
        br = board.usage_breakdown(usage)
        self.assertEqual(br["input"], 100)
        self.assertEqual(br["output"], 20)
        self.assertEqual(br["cache_read"], 5000)
        self.assertEqual(br["cache_creation"], 50)
        self.assertEqual(br["spend"], 170)
        self.assertEqual(br["total"], 5170)
        raw = json.dumps({
            "type": "result",
            "result": "ok",
            "usage": usage,
            "total_cost_usd": 0.02,
        })
        parsed = board.parse_claude_json_result(raw)
        self.assertEqual(parsed["tokens"], 170)
        self.assertEqual(parsed["usage_breakdown"]["cache_read"], 5000)
        self.assertEqual(parsed["cost"], 0.02)

    def test_budget_clock_prefers_cost(self):
        clock = signals.BudgetClock(30, token_budget=1_000_000, usd_budget=0.01)
        clock.add_usage(10, 0.02, breakdown={"input": 8, "output": 2, "cache_read": 9999, "spend": 10})
        self.assertEqual(clock.check(), "usd_budget")
        self.assertEqual(clock.usage["cache_read"], 9999)

    def test_recompute_hops_promotes_linked_repos(self):
        queries = [{"kind": "github_topic", "q": "topic agents", "seed": "github_trending_topic:agents"}]
        pages = [
            {"url": "https://github.com/topics/agents", "title": "topic", "hop": 0,
             "hopPath": ["seed:github_trending_topic:agents"]},
            {"url": "https://github.com/acme/agent-kit", "title": "repo", "hop": 0,
             "hopPath": ["seed:https://github.com/acme/agent-kit"]},
            {"url": "https://github.com/acme/other", "title": "linked", "hop": 0,
             "hopPath": ["seed:github_trending_topic:agents", "link:https://github.com/acme/other"]},
        ]
        out = signals.recompute_hops(pages, queries)
        by_url = {p["url"]: p for p in out}
        self.assertEqual(by_url["https://github.com/topics/agents"]["hop"], 0)
        self.assertEqual(by_url["https://github.com/acme/agent-kit"]["hop"], 1)
        self.assertEqual(by_url["https://github.com/acme/other"]["hop"], 1)
        self.assertGreaterEqual(len(by_url["https://github.com/acme/agent-kit"]["hopPath"]), 2)
        # Keyword seeds may surface repos directly as hop 0.
        kw = signals.recompute_hops(
            [{"url": "https://github.com/x/y", "title": "t", "hop": 0, "hopPath": ["seed:https://github.com/x/y"]}],
            [{"kind": "keyword", "q": "demo", "seed": "keyword:demo"}],
        )
        self.assertEqual(kw[0]["hop"], 0)

    def test_weekly_cap_is_per_workdir(self):
        week = signals.now()
        cards = [
            {"tags": ["auto-discovered"], "createdAt": week, "workdir": "/proj/a"},
            {"tags": ["auto-discovered"], "createdAt": week, "workdir": "/proj/a"},
            {"tags": ["auto-discovered"], "createdAt": week, "workdir": "/proj/b"},
        ]
        self.assertEqual(signals.signals_this_week(cards, workdir="/proj/a"), 2)
        self.assertEqual(signals.signals_this_week(cards, workdir="/proj/b"), 1)
        self.assertEqual(signals.signals_this_week(cards), 3)
        kept2, dropped2 = signals.apply_weekly_cap([{"title": "n"}, {"title": "m"}], cap=2, already=2)
        self.assertEqual(kept2, [])
        self.assertEqual(len(dropped2), 2)
        # Room remains for project B even when A is at cap.
        already_b = signals.signals_this_week(cards, workdir="/proj/b")
        kept_b, _ = signals.apply_weekly_cap([{"title": "x"}], cap=2, already=already_b)
        self.assertEqual(len(kept_b), 1)

    def test_detect_web_tool_denial(self):
        msg = signals.detect_web_tool_denial(
            "Permission to use WebSearch has been denied in non-interactive mode.",
            pages=[],
        )
        self.assertIsNotNone(msg)
        self.assertIn("allowedTools", msg)
        self.assertIsNone(signals.detect_web_tool_denial("ok", pages=[{"url": "https://x"}]))

    def test_default_fetcher_passes_allowed_tools(self):
        captured = {}

        def fake_print(prompt, cwd=None, system=None, timeout=180, with_usage=False, allowed_tools=None):
            captured["allowed_tools"] = allowed_tools
            return {
                "text": json.dumps({"pages": [{"url": "https://github.com/x/y", "title": "t", "snippet": "s", "hop": 0}]}),
                "tokens": 10,
                "cost": 0.001,
                "usage_breakdown": {"input": 8, "output": 2, "cache_read": 0, "spend": 10},
            }

        with mock.patch.object(board, "find_claude", return_value="/usr/bin/claude"), \
             mock.patch.object(board, "call_claude_print", side_effect=fake_print):
            out = signals.default_fetcher(
                [{"kind": "keyword", "q": "demo", "seed": "keyword:demo"}],
                {"divergence": 1, "max_pages_per_round": 5, "domain_allowlist": ["github.com"]},
                "/tmp",
            )
        self.assertEqual(captured["allowed_tools"], "WebSearch,WebFetch")
        self.assertEqual(out["pages"][0]["hop"], 0)  # keyword seed may hit the repo directly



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
        signals.ROUTINES_STATE = signals.SIGNALS_HOME / "routines-state.json"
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
            "hop": 1,
            "hopPath": ["seed:trending", "link:readme"],
        }, self.work, routine_name="github-top-vs-us")
        self.assertEqual(card["column"], "signals")
        self.assertTrue(card["approveSpec"])
        self.assertTrue(card["fromSignal"])
        self.assertEqual(card["routine"], "github-top-vs-us")
        self.assertEqual(card["hop"], 1)
        self.assertIn("auto-discovered", card["tags"])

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
        promoted = signals.promote_signal_to_todo(card["id"])
        self.assertEqual(promoted["column"], "todo")
        self.assertTrue(promoted["approveSpec"])
        with mock.patch.object(board, "find_claude", return_value="/usr/bin/claude"), \
             mock.patch("board.subprocess.Popen") as popen:
            with self.assertRaises(RuntimeError):
                board.start_factory_run(promoted)
            self.assertFalse(popen.called)

    def test_routines_never_auto_start_factory_runs(self):
        """A routine run may propose Signals cards only — never launch Claude /factory."""
        pages = [{"url": "https://github.com/example/x", "title": "Retry helpers", "snippet": "library",
                  "hop": 0, "hopPath": ["seed:keyword:demo"]}]

        def fetcher(queries, cfg, workdir):
            return {"pages": pages, "tokens": 1200, "cost": 0.02, "error": None}

        def judge(pages, constitution, workdir):
            return [{
                "title": "Adopt retry helper",
                "summary": "Useful for flaky IO. Article 2.4 Article 1.1",
                "evidence": ["https://github.com/example/x"],
                "confidence": 0.8,
                "type": "improvement",
                "source": "web",
                "constitutionArticles": ["2.4", "1.1"],
                "hop": 0,
                "hopPath": ["seed:keyword:demo"],
            }]

        with mock.patch("board.subprocess.Popen") as popen:
            out = signals.run_signals(self.work, source="web", fetcher=fetcher, judge_fn=judge)
            self.assertTrue(out["ok"])
            self.assertEqual(len(out["proposed"]), 1)
            card = board.get_card(out["proposed"][0])
            self.assertEqual(card["column"], "signals")
            self.assertIsNone(card.get("runKey"))
            self.assertFalse(popen.called)
            self.assertEqual(out["run"]["tokens"], 1200)
            self.assertEqual(out["run"]["cost"], 0.02)

    def test_run_signals_dry_run_and_dedupe(self):
        pages = [{"url": "https://github.com/example/x", "title": "Retry helpers", "snippet": "library", "hop": 0}]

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

    def test_duration_stop_keeps_partial_results(self):
        (self.work / ".factory" / "signals.yaml").write_text("""
enabled: true
routines:
  quick:
    enabled: true
    max_duration_seconds: 30
    token_budget: 50000
    divergence: 0
    max_rounds: 2
    max_queries_per_round: 4
    max_pages_per_round: 10
    seeds:
      keywords: [a, b]
    web_enabled: true
    test:
      enabled: false
""", encoding="utf-8")

        calls = {"n": 0}

        def fetcher(queries, routine, workdir, clock=None):
            calls["n"] += 1
            if clock:
                clock.deadline = time.monotonic() - 1  # force duration stop after first fetch
            return {
                "pages": [{"url": f"https://github.com/example/{calls['n']}", "title": "t", "snippet": "s", "hop": 0,
                           "hopPath": ["seed:keyword"]}],
                "tokens": 5, "cost": 0.001, "error": None,
            }

        def judge(pages, constitution, workdir):
            return [{
                "title": "Partial keep",
                "summary": "From first page. Article 2.4",
                "evidence": [pages[0]["url"]],
                "type": "improvement",
                "source": "web",
                "constitutionArticles": ["2.4"],
                "hop": 0,
                "hopPath": pages[0].get("hopPath"),
            }]

        out = signals.run_signals(self.work, source="web", routine_name="quick", fetcher=fetcher, judge_fn=judge)
        self.assertTrue(out["ok"])
        self.assertEqual(out["stopReason"], "max_duration")
        self.assertEqual(calls["n"], 1)
        self.assertEqual(len(out["proposed"]), 1)

    def test_hop_enforced_on_candidates(self):
        (self.work / ".factory" / "signals.yaml").write_text("""
enabled: true
routines:
  seed-only:
    enabled: true
    divergence: 0
    domain_allowlist: [github.com]
    seeds:
      keywords: [demo]
    web_enabled: true
    test:
      enabled: false
""", encoding="utf-8")

        def fetcher(queries, routine, workdir, clock=None):
            return {"pages": [
                {"url": "https://github.com/ok", "title": "ok", "hop": 0, "hopPath": ["seed"]},
                {"url": "https://github.com/far", "title": "far", "hop": 2, "hopPath": ["seed", "a", "b"]},
            ], "tokens": 1, "cost": None, "error": None}

        def judge(pages, constitution, workdir):
            # Judge should only see hop-0 pages after enforce_divergence.
            self.assertTrue(all(int(p.get("hop") or 0) <= 0 for p in pages))
            return [{
                "title": "Seed signal",
                "summary": "Article 2.4",
                "evidence": ["https://github.com/ok"],
                "type": "improvement",
                "source": "web",
                "constitutionArticles": ["2.4"],
                "hop": 0,
                "hopPath": ["seed"],
            }]

        out = signals.run_signals(self.work, source="web", routine_name="seed-only", fetcher=fetcher, judge_fn=judge)
        self.assertTrue(out["ok"])
        self.assertEqual(out["run"]["hopsReached"], 0)
        self.assertTrue(any("hop_2" in (d.get("reason") or "") for d in out["dropped"]))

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
            return {"pages": [{"url": "https://github.com/x", "title": "t", "snippet": "s", "hop": 0}], "tokens": 0, "error": None}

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

    def test_paused_routine_skips(self):
        (self.work / ".factory" / "signals.yaml").write_text("""
enabled: true
routines:
  paused-one:
    enabled: true
    paused: true
    seeds:
      keywords: [x]
    web_enabled: true
    test:
      enabled: false
""", encoding="utf-8")
        out = signals.run_signals(self.work, source="web", routine_name="paused-one")
        self.assertEqual(out.get("skipped"), "routine_paused")

    def test_web_tool_denial_marks_run_failed(self):
        def fetcher(queries, routine, workdir, clock=None):
            return {
                "pages": [],
                "error": "Web tools denied in non-interactive mode. Pass --allowedTools WebSearch,WebFetch (read-only). Signal run failed with 0 pages.",
                "tokens": 0,
                "cost": None,
                "failed": True,
            }

        out = signals.run_signals(self.work, source="web", fetcher=fetcher, dry_run=True)
        self.assertFalse(out["ok"])
        self.assertEqual(out["run"]["stopReason"], "web_tools_denied")
        self.assertTrue(any("allowedTools" in e for e in out["run"]["errors"]))
        logged = signals.list_signal_runs(1)[0]
        self.assertFalse(logged["ok"])
        self.assertTrue(logged["errors"])


if __name__ == "__main__":
    unittest.main()
