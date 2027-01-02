"""Board column transitions and double-start guard."""
import os, pathlib, shutil, sys, tempfile, unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
FACTORY = HERE.parent
sys.path.insert(0, str(FACTORY))

# Isolate FACTORY_HOME before importing board.
TMP = tempfile.mkdtemp(prefix="factory-board-test-")
os.environ["FACTORY_HOME"] = TMP

import board  # noqa: E402


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


class BoardTransitions(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        pathlib.Path(TMP).mkdir(parents=True)
        board.HOME = pathlib.Path(TMP)
        board.BOARD = board.HOME / "board"
        board.IDEAS = board.BOARD / "ideas"
        board.CARDS = board.BOARD / "cards"

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def _card(self, **extra):
        work = board.HOME / "ws"
        work.mkdir(parents=True, exist_ok=True)
        spec = work / "specs" / "demo" / "spec.md"
        spec.parent.mkdir(parents=True, exist_ok=True)
        spec.write_text(
            "# Spec\n\n## Problem and user\nDemo.\n\n## Requirements\nR1 Demo.\n\n"
            "## Acceptance criteria\nC1 (R1) [output] works. how: run it\n"
            "C2 (R1) [content] is clear. how: read it\n\n## Out of scope\nNone.\n"
            "## Assumptions\nNone.\n## Changelog\n- initial\n",
            encoding="utf-8",
        )
        card = {
            "id": board.new_id("card"),
            "title": "Demo card",
            "column": "todo",
            "ideaId": None,
            "specPath": str(spec),
            "workdir": str(work),
            "goal": "Build the demo",
            "rounds": 4,
            "approveSpec": False,
            "stopOnRecurring": True,
            "runKey": None,
            "runPid": None,
            "startingAt": None,
            "createdAt": board.now(),
            "updatedAt": board.now(),
        }
        card.update(extra)
        return board.save_card(card)

    def test_column_from_run_maps_factory_states(self):
        self.assertEqual(board.column_from_run({"state": "running"}), "development")
        self.assertEqual(board.column_from_run({"state": "spec_approval"}), "review")
        self.assertEqual(board.column_from_run({"state": "awaiting_approval"}), "review")
        self.assertEqual(board.column_from_run({"state": "constitution_violation"}), "review")
        self.assertEqual(board.column_from_run({"state": "recurring"}), "review")
        self.assertEqual(board.column_from_run({"state": "passed"}), "review")
        self.assertEqual(board.column_from_run({"state": "passed", "human": {"verdict": "accepted"}}), "done")
        self.assertEqual(board.column_from_run({"state": "failed"}), "review")
        self.assertEqual(board.column_from_run({"state": "shipping"}), "shipping")
        self.assertEqual(board.column_from_run({"state": "shipped"}), "done")
        self.assertEqual(board.column_from_run({"state": "shipped_rolled_back"}), "review")

    def test_signals_column_is_first(self):
        self.assertEqual(board.COLUMNS[0], "signals")
        self.assertEqual(board.COLUMN_LABELS["signals"], "Signals")
        self.assertIn("shipping", board.COLUMNS)
        self.assertEqual(board.COLUMNS.index("shipping"), board.COLUMNS.index("review") + 1)

    def test_sync_moves_card_into_review_on_spec_approval(self):
        card = self._card(column="development", runKey="run-1")
        board.sync_card_with_runs(card, {"run-1": {"key": "run-1", "state": "spec_approval", "human": None}})
        self.assertEqual(card["column"], "review")

    def test_sync_moves_accepted_delivery_to_done(self):
        card = self._card(column="review", runKey="run-1")
        board.sync_card_with_runs(card, {"run-1": {"key": "run-1", "state": "passed", "human": {"verdict": "accepted"}}})
        self.assertEqual(card["column"], "done")

    def test_double_start_guard_blocks_second_start(self):
        card = self._card(column="development", startingAt=board.now(), runPid=None)
        ok, reason = board.can_start_run(card)
        self.assertFalse(ok)
        self.assertIn("already triggered", reason)

    def test_double_start_guard_blocks_live_run(self):
        card = self._card(column="development", runKey="r1", runState="running")
        ok, reason = board.can_start_run(card)
        self.assertFalse(ok)
        self.assertIn("already linked", reason)

    def test_move_to_development_starts_once(self):
        card = self._card()
        fake = mock.Mock(pid=424242)

        with mock.patch.object(board, "find_claude", return_value="/usr/bin/claude"), \
             mock.patch("board.subprocess.Popen", return_value=fake) as popen, \
             mock.patch.object(board, "pid_alive", return_value=False):
            moved = board.move_card(card["id"], "development", {})
        self.assertEqual(moved["column"], "development")
        self.assertEqual(moved["runPid"], 424242)
        self.assertIsNotNone(moved["startingAt"])
        self.assertTrue(popen.called)

        with mock.patch.object(board, "find_claude", return_value="/usr/bin/claude"), \
             mock.patch("board.subprocess.Popen") as popen2, \
             mock.patch.object(board, "pid_alive", return_value=False):
            with self.assertRaises(RuntimeError):
                board.move_card(card["id"], "development", {})
        self.assertFalse(popen2.called)

    def test_create_card_from_spec_lands_in_todo(self):
        work = board.HOME / "project"
        work.mkdir()
        card = board.create_card_from_spec({
            "title": "Invoice helper",
            "spec": "# Spec\n\n## Problem and user\nUsers need invoices.\n\n"
                    "## Requirements\nR1 Parse files.\n\n"
                    "## Acceptance criteria\nC1 (R1) [output] prints JSON. how: run\n"
                    "C2 (R1) [content] matches fields. how: read\n\n"
                    "## Out of scope\nUI\n## Assumptions\nUTF-8\n## Changelog\n- draft\n",
            "workdir": str(work),
            "rounds": 3,
            "approveSpec": True,
        })
        self.assertEqual(card["column"], "todo")
        self.assertTrue(pathlib.Path(card["specPath"]).is_file())
        self.assertEqual(card["rounds"], 3)
        self.assertTrue(card["approveSpec"])

    def test_refuse_move_back_to_todo_while_running(self):
        card = self._card(column="development", runState="running", runKey="r1", runPid=1)
        with mock.patch.object(board, "pid_alive", return_value=True):
            with self.assertRaises(RuntimeError):
                board.move_card(card["id"], "todo", {"r1": {"key": "r1", "state": "running"}})


class BoardPromptFlags(unittest.TestCase):
    def test_factory_prompt_budget_and_flags(self):
        card = {
            "title": "Demo",
            "specPath": "/tmp/specs/x/spec.md",
            "rounds": 3,
            "approveSpec": True,
            "stopOnRecurring": False,
            "budget": "250000",
        }
        prompt = board.factory_prompt(card)
        self.assertIn("--rounds 3", prompt)
        self.assertIn("--approve-spec", prompt)
        self.assertIn("--no-recurrence-stop", prompt)
        self.assertNotIn("--no-stop-on-recurring", prompt)
        self.assertIn("--budget 250000", prompt)


class SpecPreviewTest(unittest.TestCase):
    def setUp(self):
        pathlib.Path(TMP).mkdir(parents=True, exist_ok=True)

    def test_preview_uses_problem_sentence_without_markdown(self):
        path = pathlib.Path(TMP) / "preview-spec.md"
        path.write_text(
            "# Spec\n\n## Problem and user\nOperators need JSON line items from receipt images.\n\n"
            "## Requirements\nR1 Extract line items.\n",
            encoding="utf-8",
        )
        preview = board._spec_preview(path)
        self.assertEqual(preview, "Operators need JSON line items from receipt images.")
        self.assertNotIn("#", preview)
        self.assertNotIn("Problem", preview)
