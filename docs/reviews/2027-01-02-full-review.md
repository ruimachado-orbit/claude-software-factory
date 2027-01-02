# Factory 2.3.0 full review

**Version reviewed:** commit `ddb1f3d` / Factory 2.3.0  
**Date:** 2027-01-02  
**Branch:** `cursor/factory-review-cockpit-qa-3794`  
**Also present at review time:** `a1a6381` (`docs: seed Factory cockpit visual QA states in the demo generator`) on the same branch. Plugin code, helpers, cockpit HTML, and version strings are unchanged from `ddb1f3d`. Board screenshots in `docs/images/` were recaptured after that seed; Overview screenshots were not.  
**Scope:** research-only review of docs, skills, helpers, cockpit, tests, CI, config examples, and the beginners PDF. No version bump and no code changes in this pass.

## Summary

Factory 2.3.0 ships `--ship`, the breaker, land factory gates, and the factory-guide skill. Plugin metadata, README headline, CHANGELOG, `docs/releases/v2.3.0.md`, and the PDF all say 2.3.0. The cockpit footer does **not** show a plugin version.

The highest-impact defects found while reading and exercising the code:

1. `constitution.py` and `signals.py` accept `--workdir` only **before** the subcommand, while README, both skills, `factory.js`, and the helper docstrings put `--workdir` **after** the subcommand. Those documented commands exit 2.
2. The stdlib YAML parser keeps inline `#` comments, so `.factory/ship.example.yaml` (`strategy: git_revert   # or: custom`) fails `ship.py validate`.
3. `GET /` and `GET /ping` skip the Host check that README says every request must pass.
4. After adding the Ship stage, the production-line CSS and hardcoded node indices still assume six columns.
5. `git_revert` rollback runs `git revert HEAD` on whatever branch is checked out (the ship branch), not `base_branch`.
6. Default `evals.py gate --suite regression` cannot score a graded batch because every shipped task is `capability`.

Safe 2.3.1 work is listed in [Safe fixes for 2.3.1](#safe-fixes-for-231). Risky redesigns are listed separately and should wait.

## Findings

| Area | Finding | Severity | Action |
|---|---|---|---|
| README | Headline, install, and 2.3.0 feature sections match plugin version 2.3.0. | polish | OK |
| README | Documented helper commands put `--workdir` after the subcommand (`constitution.py show --workdir .`, `signals.py routines list --workdir .`, cron `signals.py routines run … --workdir .`). Argparse on those two helpers only accepts `--workdir` before the subcommand; the README forms exit 2. `ship.py … --workdir .` works because that flag lives on the subparser. | bug | Recommend fix: document `--workdir` before the subcommand, and/or accept `--workdir` on each subparser. |
| README | Usage flags table covers `--rounds`, `--budget`, `--approve-spec`, `--no-recurrence-stop`, `--no-assumption-check`, `--no-breaker`, `--land`, `--ship`, `--dry-run`. Land helper flags `--no-factory-gates`, `--no-evals-gate`, `--gates` appear only in the land paragraph, not the main usage block. | doc drift | Recommend fix: add the land helper flags to the usage/land docs. |
| README | Mermaid mixes the signals board path with the build loop. `factory.js` phases are Spec → Plan → Implement → Validate → Fix, plus a Ship metadata phase that the workflow never enters (`shipRequested` is recorded only). Assumption check runs at the start of Plan, while the diagram places it between Spec and Plan. Constitution check is inside Spec. Mutation runs only inside the output validator when `mutate` is set. Ship/land run in the main agent after the workflow, which the lower diagram does show. | inconsistency | Recommend fix: align mermaid labels with `factory.js` phases and note that Ship is post-acceptance, not a workflow agent phase. |
| README | Relative links checked: PDF, LICENSE, docs/images/*, in-page anchors for Shipping and ontology. Image files exist. | polish | OK |
| README | Screenshots are not current for 2.3.0 Overview: `cockpit-overview.png`, `cockpit-step-trace.png`, `cockpit-evals.png`, and `cockpit-memory-graph.png` still show a six-node line ending in Delivery, “The five factory steps” without Ship, and no ship log. Planning-board shots (recaptured 2027-01-02) mention Shipping in the helper text but crop Shipping/Done off-canvas at desktop and 1024px; they also show `/tmp/factory-shot-…` workdirs and “Claude Code not found”. Phone 390px board shot crops the routines table (`Stat us`) and the To do column. | doc drift | Recommend fix: regenerate Overview and board screenshots from `docs/demo/generate.py` after the production-line CSS fix, with Shipping and Done visible and demo workdirs that are not `/tmp/factory-shot-…`. |
| README | Observability still says “version-1.4 extras”. Production line in current HTML is Spec/Plan/Implement/Validate/Fix/Ship plus Delivery. | doc drift | Recommend fix: describe 2.3 extras (breaker, ship log, Shipping column). |
| README | Endpoint table documents `GET /` and `GET /ping` as auth none, and says requests must present Host `127.0.0.1` / `localhost` or `FACTORY_TRUSTED_ORIGINS`. Live probe: `GET /` and `GET /ping` with `Host: evil.example` return 200. `/api/state` correctly returns 403. | bug | Recommend fix: apply `host_allowed()` to `GET /` and `GET /ping` (keep `/ping` tokenless). |
| README | Endpoint table omits implemented routes: `GET /api/board/cards/<id>`, `POST /api/board/cards/<id>`, `POST /api/board/cards/<id>/link`. | doc drift | Recommend fix: add the missing board endpoints. |
| README | Evals section still tells readers to run `evals.py check`. CI and 2.0 notes use `evals.py gate`. | doc drift | Recommend fix: say `check` or `gate`; prefer `gate` to match CI. |
| README | `FACTORY_HOME` default is documented as `~/.claude/factory`. `cockpit.py` defaults to `$CLAUDE_CONFIG_DIR/factory`; other helpers ignore `CLAUDE_CONFIG_DIR`. | inconsistency | Recommend fix: document the split, then make every helper use the same default. |
| README | Layout list omits `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, `LICENSE`, the PDF, `docs/releases/v2.0.0.md`, and `.github/`. | doc drift | Recommend fix: complete the layout list. |
| README | Config table omits `FACTORY_GH`, `ANTHROPIC_API_KEY`, and `FACTORY_DEMO_DATA` (the last is mentioned only in the screenshot paragraph). | doc drift | Recommend fix: add the missing variables. |
| README | Cockpit “Overview stays observational aside from verdicts” is mostly true; Planning board writes cards and can start `/factory`. Token auth, bind `127.0.0.1`, and Tailscale instructions match `cockpit.py` aside from the Host gap on `/` and `/ping`. | polish | OK |
| skills/factory/SKILL.md | `argument-hint` lists produce flags, `--ship --dry-run`, `signals [routine]`, and `constitution init`. It omits `cockpit`, `cockpit stop`, `evals`, `evals --ab`, `signals --source/--dry-run`, `constitution init --draft/--force`, `constitution show/check`. | inconsistency | Recommend fix: complete `argument-hint` to match README usage. |
| skills/factory/SKILL.md | Signals and constitution CLI lines use `--workdir` after the subcommand, which fails today. | bug | Recommend fix: use `signals.py --workdir … run` and `constitution.py --workdir … init`. |
| skills/factory/SKILL.md | `--land` / `--ship` sections match helper roles. Land command example omits `--no-factory-gates` / `--no-evals-gate` / `--gates`. | doc drift | Recommend fix: mention the land gate flags next to `lander.py land`. |
| skills/factory/SKILL.md | Hardcoded `~/.claude/factory/verdicts.json` and `~/.claude/factory/memory/lessons.json` ignore `FACTORY_HOME` and `CLAUDE_CONFIG_DIR`. | inconsistency | Recommend fix: tell the agent to read `$FACTORY_HOME` (default depends on `CLAUDE_CONFIG_DIR` once helpers agree). |
| skills/factory/SKILL.md | Breaker, ship, constitution, and evals hand-off otherwise match `factory.js` args (`breakerHelper`, `ship`, `shipDryRun`) and post-acceptance `ship.py`. | polish | OK |
| skills/factory-guide/SKILL.md | Drift test only checks that each top-level script name appears in the guide. Module map lists the 2.3 helpers. | polish | OK |
| skills/factory-guide/SKILL.md | Common commands `constitution.py init --workdir .` and `signals.py routines validate --workdir .` fail with argparse exit 2. `ship.py validate --workdir .` works. | bug | Recommend fix: correct the command order in the guide. |
| skills/factory-guide/SKILL.md | Flags table default cell for `--no-assumption-check` says `on` (the check is on; the flag is off). `--dry-run` is listed only as `--ship --dry-run`. Land gate flags are missing. Cockpit flags omit `--stop` and `--no-open`. | inconsistency | Recommend fix: correct defaults and list the missing flags. |
| skills/factory-guide/SKILL.md | Overview is described as showing “breaker/cross-review quality”. Cross-model quality is rendered from `quality.json`; breaker proven/discarded lists are not. Stage list includes Ship, but CSS still lays out six header columns. | inconsistency | Recommend fix: surface breaker in the cockpit, then keep the guide text; fix the production-line CSS. |
| AGENTS.md | Correctly points builders to `skills/factory/SKILL.md` and operators to `skills/factory-guide/SKILL.md`, and mentions opt-in `--land` / `--ship`. No version string. | polish | OK |
| CHANGELOG / versions | `plugin.json` 2.3.0, `marketplace.json` 2.3.0, README “Factory 2.3.0”, CHANGELOG 2.3.0 dated 2027-01-02, `docs/releases/v2.3.0.md`, PDF “FACTORY 2.3.0”. | polish | OK |
| CHANGELOG / versions | Cockpit footer / header show no plugin version (`2.3.0` is absent from `cockpit.html` and `cloud/index.html`). Eval UI shows the factory.js hash, not the plugin version. | inconsistency | Recommend fix: show plugin version 2.3.1 in the cockpit chrome after the bump. |
| CHANGELOG / versions | 2.3.0 notes say breaker proven/discarded lists appear in the cockpit. `cockpit.py` `launch()` does not copy `result.breaker`; `cockpit.html` never mentions breaker; `quality.json` extras read `mutation` and `crossModel` only. | bug | Recommend fix: surface `breaker` from the workflow result (and `quality.json` if written) in run detail / Overview. |
| CHANGELOG / versions | `.factory/signals.example.yaml` header still says “Factory 2.2”. Cockpit copy still says “the cycle that version 1.4 adds” and “The five factory steps” while rendering six cards (Ship added). Duplicate headings “5. Ship log” and “5. A/B”. | doc drift | Recommend fix: refresh those strings for 2.3.1. |
| CHANGELOG / versions | `docs/releases/` has v2.0.0–v2.3.0. README layout starts at v2.1.0. | doc drift | Recommend fix: list v2.0.0 or drop the partial list. |
| PDF | Version banner, `--ship`, breaker, land gates, six-column board, constitution `ship:` policy, and factory-guide pointer match 2.3.0 at a high level. PDF was not edited. | polish | OK |
| PDF | Parallel-validate box “Mutation+Evals” says planted-bug check “& CI evals gate”. CI `evals.py gate` is not a Validate-phase grader; mutation is optional and inside the output validator. | doc drift | Defer: PDF rebuild after 2.3.1; record the mismatch only. |
| PDF | Control flags omit `--no-assumption-check`. Loop nickname “Build” vs code phase “Implement”. | doc drift | Defer: PDF-only wording; do not edit the PDF in 2.3.1 unless regenerating it. |
| PDF | First-10-minutes step `cp .factory/signals.example.yaml .factory/signals.yaml` only works inside this repository, not after a marketplace install. | doc drift | Defer: PDF copy; README already says copy the example when present. |
| PDF | “Signals run locally with no extra API keys” is fair (Claude Code web tools). `--land` “merges” is loose: lander cherry-picks in a temp worktree and fast-forwards. | polish | OK |
| Config examples | `.factory/signals.example.yaml` parses, migrates to routines `github-top-vs-us` and `product-tests`, and `validate_config` returns no errors. Comment still says Factory 2.2. Non-functional example still calls `evals.py check`. | polish | Recommend fix: bump the comment and point the example at `evals.py gate` if that is the CI command. |
| Config examples | `.factory/ship.example.yaml` fails validation: parser stores `rollback.strategy` as `git_revert   # or: custom`. Same failure for `ship.py example-config`. Copied example cannot ship until the comment is stripped or the parser drops inline comments. | bug | Recommend fix: strip inline comments in `parse_simple_yaml`, and/or move the comment off the value line; add a test that the shipped example validates. |
| Config examples | Repo constitution `.factory/constitution.md` loads with `errors: []`, `ship: allow`, required sections present. Frontmatter `version: 1` while amendments include version 2; validator does not require those to match. Template constitution is structurally valid. | inconsistency | Recommend fix: set constitution `version` to 2 or document that amendment versions can lead. |
| Config examples | `constitution.py check` of the constitution file itself reports MUST NOT phrase hits (articles 2.2, 2.3, 2.6, 2.8, 5.2) because the checker substring-matches forbidden phrases. A spec that quotes a rule without citing it can false-fail. | bug | Defer: tighten the MUST NOT heuristic so quoting a prohibition is not a violation; keep citation checks. |
| ship.py | `--ship` pipeline, missing config → `ship_blocked`, constitution `forbid` → `ship_forbidden`, dry-run skips real hooks in tests, smoke failure records rollback. HOME ignores `CLAUDE_CONFIG_DIR`. | inconsistency | Recommend fix: default HOME like `cockpit.py`. |
| ship.py | `run_cmd(..., shell=True)` plus `git push -u origin {branch}` and `gh pr create --base {base} --head {branch}` interpolate branch/base into a shell string. `--branch` / `--base` / `branch_prefix` with metacharacters are injectable. `deploy_cmd` / smoke / rollback commands are intentionally shell. | bug | Recommend fix: pass git/gh argv lists (`shell=False`) and reject branch names that are not `[\w./-]+`. |
| ship.py | `gh` binary is interpolated unquoted (`FACTORY_GH` or `gh`). A path with spaces breaks the command. | bug | Recommend fix: argv list for `gh`. |
| ship.py | After creating the ship branch, the helper never checks out `base_branch` before deploy. `git_revert` rollback runs `git revert --no-edit HEAD && git push origin HEAD` on the current branch (the ship branch), not main. Tests use `rollback.strategy: custom`, so this path is untested. | bug | Recommend fix: check out/pull `base_branch` after merge, revert the merge commit on that branch, then redeploy. Add a test with a fake git runner. |
| ship.py | `--dry-run` still persists a ship log and, with `--card`, moves the card to Done and sets `runState: shipped`. README says dry-run does not push, merge, or deploy; it does not say the board stays unchanged. | bug | Recommend fix: skip card mutation on dry-run; mark the log `dry_run: true` (already stored) and leave the card in Review. |
| ship.py | Two ships in the same UTC second overwrite `$FACTORY_HOME/ship/YYYYMMDD-HHMMSS.json`. | polish | Recommend fix: include a short unique suffix in the log filename. |
| ship.py | Smoke URL fetch follows redirects via `urllib` with no allowlist (config-owned URLs). Acceptable for opt-in ship; document that smoke URLs are fetched from the Factory host. | polish | OK |
| ship.py | Secrets: ship logs store command output tails, not tokens. `gh` uses the user environment. | polish | OK |
| lander.py | Factory gates, `--no-factory-gates`, `--no-evals-gate`, `--gates`, bisect of a combined failure: unit test covers two commits that pass alone and fail together. User `--check` and `--gates` run with `shell=True` (caller-supplied). | polish | OK |
| lander.py | `locked_acceptance_cmd` interpolates lock file paths into a shell string with only double quotes. A path containing `"` or `$` can break or inject. Paths are not confined to the worktree (`../` in `criteria-lock.json`). Digest re-check is not actually performed despite the comment. Only the first 3 lock files are considered. | bug | Recommend fix: resolve paths under the worktree, reject `..`, run tests via argv, and verify recorded hashes. |
| lander.py | Locked `.py` files run `pytest` then fall back to `python3 file`. If pytest is missing and the file is not a script, the gate fails closed. | inconsistency | Recommend fix: detect pytest; otherwise run unittest/node as appropriate. |
| lander.py | Default evals gate is `evals.py gate --min-pass-rate 1.0` with default suite `regression`. All six tasks are `capability`, so a future `--batch` land gate would fail with “no trials for suite regression”. Without `--batch`, land only re-runs grader integrity of the Factory skill, not the project. HOME ignores `CLAUDE_CONFIG_DIR`. | bug | Recommend fix: default `--suite all` when no regression tasks exist, or document that land’s evals gate is Factory grader integrity only. |
| lander.py | Push only with `--push`. Dirty checkout of the target branch is refused. Worktree is always removed in `finally`. | polish | OK |
| signals.py | Routines, hop caps, weekly cap per workdir, never-auto-start, `--allowedTools WebSearch,WebFetch` are implemented. Example config validates. | polish | OK |
| signals.py | `--workdir` is a top-level flag only; docstring and README show it after the subcommand. Tests use the working order `["--workdir", …, "routines", "list"]`. | bug | Recommend fix: add `--workdir` to subparsers or document the required order everywhere. |
| signals.py | Test-source commands run with `shell=True` from project YAML. That is intended for local project checks; a hostile `signals.yaml` is equivalent to local code execution. | polish | OK |
| signals.py | `turn_signal_into_spec` / spec writer will `mkdir` a missing workdir, while `board.create_card_from_spec` requires an existing directory. Inconsistent path policy. | inconsistency | Recommend fix: use one workdir policy (existing dir, or only under `FACTORY_HOME/board/workspaces`). |
| signals.py | Evidence `file://` paths to test logs under `FACTORY_HOME` can appear on cards (seen in board flow). Local cockpit showing local paths is allowed by README privacy notes. | polish | OK |
| signals.py | HOME ignores `CLAUDE_CONFIG_DIR`. | inconsistency | Recommend fix: share one HOME helper. |
| board.py | Idea/card ids are regex-validated. Claude calls use argv lists, not a shell. Run start uses `Popen` argv. Signals → Development is refused. Double-start guard exists. | polish | OK |
| board.py | `create_card_from_spec` writes `specs/<slug>/spec.md` under any existing workdir the client supplies (token required). Acceptable for a local token-gated cockpit; no extra confinement. | polish | OK |
| board.py | `factory_prompt` can interpolate card `budget` into the `/factory` prompt without sanitising. Card JSON is local. | polish | Recommend fix: coerce budget to the same token/`$` forms `factory.js` accepts. |
| board.py | API-key fallback sends idea text to Anthropic when `ANTHROPIC_API_KEY` is set; key is not logged. Default board model id `claude-sonnet-4-20250514` is stale relative to cockpit price families (`sonnet-5-6`). | polish | Recommend fix: default the fallback model to a currently priced id, or require `FACTORY_BOARD_MODEL`. |
| board.py | `--plugin-dir` is the repo root only when `.claude-plugin/plugin.json` exists beside `skills/`. Installed skill copies omit it. Documented limitation. | polish | OK |
| board.py | Card launch flags: `--rounds`, optional `--approve-spec`, `--no-recurrence-stop`, `--budget`. Does not pass `--land`, `--ship`, or `--no-breaker`. Board-started runs cannot ship unless the user later asks. | inconsistency | Defer: add optional card flags for `--ship` / `--land` only with an explicit UI control. |
| board.py | HOME ignores `CLAUDE_CONFIG_DIR`. Cockpit and board can disagree if only `CLAUDE_CONFIG_DIR` is set. | bug | Recommend fix: same HOME default as cockpit. |
| cockpit.py | Token file mode 600 on create; `hmac.compare_digest` for `X-Token` (length mismatch returns False on this Python). Mutating calls check Origin when present. Bind is `127.0.0.1`. `/api/*` enforces Host + token. | polish | OK |
| cockpit.py | `GET /` and `GET /ping` skip Host and token. Confirmed with a live server. README claims Host is required for requests. | bug | Recommend fix: Host-check `/` and `/ping`. |
| cockpit.py | `GET /api/signals/routines?workdir=` reads any directory’s signals config when the token is present. Token-gated local tool. | polish | OK |
| cockpit.py | `--cloud` replaces the first `Factory cockpit` only, so `cloud/index.html` has `<title>Factory memory</title>` and `<h1>Factory cockpit</h1>`. Rebuild test does not assert the heading. | bug | Recommend fix: replace both title and h1 (or replace all), rebuild `cloud/index.html`, assert both in `test_cloud_build_uses_same_vocabulary`. |
| cockpit.py | `launch()` stores constitution-related fields incompletely (`constitutionCheck` is not copied). Breaker/ship result fields are not copied onto the run. | bug | Recommend fix: copy `breaker`, `constitutionCheck`, `shipRequested` into the launch object the UI reads. |
| cockpit.py | Dead/unused: `extras()` sets `cross = []` and never fills it; `res = l.get("result")` is unused; `blind` is filled. | polish | Recommend fix: populate cross-model from launch results or drop the unused locals. |
| cockpit.py | `--serve` writes `cockpit.pid` without `HOME.mkdir`; first start via `--serve` alone can fail if `FACTORY_HOME` is missing. Normal start path creates the token dir first. | polish | Recommend fix: mkdir HOME in `--serve`. |
| cockpit.py | Scheduler swallows all exceptions. Token is not written to the access log (`log_message` is a no-op). Good. | polish | OK |
| cockpit.py | `CLAUDE_CONFIG_DIR` is honoured here and not in sibling helpers. | inconsistency | Recommend fix: one shared path helper. |
| cockpit.html / UX | No footer and no plugin version. Header is “Factory cockpit” plus view tabs. | polish | Recommend fix: add a footer `Factory 2.3.1`. |
| cockpit.html / UX | `STAGES` has 6 entries and `NODES` has 7 (includes Delivery), but `.st` is `repeat(6)` and `.cap` is `16.66%` / `-8.33%`. Production-line flow code still uses old six-node indices (`i===4` skip, `n===5` delivered colouring, loop on Validate/Fix). Visual QA: header counts and track nodes will misalign after Ship was inserted. | bug | Recommend fix: size the header/track to `NODES.length` (7) and recompute segment/loop indices from stage names. |
| cockpit.html / UX | Six kanban columns with min width ~240–260px; desktop README screenshot crops Review/Shipping/Done. Horizontal scroll exists; screenshots do not show it. Phone sheet actions look usable. Ideas collapse CSS is present. Tags wrap. | polish | Recommend fix: visual QA at 1280 / 1024 / 390 after CSS changes; recapture board shots showing all six columns or a clear scroll cue. |
| cockpit.html / UX | `.sig-actions{flex-wrap:nowrap}` plus `@media(max-width:720px)` hiding `.lbl` leaves icon-only Promote/Spec/Dismiss. Sheet still shows labels. | polish | Defer: optional label restore if visual QA finds the icon row unclear. |
| cockpit.html / UX | “The five factory steps” renders six cards; numbering repeats 5. Note for visual QA. | polish | Recommend fix: retitle and renumber. |
| cockpit.html / UX | Cross-model pill repeats the model name three times in the template. | polish | Recommend fix: print harness and model once. |
| cloud/index.html | Title/h1 mismatch as above. Same production-line CSS. Shared page still includes Planning board markup with `CLOUD=true`. | bug | Recommend fix: rebuild from cockpit.html after the h1/CSS fixes. |
| constitution.py | Required sections and article parse work on the repo constitution. `ship` frontmatter is read by `ship.py`, not validated here (unknown values become allow). | inconsistency | Recommend fix: validate `ship` is allow/forbid/require when present. |
| constitution.py | `--workdir` position vs docs/`factory.js` prompt `check --workdir … --text …` (exit 2). If the checker agent runs that command literally, constitution gating fails open or errors depending on agent recovery. | bug | Recommend fix: accept `--workdir` after `check`, and change the `factory.js` prompt to a command that works today. |
| constitution.py | Import from `.specify/` writes `.factory/constitution.md` once. `--force` can replace on init. | polish | OK |
| factory.js | Loop implements spec, constitution check, assumption check, plan, optional approval, lock, implement, parallel validate including breaker, fix, recurrence/budget/tamper stops, spec-first diagnosis. `--no-breaker` honoured. Ship is intent-only. | polish | OK |
| factory.js | Constitution helper invocation uses the broken `--workdir` order. | bug | Recommend fix: emit `constitution.py --workdir … check --text …`. |
| factory.js | `meta.phases` includes Ship, but no agent is launched with `phase: 'Ship'`. Validate and Fix are real agent phases. Cockpit maps role Ship if an agent used it; none do. | inconsistency | Recommend fix: drop Ship from workflow phases or document it as post-loop. |
| factory.js | Shell snippets in agent prompts interpolate paths (`codegraph`, `mutate`, `breaker`, constitution). Paths come from the skill dir / workdir. | polish | OK |
| factory.js | `job.dryRun` sets `SHIP_DRY_RUN` even without `ship`. Harmless intent flag. | polish | OK |
| breaker.py | Unproven findings discarded; failing command kept. Tests cover that. `--budget` is parsed and unused. Claude fallback returns empty findings and expects the workflow agent to `prove`. | inconsistency | Recommend fix: enforce `--budget` or drop the flag; document the prove hand-off. |
| breaker.py | Proof `path` may be absolute; `test_body` is written there with no workdir/scratch confinement. Proof `command` runs with `shell=True`. A hostile breaker model can write/run outside the tree. | bug | Recommend fix: confine writes to scratch or workdir; reject absolute paths outside those roots. |
| breaker.py | Proven findings are not automatically added to the locked suite; SKILL/README say they “should” join after the fix. | inconsistency | Defer: automatic lock update needs a criteria-revision protocol. |
| crossreview.py | Read-only OpenCode config denies `.env` reads. Harness order OpenCode → Codex → Gemini. `HOME` is `Path.home()` for tool search paths, not Factory data. | polish | OK |
| mutate.py | `--max-mutants` is unused. Copies project with symlinks. Skips when tools are missing. | polish | Recommend fix: honour `--max-mutants` or remove the flag. |
| metrics.py | Export omits titles/paths; machine/project labels stay neutral unless opted in. HOME ignores `CLAUDE_CONFIG_DIR`. Imports `cockpit`, so metrics CLI pays cockpit import cost. | inconsistency | Recommend fix: shared HOME default. |
| codegraph.py | `focus` uses `relative_to` and can throw if an absolute path is outside root; caught only if it stays inside. Git `ls-files` fallback walks the tree. No shell. | polish | OK |
| ontology.py | Validates classes/relations; extends the memory graph. No I/O besides reading `dev-v1.json`. | polish | OK |
| evals | Graders: `evals.py gate` without `--batch` passes (all six tasks ok). Default `--suite regression` with `--batch` fails because every `task.json` has `"suite":"capability"`. `test_evals_gate.py` comments contradict themselves (nif-cli called regression, then capability) and tests `--suite capability` explicitly. | bug | Recommend fix: default gate suite to `all` until tasks graduate, or graduate stable tasks; fix the test comments; add a test for the default suite. |
| evals | `prepare` default suite is `all`. A/B copies `factory.js` and `SKILL.md` only. | polish | OK |
| Tests | Present: board, breaker, cockpit e2e/UI, constitution, evals gate, factory-guide drift, lander gates, ontology, ship, signals, Node loop/recurrence. | polish | OK |
| Tests | Gaps: no test that documented `--workdir` order works; no test that `ship.example.yaml` validates; no `git_revert` rollback test; no dry-run card test; no Host check on `GET /` or `/ping`; no production-line column count test; no breaker cockpit surfacing test; no tests for `mutate.py`, `codegraph.py`, `crossreview.py` CLI. Land factory-gate test disables factory gates for the combined-break case and only asserts placeholders otherwise. | inconsistency | Recommend fix: add the missing regression tests listed under safe fixes. |
| Tests | `test_cockpit_e2e.py` asserts Host rejection on `/api/state`, not on `GET /` or `GET /ping`. `test_cockpit_ui_bugs.py` Playwright suite `SkipTest`s if Chromium cannot be installed. CI does not install Playwright, so those browser checks likely skip on GitHub. | inconsistency | Recommend fix: add Host assertions for `/` and `/ping`; install Playwright in CI or fail the job on skip. |
| CI | Workflow runs unittest, Node tests, `evals.py gate --min-pass-rate 1.0`, py_compile, cockpit `--json`. Matches the cheap gate path. | polish | OK |
| CI | CONTRIBUTING and `.github/pull_request_template.md` still say `evals.py check`. CI uses `gate`. | doc drift | Recommend fix: point CONTRIBUTING and the PR template at `evals.py gate --min-pass-rate 1.0`. |
| CI | No markdown link check, no CLI `--help` snapshot, no ship example validate step, Python 3.12 only (docs claim 3.8+). | polish | Recommend fix: add `ship.py validate` against a comment-stripped example; optionally a 3.8 job. |
| CI | `permissions: contents: read` is appropriate. | polish | OK |
| Security overview | Cockpit token not logged. Shared export avoids hostname. Board Anthropic key stays in process env. Ship/lander/signals execute configured shell by design. | polish | OK |
| Security overview | Host-check gap on `/` and `/ping`; ship argv injection; breaker path write; lander lock-path shell quoting. | bug | Recommend fix: see module rows. |

## Safe fixes for 2.3.1

These are small, local, and testable. Apply them without redesigning ship/land/cockpit architecture.

1. **`skills/factory/constitution.py` and `skills/factory/signals.py`:** add `--workdir` to each subparser (keep the top-level flag for compatibility). Update README, both SKILL.md files, helper docstrings, cron example, and the `factory.js` constitution command to a working invocation.
2. **`skills/factory/constitution.py` `parse_simple_yaml`:** strip unquoted inline ` #` comments. Re-validate `.factory/ship.example.yaml` and `ship.py example-config`. Add a unit test.
3. **`.factory/ship.example.yaml` and `ship.py` `EXAMPLE`:** move `# or: custom` onto its own comment line even after the parser fix.
4. **`skills/factory/cockpit.py` `do_GET`:** require `host_allowed()` for `/` and `/ping`. Add e2e assertions with `Host: evil.example`.
5. **`skills/factory/cockpit.py` `--cloud`:** replace title and h1; rebuild `skills/factory/cloud/index.html`; assert `<h1>Factory memory</h1>`.
6. **`skills/factory/cockpit.html` (and cloud rebuild):** production-line grid/`cap` width for 7 nodes; fix hardcoded segment indices; footer with plugin version; retitle “five factory steps”; dedupe model labels.
7. **`skills/factory/cockpit.py` `launch()`:** include `breaker`, `constitutionCheck`, and ship intent fields; render breaker proven/discarded in run detail.
8. **`skills/factory/ship.py`:** argv-based `git`/`gh`; validate branch names; dry-run must not move cards; `git_revert` must operate on `base_branch` after merge.
9. **`skills/factory/lander.py`:** confine lock paths; avoid raw shell interpolation; optionally verify hashes.
10. **`skills/factory/breaker.py`:** confine proof writes to scratch/workdir.
11. **`skills/factory/evals/evals.py`:** default `gate --suite` to `all` while every task is `capability`, or graduate tasks; fix `test_evals_gate.py` comments; add a default-suite batch test.
12. **HOME helper:** `FACTORY_HOME` else `$CLAUDE_CONFIG_DIR/factory` else `~/.claude/factory` in `board.py`, `signals.py`, `ship.py`, `lander.py`, `metrics.py`, `evals.py`. Update SKILL.md / evals README hardcoded `~/.claude/factory/...` paths.
13. **Docs:** CONTRIBUTING + PR template → `evals.py gate`; complete `argument-hint`; factory-guide command order and flag defaults; README endpoint list, layout, eval command, screenshot refresh.
14. **`.factory/constitution.md`:** set frontmatter `version` to match the latest amendment, or document the mismatch.
15. **CI:** fail if Playwright UI tests skip; add example-config validation.

## Risky redesigns to defer

- Rewriting `parse_simple_yaml` into a full YAML implementation.
- Making `factory.js` itself run `ship.py` / `lander.py` (today the main agent does that after acceptance; changing it alters the Workflow contract).
- Automatically appending breaker proofs to `criteria-lock.json` without a recorded `criteriaRevision`.
- Binding the cockpit to LAN interfaces or adding cookie sessions.
- Confining every cockpit `workdir` to a jail (breaks the “point the board at my repo” workflow).
- Replacing shell `deploy_cmd` / signals test commands with a non-shell runner (projects expect shell).
- Changing eval task language or graduating the suite as part of a patch.
- Regenerating the beginners PDF inside a code-only patch (wording mismatches are recorded above).
- Production-line visual redesign beyond fixing the 6-vs-7 column regression.
- Board UI for `--ship` / `--land` on cards.

## Version string locations for 2.3.1

When the parent bumps the patch, update at least:

| Location | Current | Notes |
|---|---|---|
| `.claude-plugin/plugin.json` | `2.3.0` | plugin version |
| `.claude-plugin/marketplace.json` | `2.3.0` | marketplace plugin version |
| `README.md` first paragraph | `Factory 2.3.0` | user-facing headline |
| `CHANGELOG.md` | top section `2.3.0` | add `2.3.1` section |
| `docs/releases/v2.3.1.md` | missing | add release notes |
| `Agent-Factory-for-Beginners.pdf` | `FACTORY 2.3.0` | PDF claim; rebuild separately |
| Cockpit footer / header | **absent** | add visible `2.3.1` |
| `skills/factory/cloud/index.html` | **absent** | same after `--cloud` rebuild |
| `.factory/signals.example.yaml` comment | `Factory 2.2` | stale |
| Cockpit “version 1.4” / “five factory steps” | stale | not the plugin version, but user-facing version copy |

`skills/factory/SKILL.md`, `skills/factory-guide/SKILL.md`, and `AGENTS.md` have no plugin version today; add one only if the project wants skills to display it.

## Method notes

- Read the listed helpers plus `breaker.py`, both skills, README, CHANGELOG, CI, config examples, and cockpit HTML/CSS.
- Extracted PDF text with `pypdf`.
- Exercised: constitution/signals CLI flag order, `ship.py validate` on a copy of `.factory/ship.example.yaml` and on `ship.py example-config`, `signals.py validate-config` on a copy of `.factory/signals.example.yaml`, constitution self-check, `evals.py gate` with and without `--batch`, live cockpit Host headers on `/`, `/ping`, and `/api/state`.
- Screenshots were inspected as images; this pass did not run a live visual QA browser session. `a1a6381` updated the demo generator and the board screenshots only.
