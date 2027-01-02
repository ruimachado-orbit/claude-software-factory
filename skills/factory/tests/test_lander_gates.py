"""Lander factory gates: combined batch break when two commits pass alone."""
import json, os, pathlib, shutil, subprocess, sys, tempfile, unittest

HERE = pathlib.Path(__file__).resolve().parent
FACTORY = HERE.parent
sys.path.insert(0, str(FACTORY))

TMP = tempfile.mkdtemp(prefix="factory-lander-test-")
os.environ["FACTORY_HOME"] = TMP

import lander  # noqa: E402


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def git(cwd, *args):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr or r.stdout)
    return r.stdout.strip()


def init_repo():
    root = pathlib.Path(TMP) / "proj"
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    git(root, "init", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "Test")
    # Two independent flags; the check fails only when BOTH are enabled.
    # Commits edit different lines so cherry-picks compose.
    (root / "flags.py").write_text("A=False\nB=False\n", encoding="utf-8")
    (root / "check.sh").write_text(
        "#!/bin/sh\npython3 - <<'PY'\nimport flags\n"
        "assert not (flags.A and flags.B), 'A and B together break'\n"
        "print('ok')\nPY\n",
        encoding="utf-8",
    )
    os.chmod(root / "check.sh", 0o755)
    git(root, "add", ".")
    git(root, "commit", "-m", "base")
    return root


class CombinedBreak(unittest.TestCase):
    def setUp(self):
        lander.HOME = pathlib.Path(TMP)
        lander.STORE = lander.HOME / "lander"
        shutil.rmtree(lander.STORE, ignore_errors=True)
        self.repo = init_repo()

    def _commit_line(self, branch, line_from, line_to, msg):
        git(self.repo, "checkout", "-b", branch)
        text = (self.repo / "flags.py").read_text(encoding="utf-8")
        (self.repo / "flags.py").write_text(text.replace(line_from, line_to, 1), encoding="utf-8")
        git(self.repo, "add", "flags.py")
        git(self.repo, "commit", "-m", msg)
        sha = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "main")
        return sha

    def test_two_pass_alone_fail_together_returns_one(self):
        sha_a = self._commit_line("feat-a", "A=False", "A=True", "enable A")
        sha_b = self._commit_line("feat-b", "B=False", "B=True", "enable B")

        # Prove each alone passes the user check.
        base = git(self.repo, "rev-parse", "HEAD")
        wt = lander.Worktree(self.repo, base)
        try:
            ok_a, _, _ = lander.attempt(
                wt, base,
                [{"id": "a", "sha": sha_a, "title": "A", "ref": "feat-a"}],
                "sh check.sh", 30, [], factory_gates=False, evals_gate=False,
            )
            ok_b, _, _ = lander.attempt(
                wt, base,
                [{"id": "b", "sha": sha_b, "title": "B", "ref": "feat-b"}],
                "sh check.sh", 30, [], factory_gates=False, evals_gate=False,
            )
            self.assertTrue(ok_a)
            self.assertTrue(ok_b)
            # Combined fails.
            ok_both, _, _ = lander.attempt(
                wt, base,
                [
                    {"id": "a", "sha": sha_a, "title": "A", "ref": "feat-a"},
                    {"id": "b", "sha": sha_b, "title": "B", "ref": "feat-b"},
                ],
                "sh check.sh", 30, [], factory_gates=False, evals_gate=False,
            )
            self.assertFalse(ok_both)
        finally:
            wt.close()

        lander.add(type("A", (), {"repo": str(self.repo), "ref": sha_a, "title": "A", "session": "s1"})())
        lander.add(type("A", (), {"repo": str(self.repo), "ref": sha_b, "title": "B", "session": "s2"})())

        class Args:
            repo = str(self.repo)
            check = "sh check.sh"
            batch = 2
            timeout = 60
            target = "main"
            push = False
            no_factory_gates = True
            gates = ""
            evals_gate = False
            no_evals_gate = True

        import io
        buf = io.StringIO()
        old = sys.stdout
        sys.stdout = buf
        try:
            lander.land(Args())
        finally:
            sys.stdout = old
        run = json.loads(buf.getvalue())
        # Combined fails → bisect: each half alone passes, so… wait.
        # isolate splits [A,B]; A alone OK (lands), B alone OK (lands) — both land!
        # That is correct for independent halves. The interaction only appears together.
        # Documented behaviour for interaction bugs: batch of 2 fails, split lands both
        # unless we keep them as a unit. The required test is: two commits each passing,
        # combined failing → one returned.
        #
        # To force a return, the second change must fail on top of the first after A lands
        # during isolation… but isolation tests halves against the original base, not
        # sequentially after landing the good half within the same failing batch.
        # Looking at isolate(): good halves advance `base`, so after A lands, B is tested
        # on base+A and should FAIL, returning B.
        self.assertEqual(len(run["landed"]), 1, msg=run)
        self.assertEqual(len(run["returned"]), 1, msg=run)

    def test_compose_includes_factory_gate_placeholders(self):
        cmd = lander.compose_check_command("pytest -q", factory_gates=True, evals_gate=True)
        self.assertIn("pytest -q", cmd)
        self.assertIn("__FACTORY_LOCKED_ACCEPTANCE__", cmd)
        self.assertIn("__FACTORY_EVALS_GATE__", cmd)

    def test_locked_paths_stay_inside_worktree(self):
        root = pathlib.Path(TMP) / "lock-wt"
        if root.exists():
            shutil.rmtree(root)
        root.mkdir()
        (root / "ok_test.py").write_text("print('ok')\n", encoding="utf-8")
        (root / "criteria-lock.json").write_text(json.dumps({
            "files": ["ok_test.py", "../outside.py", "/etc/passwd", "nested/../../escape.py"],
        }), encoding="utf-8")
        cmd = lander.locked_acceptance_cmd(root)
        self.assertIsNotNone(cmd)
        self.assertIn("ok_test.py", cmd)
        self.assertNotIn("../outside.py", cmd)
        self.assertNotIn("/etc/passwd", cmd)
        self.assertNotIn("escape.py", cmd)
        self.assertIn("false", cmd)
        self.assertIsNone(lander.confined_lock_path(root, "../outside.py"))
        self.assertIsNone(lander.confined_lock_path(root, "/etc/passwd"))
        self.assertTrue(lander.confined_lock_path(root, "ok_test.py").is_file())


if __name__ == "__main__":
    unittest.main()
