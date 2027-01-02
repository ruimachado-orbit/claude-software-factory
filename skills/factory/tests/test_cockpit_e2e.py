"""End-to-end tests: cockpit HTTP server, cloud build and metrics export against a temp fixture."""
import json, os, pathlib, socket, subprocess, sys, tempfile, time, unittest, urllib.error, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
FACTORY = HERE.parent
sys.path.insert(0, HERE)

import fixture


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def base_env(paths, port=None):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(paths["base"] / "fakehome"),
           "CLAUDE_CONFIG_DIR": str(paths["claude"]), "FACTORY_HOME": str(paths["home"])}
    if port:
        env["FACTORY_PORT"] = str(port)
    return env


def call(url, headers=None, data=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        body = e.read()
        e.close()
        return e.code, body


class CockpitServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.paths = fixture.build(cls.tmp.name)
        cls.port = free_port()
        cls.env = base_env(cls.paths, cls.port)
        cls.proc = subprocess.Popen([sys.executable, "-B", str(FACTORY / "cockpit.py"), "--serve"],
                                    env=cls.env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(60):
            try:
                if call(cls.base + "/ping")[1] == b'"factory-cockpit"':
                    break
            except OSError:
                pass
            time.sleep(0.1)
        else:
            cls.proc.terminate()
            raise RuntimeError("cockpit did not start: " + cls.proc.stderr.read().decode())
        cls.token_path = cls.paths["home"] / "cockpit.token"
        call(cls.base + "/api/state")  # creates the token file, answers 403
        cls.token = cls.token_path.read_text().strip()

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=5)
        cls.proc.stderr.close()
        cls.tmp.cleanup()

    def auth(self):
        return {"X-Token": self.token}

    def test_server_requires_token(self):
        code, _ = call(self.base + "/api/state")
        self.assertEqual(code, 403)
        code, body = call(self.base + "/", headers={})
        self.assertEqual(code, 200)
        self.assertIn(b"Memory graph", body)

    def test_state_has_typed_dev_graph(self):
        code, body = call(self.base + "/api/state", headers=self.auth())
        self.assertEqual(code, 200)
        state = json.loads(body)
        memory = state["memory"]
        self.assertEqual(memory["ontology"]["id"], "dev-v1")
        types = {n["type"] for n in memory["nodes"]}
        for expected in ("project", "run", "role", "criterion", "finding", "decision", "lesson", "check", "topic"):
            self.assertIn(expected, types)
        names = {l["name"] for l in memory["links"]}
        for expected in ("targets", "worked on", "has criterion", "yields", "about", "verdict", "learned in", "used in", "evidenced by", "enforced by"):
            self.assertIn(expected, names)
        self.assertEqual(len(state["runs"]), 1)

    def test_verdict_round_trip(self):
        state = json.loads(call(self.base + "/api/state", headers=self.auth())[1])
        key = state["runs"][0]["key"]
        body = json.dumps({"key": key, "verdict": "accepted", "category": "", "reason": "Fixture accepted."}).encode()
        code, _ = call(self.base + "/api/verdict", headers={**self.auth(), "Content-Type": "application/json"}, data=body)
        self.assertEqual(code, 200)
        stored = json.loads((self.paths["home"] / "verdicts.json").read_text())
        self.assertEqual(stored[key]["verdict"], "accepted")

    def test_cloud_build_uses_same_vocabulary(self):
        done = subprocess.run([sys.executable, "-B", str(FACTORY / "cockpit.py"), "--cloud"], env=self.env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        page = (FACTORY / "cloud" / "index.html").read_text(encoding="utf-8")
        self.assertIn("run:'Runs'", page)
        self.assertIn("ontology:{id:'dev-v1'}", page)
        self.assertIn("enforced by", page)


class MetricsTest(unittest.TestCase):
    def test_export_has_ontology_and_no_private_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = fixture.build(tmp)
            env = base_env(paths)
            run = lambda *a: subprocess.run([sys.executable, "-B", str(FACTORY / "metrics.py"), *a], env=env, capture_output=True, text=True, check=True)
            started = json.loads(run("start", "--title", "Demo work", "--workdir", str(paths["work"]), "--kind", "code").stdout)
            exported = json.loads(run("export", started["id"], "--used", "keep-fixtures-small", "--learned", "report-skipped-rows").stdout)
            self.assertEqual(exported["path"], f"runs/{started['id'][:15]}")
            data = exported["data"]
            self.assertEqual(data["ontology"], "dev-v1")
            self.assertNotIn("Demo work", json.dumps(exported))
            self.assertNotIn(str(paths["work"]), json.dumps(exported))
            self.assertEqual(data["lessonsUsed"], ["keep-fixtures-small"])
            self.assertEqual(data["lessonsLearned"], ["report-skipped-rows"])
            self.assertEqual(data["project"], "project")  # neutral unless opted in
            lessons_file = paths["base"] / "lessons-db.json"
            lessons_file.write_text(json.dumps({"lessons": [{"id": "x", "version": 1, "data": {"rule": "r"}}]}))
            run("snapshot", str(lessons_file))
            snap = json.loads((paths["home"] / "memory" / "lessons.json").read_text())
            self.assertEqual(snap, {"x": {"rule": "r"}})


if __name__ == "__main__":
    unittest.main()
