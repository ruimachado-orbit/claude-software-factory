# Changelog

## Unreleased

- Development ontology `dev-v1` (`skills/factory/ontology/dev-v1.json`): the memory graph gains typed run, role, criterion, finding, decision and check nodes with relations (`targets`, `worked on`, `has criterion`, `yields`, `about`, `verdict`, `evidenced by`, `enforced by`). `ontology.py` validates a graph against the vocabulary and `cockpit.memory()` enriches the flat graph from runs, lessons and local transcripts.
- Lesson documents may carry `ontology`, `appliesTo`, `evidenceRefs` and `enforcedAs`; exported run records include `ontology: "dev-v1"`.
- `docs/demo/generate.py` writes ontology fields, a validator issue and accepts `FACTORY_DEMO_DATA` to choose where the demo project folders go.
- Unit and end-to-end tests under `skills/factory/tests/`.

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
