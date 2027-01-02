# Contributing

Thanks for helping improve Factory.

## Before you open a change

- Keep the plugin installable: `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, and `skills/factory/SKILL.md` must stay valid.
- Never push to `main`: open a branch and a pull request; the `test` CI check must pass. See `docs/repository-guardrails.md`.
- Do not commit secrets, tokens, API keys, personal emails, machine hostnames, private IPs, absolute home paths, or customer names.
- Shared-memory identifiers belong in the user's environment (`FACTORY_ARTIFACT_SLUG`, `FACTORY_ARTIFACT_URL`), never in the repository.
- Eval tasks must use invented names and data.

## Local checks

Python 3.8+ is enough; the helpers use only the standard library.

```bash
python3 skills/factory/evals/evals.py gate --min-pass-rate 1.0
# `evals.py check` still proves the graders; CI uses `gate`.
python3 -m unittest discover -s skills/factory/tests
python3 skills/factory/cockpit.py --json >/dev/null
python3 -m py_compile skills/factory/*.py skills/factory/evals/evals.py skills/factory/evals/tasks/*/grade.py docs/demo/generate.py skills/factory/tests/*.py
node --test tests/*.test.mjs
```

The Node tests need Node.js 18 or later and no packages. They run `factory.js` with fake agents, so they use no model budget.

If Claude Code is installed:

```bash
claude plugin validate .
```

A change to `factory.js`, `SKILL.md`, or anything the loop reads should be compared with `/factory evals --ab <old> <new>` before it is kept. The new version stays only if it wins the blind comparison.

## Pull requests

Describe what changed and why. If you changed the loop, include the eval result. Do not include run transcripts, cockpit tokens, or artifact exports.
