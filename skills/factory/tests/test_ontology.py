"""Ontology vocabulary, graph validation and typed memory graph tests."""
import json, os, pathlib, sys, tempfile, unittest

HERE = pathlib.Path(__file__).resolve().parent
FACTORY = HERE.parent
sys.path.insert(0, str(FACTORY))
sys.path.insert(0, str(HERE))

import fixture
import ontology

TMP = tempfile.TemporaryDirectory()
PATHS = fixture.build(TMP.name)
os.environ["CLAUDE_CONFIG_DIR"] = str(PATHS["claude"])
os.environ["FACTORY_HOME"] = str(PATHS["home"])
os.environ.pop("FACTORY_MACHINE_NAME", None)
os.environ.pop("FACTORY_SEND_PROJECT_NAME", None)
import cockpit


def tearDownModule():
    TMP.cleanup()


class VocabularyTest(unittest.TestCase):
    def test_terms_are_consistent(self):
        t = ontology.terms()
        self.assertEqual(t["id"], "dev-v1")
        classes = set(t["classes"])
        for name, cls in t["classes"].items():
            self.assertTrue(cls.get("label") and cls.get("description"), name)
        for name, rel in t["relations"].items():
            self.assertTrue(rel["from"] and rel["to"], name)
            self.assertTrue(set(rel["from"]) <= classes, name)
            self.assertTrue(set(rel["to"]) <= classes, name)
        self.assertIn("evidenced by", t["relations"])
        self.assertIn("enforcedAs", t["lesson"]["optional"])

    def test_validate_rejects_bad_graph(self):
        good = {"nodes": [{"id": "l:a", "type": "lesson", "label": "a"}, {"id": "k:b", "type": "check", "label": "b"}],
                "links": [{"a": "l:a", "b": "k:b", "name": "enforced by"}]}
        self.assertEqual(ontology.validate(good), [])
        bad_class = {"nodes": [{"id": "x:1", "type": "mystery", "label": "x"}], "links": []}
        self.assertTrue(any("unknown class" in e for e in ontology.validate(bad_class)))
        bad_rel = {"nodes": [{"id": "k:b", "type": "check", "label": "b"}, {"id": "l:a", "type": "lesson", "label": "a"}],
                   "links": [{"a": "k:b", "b": "l:a", "name": "enforced by"}]}
        self.assertTrue(any("bad relation" in e for e in ontology.validate(bad_rel)))
        bad_name = {"nodes": [{"id": "l:a", "type": "lesson", "label": "a"}], "links": [{"a": "l:a", "b": "l:a", "name": "knows"}]}
        self.assertTrue(any("unknown relation" in e for e in ontology.validate(bad_name)))
        dangling = {"nodes": [{"id": "l:a", "type": "lesson", "label": "a"}], "links": [{"a": "l:a", "b": "k:missing", "name": "enforced by"}]}
        self.assertTrue(any("dangling link" in e for e in ontology.validate(dangling)))


class MemoryGraphTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = cockpit.state()
        cls.memory = cls.state["memory"]
        cls.nodes = {n["id"]: n for n in cls.memory["nodes"]}
        cls.links = {(l["a"], l["b"], l["name"]): l for l in cls.memory["links"]}
        cls.live_key = next(r["key"] for r in cls.state["runs"] if r["workdir"] == str(PATHS["work"]))
        cls.snap = fixture.SNAP

    def test_graph_follows_dev_v1(self):
        self.assertEqual(self.memory["ontology"]["id"], "dev-v1")
        self.assertEqual(ontology.validate(self.memory), [])

    def test_snapshot_run_entities(self):
        run = f"r:{self.snap}"
        self.assertEqual(self.nodes[run]["type"], "run")
        self.assertEqual(self.nodes[run]["verdict"], "delivered")
        self.assertEqual(self.nodes[run]["human"], "accept")
        project_ids = [n["id"] for n in self.memory["nodes"] if n["type"] == "project" and n["label"] == "demo-invoice-parser"]
        self.assertTrue(project_ids)
        self.assertIn((run, project_ids[0], "targets"), self.links)
        self.assertIn((run, f"d:{self.snap}", "verdict"), self.links)
        self.assertEqual(self.nodes[f"d:{self.snap}"]["label"], "delivered · accept")
        self.assertIn((f"r:{self.snap}", f"f:{self.snap}:correctness", "yields"), self.links)
        self.assertIn(("role:reviewer-code", run, "worked on"), self.links)
        self.assertEqual(self.links[("role:reviewer-code", run, "worked on")]["count"], 2)

    def test_lesson_checks_evidence_and_applies_to(self):
        lesson = self.nodes["l:report-skipped-rows"]
        self.assertEqual(lesson["enforcedAs"], "test_skipped_rows_warn")
        self.assertEqual(lesson["evidenceRefs"], [fixture.SNAP_REF])
        self.assertIn(("l:report-skipped-rows", "k:test-skipped-rows-warn", "enforced by"), self.links)
        self.assertIn(("l:report-skipped-rows", f"r:{self.snap}", "evidenced by"), self.links)
        self.assertIn(("l:report-skipped-rows", f"r:{self.snap}", "learned in"), self.links)
        self.assertIn(("l:keep-fixtures-small", f"r:{self.snap}", "used in"), self.links)
        self.assertEqual(self.nodes["l:keep-fixtures-small"]["appliesTo"]["languages"], ["python"])
        self.assertIn(("l:criterion-first", "t:general", "topic"), self.links)

    def test_local_run_criteria_findings_and_roles(self):
        key = self.live_key
        run = f"r:{key}"
        self.assertEqual(self.nodes[run]["type"], "run")
        self.assertEqual(self.nodes[run]["project"], "demo-proj")
        for cid in ("C1", "C2"):
            self.assertIn((run, f"c:{key}:{cid}", "has criterion"), self.links)
        self.assertEqual(self.nodes[f"c:{key}:C2"]["text"], "Bad rows are reported.")
        self.assertEqual(self.nodes[f"c:{key}:C2"]["rounds"]["1"]["v"], "fail")
        findings = [nid for nid in self.nodes if nid.startswith(f"f:{key}:")]
        self.assertEqual(len(findings), 2)
        self.assertIn((run, findings[0], "yields"), self.links)
        self.assertIn((findings[0], f"c:{key}:C2", "about"), self.links)
        self.assertIn(("role:validate", run, "worked on"), self.links)
        self.assertIn(("role:spec", run, "worked on"), self.links)

    def test_shared_entities_carry_no_local_paths(self):
        for nid, n in self.nodes.items():
            if nid.startswith(("r:", "d:", "role:", "k:", f"f:{self.snap}")):
                self.assertNotIn(str(PATHS["base"]), json.dumps(n, ensure_ascii=False), nid)


if __name__ == "__main__":
    unittest.main()
