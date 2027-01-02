# Factory evals

They answer one question: does the factory still do what it used to, after a change to it? The design follows Anthropic's "Demystifying evals for AI agents".

- **Task:** a fixed request, its starting files and a reference solution, in `tasks/<id>/`.
- **Trial:** one run of the factory on a task, in its own clean folder. Results vary, so there are several.
- **Grader:** `grade.py`, plain code that checks the outcome. It ignores the path taken and what the agents claim.
- **Suites:** `capability` holds what the factory may still fail. A task that always passes graduates to `regression`, where anything below 100% is a regression.

## Running them

1. `python3 ${CLAUDE_SKILL_DIR}/evals/evals.py check` (or `gate`) proves the graders: solution passes, untouched start fails. No agents are used. CI runs `evals.py gate --min-pass-rate 1.0`. With `--batch <id>` after a graded run, `gate` also fails when the suite pass rate is below the threshold.
2. Tell the user how many trials will run. Each is a complete factory run: at least 5 agents, several minutes and, going by past runs, one to two dollars at API prices. Default: 3 trials of every task. With `--trials 1`, or `--task <id>`, it is a quick look and not a measurement. If the user did not choose a size and the default means more than 6 trials, ask first.
3. `python3 ${CLAUDE_SKILL_DIR}/evals/evals.py prepare [options]` prints `scriptPath` and `args`: pass them to Workflow exactly as printed.
4. When it ends: `python3 ${CLAUDE_SKILL_DIR}/evals/evals.py grade <batch> <output-file>`. Exit code 1 means a regression.

Do not record these runs with `metrics.py`, write lessons from them or pass lessons to them: the comparison is of the loop alone.

## Reading the result

- Read the transcript of every failed trial before blaming the factory. A failure must be fair: if the request allowed what the grader refused, fix the task.
- **False approval:** the validators passed work that the grader failed. This is the most serious signal, because in real use nobody would notice.
- With 3 trials, one failure is a hint. Repeat that task with more trials before changing the factory because of it.
- Report per task: passes, the previous version, what failed, and false approvals. Offer to graduate tasks that always pass (`evals.py graduate <id>`).

## Adding tasks

The best source is a delivery the user rejected: `$FACTORY_HOME/verdicts.json` (default `$CLAUDE_CONFIG_DIR/factory` or `~/.claude/factory`). Rebuild the situation with invented names and data, never the real ones. The request must be clear enough that two people would agree on what passes, and must state everything that the grader checks. Include cases where the right answer is to do nothing. Run `check` afterwards. The article suggests 20 to 50 tasks; there are few so far, so grow the set whenever something real fails.

## A/B: does a change to the factory help?

Use this before keeping a change to `factory.js`, `SKILL.md` or anything the loop reads. `/factory evals --ab <old> <new>` compares the old and the new version on the same tasks.

1. `python3 ${CLAUDE_SKILL_DIR}/evals/evals.py check`. Stop if a grader is broken.
2. `<old>` and `<new>` are plugin folders, skill folders or `factory.js` files. Keep a copy of the old version before changing it.
3. Tell the user the cost: each task runs twice per trial (once per version), and each run is a complete factory run. Default: `--trials 1`, so 12 runs for the 6 tasks.
4. `python3 ${CLAUDE_SKILL_DIR}/evals/evals.py ab-prepare <old> <new> [--trials N] [--task ID ...]` copies both versions, gives them the labels A and B at random, and prints `scriptPath` and `args`. Pass them to Workflow exactly as printed. The workflow is not told which label is which.
5. When it ends: `python3 ${CLAUDE_SKILL_DIR}/evals/evals.py ab-grade <batch> <output-file>`. The judge compares A and B without knowing which is which: first the pass rate, then fewer false approvals, then fewer rounds. Only then are the labels revealed. Exit code 0 means the new version won and may be kept; exit code 1 means a tie or a win for the old version, and the old one stays.

The result is saved in `$FACTORY_HOME/evals/ab/<batch>.json` and shown in the cockpit, in Factory extras. With one trial per task the result is a hint; repeat with more trials before deciding on a close result.
