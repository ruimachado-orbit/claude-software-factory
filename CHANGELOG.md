# Changelog

## 1.6.0 — 2027-01-02

Local planning board in the cockpit.

- **Planning board** tab: Ideas workspace (chat with the local Claude Code CLI; optional `ANTHROPIC_API_KEY` fallback for ideas/spec only), **Turn into spec** (factory-format markdown with acceptance criteria, edit/confirm), and a kanban (**To do**, **Development**, **Review**, **Done**).
- Dragging a card to **Development** starts a `/factory` run for that spec through Claude Code (`claude -p`), reusing the existing spec path so Spec refines/freezes instead of replacing it. Respects `--rounds`, `--approve-spec`, and `--no-stop-on-recurring`. Double-start guarded.
- Card columns sync from run status: running → Development; `spec_approval`, recurring escalation, blocked/failed, and deliveries awaiting accept/reject → Review; accepted → Done.
- Data under `$FACTORY_HOME/board` (ideas, cards, workspaces, logs). Still localhost-only; no telemetry.
- Unit tests: `python3 skills/factory/board.test.py`.

## 1.5.0 — 2027-01-02

Safeguards for the unattended loop. Thanks to Alex Liverant for suggesting these safeguards.

- **Recurring-finding stop** (on by default): if a validation finding that was reported and then fixed comes back—same criterion id or a materially matching signature—the loop stops before spending remaining rounds and returns `recurring` with a summary for the user. Disable with `--no-stop-on-recurring` (`stopOnRecurring: false`).
- **Acceptance-criteria approval gate** (off by default): `--approve-spec` pauses after the draft spec and assumption check with status `spec_approval`, so whoever is accountable can agree to or edit the criteria before they are frozen. Resume with `specApproved: true`.
- **Assumptions check** before plan/freeze: assumptions from framing and the spec are verified against the codebase (confirmed / wrong / unverifiable). Wrong ones correct the brief; unverifiable ones are returned and shown at the approval gate when it is on.
- Cockpit recognises the `recurring` and `spec_approval` statuses.
- Unit tests for recurring-finding detection in `skills/factory/findings.test.js`.

## 1.4.0 — 2027-01-01

First public release of the Claude Code `/factory` skill.

- Spec, plan, implement, validate, and fix loop, with a frozen spec and acceptance criteria.
- Local cockpit for runs, cost, lead time, lessons, and delivery verdicts.
- Optional shared memory through a Claude artifact that the installer configures; no account-specific artifact is bundled.
- Cross-model review through OpenCode, Codex, or Gemini, with a Claude fallback.
- Mutation checks when Stryker or mutmut is already installed.
- Blind dual builds for hard tasks.
- Optional lander (`--land`) that integrates queued changes in a temporary worktree.
- Eval suite with graders, capability/regression suites, and blind A/B comparison of factory versions.
- Per-project decision files: `specs/design-principles.md`, `specs/project-goals.md`, and `specs/empirical-research.md`.
- Cockpit, shared dashboard, workflow labels, and helper CLI messages are in English. Eval task fixtures stay in Portuguese.
- README documents cockpit observability: runs, step traces, tokens, cost, memory graph, evals, disk paths, and the local API.
- Shared-memory export does not send the machine hostname. `FACTORY_MACHINE_NAME` opts in to a chosen label; otherwise a local anonymous id is used. The project folder name is sent only when `FACTORY_SEND_PROJECT_NAME` is set.
