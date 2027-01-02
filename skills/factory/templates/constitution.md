---
version: 1
autonomy_level: 1
signals_per_week: 10
ship: allow
budgets:
  tokens: 200000
  usd: null
allowed_sources: [web, test]
web:
  max_rounds: 1
  max_queries_per_round: 8
  max_pages_per_round: 12
  domain_allowlist: []
  domain_denylist: []
amendments: []
---

# Constitution for {{PROJECT}}

<!-- DRAFT_NOTES -->

This file is owned by humans. The factory reads it and never edits it.
Every signal and every spec must cite the articles it respects (for example Article 2.1).

## Mission and non-goals

1.1 Mission: state who the product serves and what success looks like for {{PROJECT}}.
1.2 Non-goals: list work the factory must not pursue even when autonomy is high.

## Inviolable rules

2.1 MUST keep personal data and secrets on this machine unless a human opts into sharing.
2.2 MUST NOT commit secrets, tokens, private emails, hostnames, or absolute home paths.
2.3 MUST NOT start a factory run without a human moving a Planning board card to Development.
2.4 MUST require evidence links for every improvement signal; no evidence means no signal.
2.5 MUST force `--approve-spec` for any card that originated from an auto-discovered signal.
2.6 MUST NOT deploy or open a production ship without explicit `--ship`; `ship: forbid|require|allow` in frontmatter controls policy.

## Definition of ready

3.1 Ready work has a clear problem, scenarios, requirements, and checkable acceptance criteria.
3.2 Ready auto-discovered work also cites constitution articles and survives human review of the spec.
3.3 Work that violates this constitution is not ready; status is `constitution_violation`.

## Evolution policy

4.1 Autonomy level 0: observe and log only; do not propose signals to the board.
4.2 Autonomy level 1: the agent may propose fixes and small improvements only.
4.3 Autonomy level 2: the agent may also propose new features that fit the mission.
4.4 Autonomy level 3: the agent may also propose new modules; humans still approve specs.
4.5 MUST NOT change areas the amendments log marks as off-limits.

## Technical, data, privacy and security constraints

5.1 Prefer local-only tooling and the Python standard library for Factory helpers.
5.2 MUST NOT add telemetry that leaves the machine.
5.3 Dependency and security changes need an explicit rationale and evidence in the spec.
5.4 Data retention and deletion follow the human's published policy for {{PROJECT}}.
