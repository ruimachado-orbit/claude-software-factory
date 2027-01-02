"""evals.py gate: grader integrity plus optional pass-rate threshold."""
import json, os, pathlib, subprocess, sys, tempfile, unittest

HERE = pathlib.Path(__file__).resolve().parent
FACTORY = HERE.parent
EVALS = FACTORY / "evals" / "evals.py"


def run_gate(*args, env=None):
    return subprocess.run(
        [sys.executable, "-B", str(EVALS), "gate", *args],
        capture_output=True, text=True, env=env or os.environ.copy(),
    )


class EvalsGateTest(unittest.TestCase):
    def test_gate_without_batch_runs_check(self):
        done = run_gate("--min-pass-rate", "1.0")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("gate: graders ok", done.stdout)

    def test_gate_fails_on_low_pass_rate_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp) / "evals"
            home.mkdir(parents=True)
            batch = {
                "batch": "fake-batch",
                "version": "deadbeef",
                "graded": True,
                "trials": [
                    {"id": "nif-cli#1", "task": "nif-cli", "pass": False, "checks": [{"ok": False}]},
                    {"id": "nif-cli#2", "task": "nif-cli", "pass": True, "checks": [{"ok": True}]},
                ],
            }
            # nif-cli is a regression suite task in the shipped evals.
            (home / "fake-batch.json").write_text(json.dumps(batch), encoding="utf-8")
            env = {**os.environ, "FACTORY_HOME": tmp}
            # HOME for evals is FACTORY_HOME/evals — we wrote into tmp/evals already if FACTORY_HOME=tmp
            # evals.HOME = Path(FACTORY_HOME)/evals OR default ~/.claude/factory/evals
            # So FACTORY_HOME should be tmp's parent? HOME = Path(FACTORY_HOME or ~/.claude/factory) / "evals"
            # If FACTORY_HOME=tmp, HOME=tmp/evals — we created that. Good.
            # Shipped tasks are currently in the capability suite; gate still
            # fails when the pass-rate of that suite is below the threshold.
            done = run_gate("--min-pass-rate", "1.0", "--suite", "capability", "--batch", "fake-batch", env=env)
            self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
            self.assertIn("gate FAILED", done.stdout)


if __name__ == "__main__":
    unittest.main()
