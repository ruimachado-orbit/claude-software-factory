"""ship.py: happy path, smoke rollback, missing config fail-safe."""
import json, os, pathlib, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
FACTORY = HERE.parent
sys.path.insert(0, str(FACTORY))

TMP = tempfile.mkdtemp(prefix="factory-ship-test-")
os.environ["FACTORY_HOME"] = TMP

import ship  # noqa: E402


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def make_repo():
    root = pathlib.Path(TMP) / "repo"
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=root, check=True, capture_output=True)
    (root / "README.md").write_text("demo\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=root, check=True, capture_output=True)
    return root


def write_ship_yaml(repo, text=None):
    d = repo / ".factory"
    d.mkdir(parents=True, exist_ok=True)
    (d / "ship.yaml").write_text(text or """
base_branch: main
merge: true
merge_method: squash
deploy_cmd: "echo deploy-id:dep-1"
timeout: 60
ci_timeout: 60
smoke:
  urls:
    - url: https://example.com/health
      expect_status: 200
      expect_body_contains: ok
rollback:
  strategy: custom
  rollback_cmd: "echo rolled-back"
""", encoding="utf-8")


class ShipPipeline(unittest.TestCase):
    def setUp(self):
        ship.HOME = pathlib.Path(TMP)
        ship.SHIP_HOME = ship.HOME / "ship"
        shutil.rmtree(ship.SHIP_HOME, ignore_errors=True)
        self.repo = make_repo()
        write_ship_yaml(self.repo)

    def test_missing_config_stops_before_deploy(self):
        (self.repo / ".factory" / "ship.yaml").unlink()
        hooks = {
            "deploy": lambda *a, **k: (_ for _ in ()).throw(AssertionError("deploy must not run")),
        }
        result = ship.ship_run(workdir=self.repo, runner=ship.Runner(hooks))
        self.assertEqual(result["status"], "ship_blocked")
        self.assertTrue(any("missing" in e.lower() or "ship.yaml" in e for e in result.get("missing") or ["missing"]))
        self.assertFalse(any(s.get("step") == "deploy" and s.get("ok") for s in result["steps"]))

    def test_invalid_config_lists_what_is_missing(self):
        write_ship_yaml(self.repo, "merge: true\n")  # no deploy_cmd, no smoke
        result = ship.ship_run(workdir=self.repo, runner=ship.Runner({}))
        self.assertEqual(result["status"], "ship_blocked")
        joined = " ".join(result.get("missing") or [])
        self.assertIn("deploy_cmd", joined)
        self.assertIn("smoke", joined)

    def test_happy_path_with_fake_gh_and_deploy(self):
        calls = []

        def record(kind):
            def fn(cmd, cwd=None, timeout=600, env=None):
                calls.append(kind)
                if kind == "gh_pr":
                    return True, "https://github.com/example/repo/pull/42\n", 0
                if kind == "deploy":
                    return True, "deploy-id:dep-99\n", 0
                return True, "ok\n", 0
            return fn

        hooks = {k: record(k) for k in ("push", "gh_pr", "ci", "merge", "deploy", "smoke_cmd")}
        hooks["http"] = lambda u: (True, f"{u['url']}: ok (200)")
        result = ship.ship_run(workdir=self.repo, title="Ship demo", runner=ship.Runner(hooks))
        self.assertEqual(result["status"], "shipped")
        self.assertEqual(result["pr_url"], "https://github.com/example/repo/pull/42")
        self.assertTrue(result.get("deploy_id"))
        self.assertIn("gh_pr", calls)
        self.assertIn("deploy", calls)
        self.assertTrue(all(s["ok"] for s in result["smoke"]))

    def test_smoke_failure_triggers_rollback(self):
        hooks = {
            "push": lambda *a, **k: (True, "ok", 0),
            "gh_pr": lambda *a, **k: (True, "https://github.com/example/repo/pull/7\n", 0),
            "ci": lambda *a, **k: (True, "pass", 0),
            "merge": lambda *a, **k: (True, "merged", 0),
            "deploy": lambda *a, **k: (True, "deploy-id:dep-2", 0),
            "http": lambda u: (False, f"{u['url']}: status 500, expected 200"),
            "rollback": lambda *a, **k: (True, "rolled-back", 0),
            "rollback_deploy": lambda *a, **k: (True, "redeployed", 0),
        }
        result = ship.ship_run(workdir=self.repo, runner=ship.Runner(hooks))
        self.assertEqual(result["status"], "shipped_rolled_back")
        self.assertEqual((result.get("rollback") or {}).get("reason"), "smoke_failed")
        self.assertTrue(any(s.get("step") in ("rollback", "rollback_revert", "rollback_redeploy") for s in result["steps"]))

    def test_dry_run_does_not_call_real_hooks(self):
        result = ship.ship_run(workdir=self.repo, dry_run=True, runner=ship.Runner({
            "deploy": lambda *a, **k: (_ for _ in ()).throw(AssertionError("no deploy")),
        }))
        self.assertEqual(result["status"], "shipped")
        self.assertTrue(result["dry_run"])

    def test_dry_run_does_not_move_card(self):
        import board
        board.HOME = pathlib.Path(TMP)
        board.BOARD = board.HOME / "board"
        board.CARDS = board.BOARD / "cards"
        board.CARDS.mkdir(parents=True, exist_ok=True)
        card = {
            "id": "card-dry-run-1",
            "column": "review",
            "runState": "passed",
            "title": "Dry run card",
        }
        (board.CARDS / "card-dry-run-1.json").write_text(json.dumps(card), encoding="utf-8")
        result = ship.ship_run(workdir=self.repo, dry_run=True, card_id="card-dry-run-1", runner=ship.Runner({}))
        self.assertEqual(result["status"], "shipped")
        stored = json.loads((board.CARDS / "card-dry-run-1.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["column"], "review")
        self.assertEqual(stored["runState"], "passed")
        self.assertNotIn("ship", stored)

    def test_rejects_unsafe_branch_name(self):
        result = ship.ship_run(
            workdir=self.repo,
            branch="evil; rm -rf /",
            runner=ship.Runner({}),
        )
        self.assertEqual(result["status"], "ship_failed")
        self.assertTrue(any("unsafe" in (s.get("detail") or "") for s in result["steps"]))

    def test_git_revert_rolls_back_on_base_branch(self):
        write_ship_yaml(self.repo, """
base_branch: main
merge: true
merge_method: squash
deploy_cmd: "echo deploy-id:dep-1"
timeout: 60
ci_timeout: 60
smoke:
  urls:
    - url: https://example.com/health
      expect_status: 200
      expect_body_contains: ok
rollback:
  strategy: git_revert
""")
        cmds = []

        def record(kind):
            def fn(cmd, cwd=None, timeout=600, env=None):
                cmds.append((kind, cmd))
                if kind == "gh_pr":
                    return True, "https://github.com/example/repo/pull/9\n", 0
                if kind == "deploy":
                    return True, "deploy-id:dep-1\n", 0
                return True, "ok\n", 0
            return fn

        hooks = {k: record(k) for k in ("push", "gh_pr", "ci", "merge", "deploy", "rollback", "rollback_deploy")}
        hooks["http"] = lambda u: (False, f"{u['url']}: status 500, expected 200")
        result = ship.ship_run(workdir=self.repo, runner=ship.Runner(hooks))
        self.assertEqual(result["status"], "shipped_rolled_back")
        rollback_cmds = [cmd for kind, cmd in cmds if kind == "rollback"]
        self.assertTrue(rollback_cmds)
        flat = [" ".join(c) if isinstance(c, list) else str(c) for c in rollback_cmds]
        self.assertTrue(any("checkout" in c and "main" in c for c in flat), flat)
        self.assertTrue(any("revert" in c for c in flat), flat)
        self.assertFalse(any(isinstance(c, str) and "git revert" in c for c in rollback_cmds))

    def test_constitution_forbid_blocks_ship(self):
        const = self.repo / ".factory" / "constitution.md"
        const.write_text(
            "---\nversion: 1\nautonomy_level: 1\nsignals_per_week: 1\nship: forbid\n"
            "allowed_sources: [web]\n---\n\n# C\n\n## Mission and non-goals\n\n1.1 Mission: demo.\n\n"
            "## Inviolable rules\n\n2.1 MUST keep local.\n\n## Definition of ready\n\n3.1 Ready work has criteria.\n\n"
            "## Evolution policy\n\n4.1 Autonomy level 0 observes.\n\n"
            "## Technical, data, privacy and security constraints\n\n5.1 Prefer stdlib.\n",
            encoding="utf-8",
        )
        result = ship.ship_run(workdir=self.repo, runner=ship.Runner({}))
        self.assertEqual(result["status"], "ship_forbidden")


if __name__ == "__main__":
    unittest.main()
