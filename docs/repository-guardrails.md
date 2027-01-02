# Repository guardrails

How `main` is protected and how automation should contribute.

## On `main`

- A branch ruleset protects the default branch: no deletions, no force-push, pull requests required, conversation resolution required, and the `test` check from `.github/workflows/ci.yml` must pass.
- The repository admin can bypass the ruleset in an emergency; every other change goes through a pull request.
- Secret scanning with push protection, Dependabot alerts and security updates, and private vulnerability reporting are enabled.
- A tag ruleset protects `v*` tags against deletion and updates.
- `.github/CODEOWNERS` assigns every path to the maintainer, so a review is requested automatically on each pull request.

## Pull requests from agents

Agents must open a branch and a pull request, never push to `main`. The pull request template lists the checks to run locally (tests, eval grader checks, compile, secret scan) and the content that must stay out of the repository.

## Making "only the maintainer approves" enforced

Today agents push with the maintainer's own account, and GitHub does not let an author approve their own pull request. To require an approval from the maintainer without blocking the agents:

1. Create a separate automation identity: a GitHub App or a machine account with write access to this repository.
2. Give that identity a fine-grained token limited to this repository (`contents: write`, `pull_requests: write`) and use it for the agents' branches and pull requests.
3. Update the `protect-main` ruleset:

   ```bash
   gh api --method PUT repos/ruimachado-orbit/claude-software-factory/rulesets/<ruleset-id> \
     --input ruleset.json
   ```

   In `ruleset.json` set on the `pull_request` rule:
   - `required_approving_review_count: 1`
   - `require_code_owner_review: true`
   - `require_last_push_approval: true`
   - `dismiss_stale_reviews_on_push: true`

   and remove the admin bypass actor if the maintainer's own pull requests must also wait for an approval.

Never put tokens, account passwords or artifact identifiers in this repository; store them in the automation identity's secret manager or CI secrets.
