---
version: 1
autonomy_level: 2
signals_per_week: 12
ship: allow
budgets:
  tokens: 300000
  usd: null
allowed_sources: [web, test]
web:
  max_rounds: 1
  max_queries_per_round: 8
  max_pages_per_round: 12
  domain_allowlist:
    - github.com
    - docs.anthropic.com
  domain_denylist: []
amendments:
  - version: 1
    summary: Initial constitution for the public Factory skill.
    by: human
  - version: 2
    summary: Allow opt-in --ship; never silent auto-deploy.
    by: human
---

# Constitution for Factory

Human-owned standing rules for the Claude Code `/factory` skill and its local cockpit.
The factory never edits this file. Signals and specs must cite articles they respect.

## Mission and non-goals

1.1 Mission: turn a written request into a finished, checked deliverable with a frozen spec, separate roles, and a human verdict.
1.2 Mission: keep the loop local-first, observable in the cockpit, and honest about what passed.
1.3 Non-goal: become a hosted SaaS, a telemetry product, or a silent auto-deployer.
1.4 Non-goal: replace human judgment on delivery acceptance, constitution amendments, or spend that leaves the machine.

## Inviolable rules

2.1 MUST keep personal data, tokens, and run artifacts on the local machine unless the human opts into shared memory.
2.2 MUST NOT commit secrets, API keys, private emails, hostnames, absolute home paths, or shared-memory artifact identifiers.
2.3 MUST NOT start a factory run without a human moving a Planning board card to Development (or typing `/factory`).
2.4 MUST require evidence links for every improvement signal; without evidence there is no signal.
2.5 MUST force `--approve-spec` for cards that originated from auto-discovered signals.
2.6 MUST NOT weaken or silently edit locked acceptance tests after the freeze.
2.7 MUST stop and hand the decision to the human when a fixed finding comes back, unless they disabled that stop.
2.8 MUST NOT deploy or open a production ship PR without an explicit `--ship` in the request; silent auto-deploy is forbidden.
2.9 Constitution frontmatter `ship: forbid` blocks shipping; `ship: require` means accepted work should be shipped when configured; default `ship: allow` is opt-in only.

## Definition of ready

3.1 Ready work has problem, scenarios, requirements, acceptance criteria (content and output), out of scope, assumptions, and changelog.
3.2 Ready auto-discovered work also cites constitution articles, names its source (`web` or `test`), and waits for human promotion or spec confirmation.
3.3 A constitution violation means the work is not ready; report status `constitution_violation`.

## Evolution policy

4.1 Off-limits without a human amendment: removing local-only defaults, adding required cloud accounts, or bypassing the Planning board human gate.
4.2 The agent may propose fixes, docs clarifications, eval improvements, and small UX polish (autonomy level 1).
4.3 The agent may also propose new features that fit the mission, such as cockpit panels or loop safeguards (autonomy level 2).
4.4 New top-level modules need autonomy level 3 and an approved spec; the factory still does not amend this constitution.
4.5 Importing ideas from other tools is welcome when evidence is cited and the proposal respects Articles 2.x.

## Technical, data, privacy and security constraints

5.1 Factory helpers use Python 3.8+ and the standard library only.
5.2 MUST NOT add telemetry that leaves the machine; shared memory is opt-in via the human's own artifact.
5.3 Cockpit binds to `127.0.0.1`; Tailscale Serve is optional and still not a public exposure.
5.4 Tests and CI must stay green; fictional demo data only in documentation screenshots.
5.5 Dependency changes need a security and maintenance rationale in the spec, with evidence links.
