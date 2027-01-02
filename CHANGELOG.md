# Changelog

## 1.6.0 — 2027-01-02

Local planning board in the cockpit.

- **Planning board** tab: Ideas workspace (chat with the local Claude Code CLI; optional `ANTHROPIC_API_KEY` fallback for ideas/spec only), **Turn into spec** (factory-format markdown with acceptance criteria, edit/confirm), and a kanban (**To do**, **Development**, **Review**, **Done**).
- Moving a card to **Development** (pointer drag or **Move to…**) starts a `/factory` run for that spec through Claude Code (`claude -p`), reusing the existing spec path so Spec refines/freezes instead of replacing it. Respects `--rounds`, `--approve-spec`, and `--no-stop-on-recurring`. Double-start guarded.
- Card columns sync from run status: running → Development; `spec_approval`, recurring escalation, blocked/failed, and deliveries awaiting accept/reject → Review; accepted → Done.
- Data under `$FACTORY_HOME/board` (ideas, cards, workspaces, logs). Server still binds to `127.0.0.1` only; no telemetry.
- **Touch / tablet:** pointer-event kanban dragging with a visible drop target (HTML5 DnD does not fire on iPad Safari), accessible **Move to…** control on every card, larger tap targets, and a responsive board/overview layout (no hover-only controls). The 3s state poll leaves the kanban DOM alone while a drag is in progress so the drop highlight does not vanish mid-gesture.
- **Reverse proxy / Tailscale Serve:** frontend uses relative `/api/…` paths. Mutating requests check `Host` and `Origin`; set `FACTORY_TRUSTED_ORIGINS` (comma-separated hosts or origins) so a private MagicDNS / Serve hostname is accepted without turning protection off. Documented under “Open the cockpit from another device with Tailscale”.
- Unit tests: `skills/factory/tests/test_board.py` plus Host/Origin / `FACTORY_TRUSTED_ORIGINS` coverage in `test_cockpit_e2e.py` (picked up by `python3 -m unittest discover -s skills/factory/tests`).

## 1.5.0 — 2027-01-02

Three loop safeguards. Thanks to Alex Liverant for suggesting these safeguards.

- **Recurring-finding stop.** When a validation finding that was fixed in an earlier round comes back, the loop stops before spending its remaining rounds and returns the status `recurring`. An Opus agent writes down the likely structural cause and the options, and the main agent asks the user how to proceed. A finding is the same when the same criterion id fails again after passing, or when an issue comes back at the same place with materially the same description; validators can also link a new issue to a finding fixed earlier. On by default; `--no-recurrence-stop` (`stopOnRecurrence: false`) disables the stop and still records recurrences.
- **Acceptance-criteria approval gate.** `--approve-spec` (`approveSpec: true`) pauses after the planner has challenged the spec and before implementation, with the status `awaiting_approval`. The user approves or edits the criteria; the relaunch with `approved: true` keeps the spec frozen. Off by default.
- **Assumption check.** Before planning, the main agent's `assumptions` about the existing project and the spec writer's assumptions are checked against the code and marked confirmed, wrong, or unverifiable. Wrong ones are corrected in the brief and, when needed, in the spec. Results are returned in `assumptionCheck`. On by default; `--no-assumption-check` disables it.
- The cockpit shows the new statuses, recurring findings, assumption checks, and the recurrence diagnosis. Hand-offs do not count towards autonomy.
- Fixed: the workflow result referenced `crossLog` outside the round loop where it was declared, so a run failed at its final step.
- Added `tests/` with Node tests for recurrence detection and a simulated run of the loop with fake agents.
- Development ontology `dev-v1` (`skills/factory/ontology/dev-v1.json`): the memory graph gains typed run, role, criterion, finding, decision and check nodes with relations (`targets`, `worked on`, `has criterion`, `yields`, `about`, `verdict`, `evidenced by`, `enforced by`). `ontology.py` validates a graph against the vocabulary and `cockpit.memory()` enriches the flat graph from runs, lessons and local transcripts.
- Lesson documents may carry `ontology`, `appliesTo`, `evidenceRefs` and `enforcedAs`; exported run records include `ontology: "dev-v1"`.
- `docs/demo/generate.py` writes ontology fields, a validator issue and accepts `FACTORY_DEMO_DATA` to choose where the demo project folders go.
- Unit and end-to-end tests under `skills/factory/tests/`.
- Repository guardrails: CI workflow (`test` check), CODEOWNERS, pull-request template, `SECURITY.md`, `docs/repository-guardrails.md`, and a ruleset protecting `main` and `v*` tags.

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
