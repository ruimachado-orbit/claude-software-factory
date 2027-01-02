"""Constitution parsing, validation, and violation checks."""
import pathlib, shutil, sys, tempfile, unittest

HERE = pathlib.Path(__file__).resolve().parent
FACTORY = HERE.parent
sys.path.insert(0, str(FACTORY))

import constitution as const  # noqa: E402


SAMPLE = """---
version: 2
autonomy_level: 1
signals_per_week: 5
budgets:
  tokens: 1000
allowed_sources: [web, test]
amendments:
  - version: 2
    summary: Cap weekly signals.
    by: human
---

# Constitution for demo

## Mission and non-goals

1.1 Mission: ship reliable demos.
1.2 Non-goal: chase every trend.

## Inviolable rules

2.1 MUST keep data local.
2.2 MUST NOT commit secrets.
2.3 MUST NOT start runs without a human.

## Definition of ready

3.1 Ready work has criteria and citations.

## Evolution policy

4.1 The agent may propose fixes only.

## Technical, data, privacy and security constraints

5.1 Prefer standard library tooling.
"""


class ConstitutionParse(unittest.TestCase):
    def test_parse_frontmatter_and_articles(self):
        doc = const.parse_constitution(SAMPLE)
        self.assertEqual(doc["frontmatter"]["version"], 2)
        self.assertEqual(doc["frontmatter"]["autonomy_level"], 1)
        self.assertEqual(doc["frontmatter"]["amendments"][0]["summary"], "Cap weekly signals.")
        ids = [a["id"] for a in doc["articles"]]
        self.assertIn("2.2", ids)
        self.assertTrue(any(a["must_not"] for a in doc["articles"] if a["id"] == "2.2"))
        self.assertEqual(const.validate_constitution(doc), [])

    def test_missing_section_is_invalid(self):
        bad = SAMPLE.replace("## Evolution policy\n\n4.1 The agent may propose fixes only.\n", "")
        doc = const.parse_constitution(bad)
        errs = const.validate_constitution(doc)
        self.assertTrue(any("Evolution policy" in e for e in errs))

    def test_citations_and_violation(self):
        doc = const.parse_constitution(SAMPLE)
        ok = const.check_text_against_constitution("Respects Article 2.1 and Article 3.1.", doc)
        self.assertTrue(ok["ok"])
        missing = const.check_text_against_constitution("No citations here.", doc)
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["status"], "constitution_violation")
        unknown = const.check_text_against_constitution("Article 9.9 is invented.", doc)
        self.assertFalse(unknown["ok"])
        self.assertIn("9.9", unknown["unknown_citations"])


class ConstitutionInit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-const-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_init_scaffolds_file(self):
        out = const.init_constitution(self.tmp)
        self.assertTrue(out["created"])
        path = pathlib.Path(out["path"])
        self.assertTrue(path.is_file())
        doc = const.load_constitution(self.tmp, import_specify=False)
        self.assertEqual(const.validate_constitution(doc), [])

    def test_import_from_specify(self):
        spec = pathlib.Path(self.tmp) / ".specify" / "constitution.md"
        spec.parent.mkdir(parents=True)
        spec.write_text("# Old\n\n## Mission and non-goals\n\n1.1 Mission: imported.\n", encoding="utf-8")
        path = const.find_constitution(self.tmp, import_specify=True)
        self.assertTrue(path.is_file())
        self.assertEqual(path, const.constitution_path(self.tmp))
        self.assertIn("imported_from", path.read_text(encoding="utf-8"))

    def test_factory_never_overwrites_without_force(self):
        const.init_constitution(self.tmp)
        with self.assertRaises(FileExistsError):
            const.init_constitution(self.tmp, force=False)


class YamlBlockScalars(unittest.TestCase):
    def test_folded_and_literal_blocks(self):
        text = (
            "summary: >-\n"
            "  Cap weekly signals\n"
            "  across projects.\n"
            "body: |\n"
            "  line one\n"
            "  line two\n"
            "empty: >-\n"
            "notes: plain\n"
        )
        data = const.parse_simple_yaml(text)
        self.assertEqual(data["summary"], "Cap weekly signals across projects.")
        self.assertEqual(data["body"], "line one\nline two")
        self.assertEqual(data["empty"], "")
        self.assertEqual(data["notes"], "plain")
        self.assertNotEqual(data["summary"], ">-")
        self.assertNotEqual(data["body"], "|")

    def test_block_in_list_item(self):
        text = (
            "amendments:\n"
            "  - version: 2\n"
            "    summary: >-\n"
            "      Folded amendment\n"
            "      text here.\n"
        )
        data = const.parse_simple_yaml(text)
        self.assertEqual(data["amendments"][0]["summary"], "Folded amendment text here.")


class YamlInlineComments(unittest.TestCase):
    def test_strips_unquoted_trailing_comments(self):
        data = const.parse_simple_yaml(
            "strategy: git_revert   # or: custom\n"
            "quoted: \"keep # hash\"\n"
            "url: https://example.com/health#frag\n"
            "flag: true  # yes\n"
        )
        self.assertEqual(data["strategy"], "git_revert")
        self.assertEqual(data["quoted"], "keep # hash")
        self.assertEqual(data["url"], "https://example.com/health#frag")
        self.assertEqual(data["flag"], True)

    def test_shipped_example_validates(self):
        repo = pathlib.Path(__file__).resolve().parents[3]
        example = repo / ".factory" / "ship.example.yaml"
        self.assertTrue(example.is_file(), example)
        parsed = const.parse_simple_yaml(example.read_text(encoding="utf-8"))
        self.assertEqual(parsed["rollback"]["strategy"], "git_revert")
        work = pathlib.Path(tempfile.mkdtemp(prefix="factory-ship-ex-"))
        try:
            dest = work / ".factory"
            dest.mkdir()
            (dest / "ship.yaml").write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
            import subprocess, sys
            ship = pathlib.Path(__file__).resolve().parents[1] / "ship.py"
            done = subprocess.run(
                [sys.executable, "-B", str(ship), "validate", "--workdir", str(work)],
                capture_output=True, text=True,
            )
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn('"ok": true', done.stdout)
        finally:
            shutil.rmtree(work, ignore_errors=True)


class WorkdirFlagOrder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-const-wd-")
        const.init_constitution(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_workdir_before_and_after_subcommand(self):
        import io
        from unittest import mock
        with mock.patch("sys.stdout", new_callable=lambda: io.StringIO()):
            self.assertEqual(const.main(["--workdir", self.tmp, "show"]), 0)
            self.assertEqual(const.main(["show", "--workdir", self.tmp]), 0)
            self.assertEqual(const.main(["path", "--workdir", self.tmp]), 0)


if __name__ == "__main__":
    unittest.main()
