## What changed

<!-- One or two sentences. -->

## Checklist

- [ ] Tests run locally: `python3 -m unittest discover -s skills/factory/tests`
- [ ] `python3 skills/factory/evals/evals.py gate --min-pass-rate 1.0` passes (`evals.py check` still exists)
- [ ] No secrets, tokens, API keys, personal emails, hostnames, IPs or absolute home paths
- [ ] No shared-memory identifiers (`FACTORY_ARTIFACT_SLUG`, artifact slugs, tokens)
- [ ] Eval fixtures use invented names and data
- [ ] Loop changes (`factory.js`, `SKILL.md`) include an `/factory evals --ab` result, or say why it was not run
