"""breaker.py: discard unproven findings; keep proven failing proofs."""
import json, os, pathlib, shutil, sys, tempfile, unittest

HERE = pathlib.Path(__file__).resolve().parent
FACTORY = HERE.parent
sys.path.insert(0, str(FACTORY))

import breaker  # noqa: E402


class BreakerProve(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-breaker-")
        self.work = pathlib.Path(self.tmp) / "work"
        self.work.mkdir()
        (self.work / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_discards_finding_without_command(self):
        findings = [{"id": "B1", "problem": "looks wrong", "where": "app.py", "severity": "major"}]
        out = breaker.prove_findings(self.work, findings, scratch=pathlib.Path(self.tmp) / "scratch")
        self.assertEqual(out["proven_count"], 0)
        self.assertEqual(out["discarded_count"], 1)
        self.assertEqual(out["discarded"][0]["status"], "discarded")

    def test_discards_when_proof_command_passes(self):
        findings = [{
            "id": "B2",
            "problem": "false alarm",
            "where": "app.py",
            "proof": {"type": "command", "command": "true"},
        }]
        out = breaker.prove_findings(self.work, findings, scratch=pathlib.Path(self.tmp) / "scratch")
        self.assertEqual(out["proven_count"], 0)
        self.assertEqual(out["discarded"][0]["reason"], "command passed (not a failing proof)")

    def test_keeps_proven_failing_test(self):
        findings = [{
            "id": "B3",
            "problem": "add is broken for negatives",
            "where": "app.py",
            "severity": "blocker",
            "category": "logic error",
            "proof": {
                "type": "test",
                "path": "test_break_add.py",
                "command": "python3 test_break_add.py",
                "test_body": "import sys\nsys.exit(1)\n",
            },
        }]
        scratch = pathlib.Path(self.tmp) / "scratch"
        out = breaker.prove_findings(self.work, findings, scratch=scratch)
        self.assertEqual(out["proven_count"], 1)
        self.assertEqual(out["discarded_count"], 0)
        self.assertEqual(out["proven"][0]["id"], "B3")
        self.assertEqual(out["proven"][0]["status"], "proven")
        self.assertTrue((scratch / "test_break_add.py").is_file())

    def test_mixed_proven_and_discarded(self):
        findings = [
            {"id": "B1", "problem": "opinion", "proof": {}},
            {"id": "B2", "problem": "real", "proof": {"command": "python3 -c 'raise SystemExit(2)'"}},
        ]
        out = breaker.prove_findings(self.work, findings, scratch=pathlib.Path(self.tmp) / "s")
        self.assertEqual(out["proven_count"], 1)
        self.assertEqual(out["discarded_count"], 1)
        self.assertEqual(out["proven"][0]["id"], "B2")


if __name__ == "__main__":
    unittest.main()
