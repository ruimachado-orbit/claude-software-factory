#!/usr/bin/env python3
"""Ship accepted work to production (opt-in with --ship only).

  ship.py example-config
  ship.py validate [--workdir DIR]
  ship.py run [--workdir DIR] [--dry-run] [--title T] [--body B] [--card ID]
              [--base BRANCH] [--branch NAME]

Never ships without an explicit --ship / ship.py run. Reads `.factory/ship.yaml`.
Creates a branch + PR via `gh` (or FACTORY_GH / configured remote helper), waits
for CI, merges per config (squash default; leave open if merge: false), runs
deploy_cmd, then smoke checks. Smoke failure triggers automatic rollback and
status shipped_rolled_back. Missing config stops before deploy.

Respects constitution frontmatter `ship: allow|forbid|require`.
"""
from __future__ import annotations

import argparse, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
CLAUDE = pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude")
HOME = pathlib.Path(os.environ.get("FACTORY_HOME") or CLAUDE / "factory")
SHIP_HOME = HOME / "ship"

try:
    from constitution import load_constitution, parse_simple_yaml
except ImportError:
    sys.path.insert(0, str(HERE))
    from constitution import load_constitution, parse_simple_yaml

EXAMPLE = """# Per-project ship config for Factory (--ship). Opt-in only; never deploy without this file + --ship.
#
# deploy_cmd: shell command run from the repo after merge (or after PR open when merge: false
#             and you still want a preview deploy — prefer merge: true for production).
# smoke: HTTP expectations and/or a live command. Any failure triggers rollback.
# rollback: strategy git_revert (revert + redeploy) or custom (rollback_cmd required).
# merge: true (default) squash-merges the PR after CI; false leaves the PR open and stops before deploy
#        unless you set deploy_on_open: true for preview environments.

base_branch: main
branch_prefix: factory/ship-
merge: true
merge_method: squash
ci_timeout: 1800
timeout: 600
deploy_cmd: "echo 'replace with: gh workflow run deploy.yml --ref main'"
# deploy_cmd examples:
#   GitHub Actions:  gh workflow run deploy.yml --ref main && gh run watch --exit-status
#   Vercel:          vercel deploy --prod --yes
#   Netlify:         netlify deploy --prod
#   Docker/ssh:      ./scripts/deploy.sh
smoke:
  urls:
    - url: https://example.com/health
      expect_status: 200
      expect_body_contains: ok
  # command: "curl -fsS https://example.com/health | grep -q ok"
rollback:
  # or: custom
  strategy: git_revert
  # rollback_cmd: "./scripts/rollback.sh"
"""


def now():
    return int(time.time())


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


SAFE_REF = re.compile(r"^[\w./-]+$")


def safe_git_ref(name, kind="branch"):
    """Reject branch/base names that are not a conservative git ref."""
    value = (name or "").strip()
    if not value or not SAFE_REF.fullmatch(value) or ".." in value or value.startswith(("/", ".")) or value.endswith("/"):
        raise ValueError(f"unsafe {kind} name: {name!r}")
    return value


def run_cmd(cmd, cwd=None, timeout=600, env=None, shell=None):
    if shell is None:
        shell = isinstance(cmd, str)
    try:
        r = subprocess.run(
            cmd,
            shell=shell,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env or os.environ.copy(),
        )
        out = ((r.stdout or "") + (r.stderr or ""))[-4000:]
        return r.returncode == 0, out, r.returncode
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s", 124
    except OSError as e:
        return False, str(e), 127


def config_path(workdir):
    return pathlib.Path(workdir).resolve() / ".factory" / "ship.yaml"


def load_ship_config(workdir):
    path = config_path(workdir)
    if not path.is_file():
        return None, path, ["missing .factory/ship.yaml"]
    try:
        data = parse_simple_yaml(path.read_text(encoding="utf-8"))
    except Exception as e:
        return None, path, [f"invalid YAML: {e}"]
    if not isinstance(data, dict):
        return None, path, ["ship.yaml must be a mapping"]
    return data, path, validate_ship_config(data)


def validate_ship_config(data):
    errors = []
    if not isinstance(data, dict):
        return ["ship.yaml must be a mapping"]
    if not (data.get("deploy_cmd") or "").strip():
        errors.append("deploy_cmd is required")
    smoke = data.get("smoke") or {}
    if not isinstance(smoke, dict):
        errors.append("smoke must be a mapping")
        smoke = {}
    urls = smoke.get("urls") or []
    cmd = (smoke.get("command") or "").strip()
    if not urls and not cmd:
        errors.append("smoke needs urls and/or command")
    for i, u in enumerate(urls if isinstance(urls, list) else []):
        if not isinstance(u, dict) or not u.get("url"):
            errors.append(f"smoke.urls[{i}] needs url")
    rb = data.get("rollback") or {}
    if not isinstance(rb, dict):
        errors.append("rollback must be a mapping")
        rb = {}
    strategy = (rb.get("strategy") or "git_revert").strip()
    if strategy not in ("git_revert", "custom"):
        errors.append("rollback.strategy must be git_revert or custom")
    if strategy == "custom" and not (rb.get("rollback_cmd") or "").strip():
        errors.append("rollback.rollback_cmd is required when strategy is custom")
    merge = data.get("merge", True)
    if merge not in (True, False):
        errors.append("merge must be true or false")
    method = (data.get("merge_method") or "squash").strip()
    if method not in ("squash", "merge", "rebase"):
        errors.append("merge_method must be squash, merge or rebase")
    for key in ("ci_timeout", "timeout"):
        if key in data and (not isinstance(data[key], int) or data[key] <= 0):
            errors.append(f"{key} must be a positive integer")
    return errors


def constitution_ship_policy(workdir):
    """Return allow|forbid|require from constitution frontmatter (default allow)."""
    c = load_constitution(workdir, import_specify=True)
    if not c:
        return "allow", None
    fm = c.get("frontmatter") or {}
    raw = fm.get("ship", "allow")
    if isinstance(raw, bool):
        return ("allow" if raw else "forbid"), c
    val = str(raw or "allow").strip().lower()
    if val in ("forbid", "forbidden", "never", "no", "false", "0"):
        return "forbid", c
    if val in ("require", "required", "must", "always"):
        return "require", c
    return "allow", c


def missing_before_deploy(cfg):
    """Fields that must exist before deploy runs. Empty list means ready."""
    return validate_ship_config(cfg or {})


class Runner:
    """Injectable command runner for tests (fake gh / deploy / curl)."""

    def __init__(self, hooks=None):
        self.hooks = hooks or {}
        self.calls = []

    def __call__(self, kind, cmd, cwd=None, timeout=600, env=None):
        self.calls.append({"kind": kind, "cmd": cmd, "cwd": str(cwd or "")})
        if kind in self.hooks:
            return self.hooks[kind](cmd, cwd=cwd, timeout=timeout, env=env)
        return run_cmd(cmd, cwd=cwd, timeout=timeout, env=env)


def git(repo, *args, check=True):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {(r.stderr or r.stdout).strip()}")
    return r


def ensure_repo(workdir):
    r = git(workdir, "rev-parse", "--show-toplevel", check=False)
    if r.returncode:
        raise SystemExit(f"{workdir} is not a git repository")
    return pathlib.Path(r.stdout.strip()).resolve()


def http_check(url, expect_status=200, expect_body_contains=None, timeout=30):
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            status = resp.status
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        status = e.code
    except Exception as e:
        return False, f"{url}: {e}"
    if expect_status and status != int(expect_status):
        return False, f"{url}: status {status}, expected {expect_status}"
    if expect_body_contains and expect_body_contains not in body:
        return False, f"{url}: body missing {expect_body_contains!r}"
    return True, f"{url}: ok ({status})"


def smoke_checks(cfg, runner, cwd, timeout):
    smoke = cfg.get("smoke") or {}
    results = []
    ok_all = True
    for u in smoke.get("urls") or []:
        if not isinstance(u, dict):
            continue
        # Prefer injectable hook for tests.
        if "http" in runner.hooks:
            ok, detail = runner.hooks["http"](u)
        else:
            ok, detail = http_check(
                u["url"],
                expect_status=u.get("expect_status", 200),
                expect_body_contains=u.get("expect_body_contains"),
                timeout=min(timeout, int(u.get("timeout") or 30)),
            )
        results.append({"type": "url", "target": u.get("url"), "ok": ok, "detail": detail})
        ok_all = ok_all and ok
    cmd = (smoke.get("command") or "").strip()
    if cmd:
        ok, out, code = runner("smoke_cmd", cmd, cwd=cwd, timeout=timeout)
        results.append({"type": "command", "target": cmd, "ok": ok, "detail": out[-800:], "exit": code})
        ok_all = ok_all and ok
    return ok_all, results


def gh_bin():
    return os.environ.get("FACTORY_GH") or shutil.which("gh") or "gh"


def create_branch_and_pr(repo, cfg, title, body, branch, base, runner, dry_run):
    steps = []
    prefix = (cfg.get("branch_prefix") or "factory/ship-").strip() or "factory/ship-"
    if not branch:
        branch = f"{prefix}{time.strftime('%Y%m%d-%H%M%S')}"
    base = base or cfg.get("base_branch") or "main"
    try:
        branch = safe_git_ref(branch, "branch")
        base = safe_git_ref(base, "base")
        safe_git_ref(prefix.rstrip("-") or "factory/ship", "branch_prefix")
    except ValueError as e:
        steps.append({"step": "branch", "ok": False, "detail": str(e)})
        return branch, None, steps

    if dry_run:
        steps.append({"step": "branch", "ok": True, "detail": f"dry-run would create {branch} from {base}"})
        steps.append({"step": "pr", "ok": True, "detail": "dry-run would open PR", "url": f"https://example.invalid/pr/{branch}"})
        return branch, f"https://example.invalid/pr/{branch}", steps

    # Create branch from HEAD if it does not exist.
    cur = git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if cur != branch:
        exists = git(repo, "rev-parse", "--verify", f"refs/heads/{branch}", check=False)
        if exists.returncode:
            git(repo, "checkout", "-b", branch)
        else:
            git(repo, "checkout", branch)
    steps.append({"step": "branch", "ok": True, "detail": branch})

    ok, out, _ = runner("push", ["git", "push", "-u", "origin", branch], cwd=repo, timeout=120)
    steps.append({"step": "push", "ok": ok, "detail": out[-500:]})
    if not ok:
        return branch, None, steps

    gh = gh_bin()
    body = body or "Shipped by Factory (--ship)."
    title = title or f"Ship {branch}"
    cmd = [gh, "pr", "create", "--base", base, "--head", branch, "--title", title, "--body", body]
    ok, out, _ = runner("gh_pr", cmd, cwd=repo, timeout=120)
    url = None
    m = re.search(r"https://\S+", out)
    if m:
        url = m.group(0).rstrip(").,")
    if not url and ok:
        # Some fakes return only the URL.
        url = out.strip().splitlines()[-1].strip() if out.strip() else None
    steps.append({"step": "pr", "ok": ok, "detail": out[-500:], "url": url})
    return branch, url if ok else None, steps


def wait_ci(repo, pr_url, cfg, runner, dry_run):
    steps = []
    timeout = int(cfg.get("ci_timeout") or 1800)
    if dry_run:
        steps.append({"step": "ci", "ok": True, "detail": "dry-run assumes CI green"})
        return True, steps
    gh = gh_bin()
    # Prefer pr checks; fall back to watch.
    cmd = [gh, "pr", "checks", "--watch", "--fail-fast", pr_url] if pr_url else [gh, "run", "watch", "--exit-status"]
    # Bound wall clock with our own timeout.
    ok, out, _ = runner("ci", cmd, cwd=repo, timeout=timeout)
    steps.append({"step": "ci", "ok": ok, "detail": out[-800:]})
    return ok, steps


def merge_pr(repo, pr_url, cfg, runner, dry_run):
    steps = []
    if cfg.get("merge", True) is False:
        steps.append({"step": "merge", "ok": True, "detail": "merge: false — leaving PR open", "skipped": True})
        return True, steps, False
    if dry_run:
        steps.append({"step": "merge", "ok": True, "detail": "dry-run would merge"})
        return True, steps, True
    gh = gh_bin()
    method = (cfg.get("merge_method") or "squash").strip()
    flag = {"squash": "--squash", "merge": "--merge", "rebase": "--rebase"}.get(method, "--squash")
    cmd = [gh, "pr", "merge", pr_url, flag, "--delete-branch"]
    ok, out, _ = runner("merge", cmd, cwd=repo, timeout=120)
    steps.append({"step": "merge", "ok": ok, "detail": out[-500:]})
    return ok, steps, ok


def deploy(repo, cfg, runner, dry_run):
    steps = []
    cmd = (cfg.get("deploy_cmd") or "").strip()
    timeout = int(cfg.get("timeout") or 600)
    if dry_run:
        steps.append({"step": "deploy", "ok": True, "detail": f"dry-run would run: {cmd}", "deploy_id": "dry-run"})
        return True, steps, "dry-run"
    ok, out, _ = runner("deploy", cmd, cwd=repo, timeout=timeout)
    deploy_id = None
    m = re.search(r"(?:deploy(?:ment)?[\s#:.-]+|id[=:\s]+)([A-Za-z0-9._/-]+)", out, re.I)
    if m:
        deploy_id = m.group(1)
    steps.append({"step": "deploy", "ok": ok, "detail": out[-1500:], "deploy_id": deploy_id or out[:80]})
    return ok, steps, deploy_id or ("ok" if ok else None)


def rollback(repo, cfg, runner, dry_run, merged, base=None):
    steps = []
    rb = cfg.get("rollback") or {}
    strategy = (rb.get("strategy") or "git_revert").strip()
    timeout = int(cfg.get("timeout") or 600)
    if dry_run:
        steps.append({"step": "rollback", "ok": True, "detail": f"dry-run would rollback via {strategy}"})
        return True, steps
    if strategy == "custom":
        cmd = (rb.get("rollback_cmd") or "").strip()
        ok, out, _ = runner("rollback", cmd, cwd=repo, timeout=timeout)
        steps.append({"step": "rollback", "ok": ok, "detail": out[-800:]})
        return ok, steps
    # git_revert: check out/pull base_branch, revert the merge there, push, redeploy.
    if merged:
        try:
            base = safe_git_ref(base or cfg.get("base_branch") or "main", "base")
        except ValueError as e:
            steps.append({"step": "rollback_revert", "ok": False, "detail": str(e)})
            return False, steps
        for kind_cmd in (
            ["git", "checkout", base],
            ["git", "pull", "--ff-only", "origin", base],
            ["git", "revert", "--no-edit", "HEAD"],
            ["git", "push", "origin", "HEAD"],
        ):
            ok, out, _ = runner("rollback", kind_cmd, cwd=repo, timeout=timeout)
            steps.append({"step": "rollback_revert", "ok": ok, "detail": (out or "")[-500:], "cmd": kind_cmd})
            if not ok:
                return False, steps
    ok, out, _ = runner("rollback_deploy", (cfg.get("deploy_cmd") or "").strip(), cwd=repo, timeout=timeout)
    steps.append({"step": "rollback_redeploy", "ok": ok, "detail": out[-800:]})
    return ok, steps


def reopen_card(card_id, evidence):
    """Move a planning-board card back to Review with ship evidence."""
    if not card_id:
        return None
    try:
        import board
    except ImportError:
        sys.path.insert(0, str(HERE))
        import board
    cards = board.list_cards() if hasattr(board, "list_cards") else []
    card = None
    for c in cards:
        if c.get("id") == card_id:
            card = c
            break
    if not card:
        # Try direct path.
        path = board.CARDS / f"{card_id}.json"
        card = board.read_json(path)
    if not card:
        return {"ok": False, "detail": f"card {card_id} not found"}
    card["column"] = "review"
    card["runState"] = "shipped_rolled_back"
    card["ship"] = evidence
    card["updatedAt"] = now()
    board.save_card(card)
    return {"ok": True, "column": "review", "id": card_id}


def ship_run(workdir=".", dry_run=False, title="", body="", card_id="", base="", branch="", runner=None, cfg=None):
    """Execute the ship pipeline. Returns a result dict recorded under FACTORY_HOME/ship."""
    runner = runner or Runner()
    repo = ensure_repo(workdir)
    stamp = now()
    log = {
        "at": stamp,
        "workdir": str(repo),
        "dry_run": bool(dry_run),
        "status": "shipping",
        "steps": [],
        "pr_url": None,
        "branch": None,
        "ci": None,
        "deploy_id": None,
        "smoke": [],
        "rollback": None,
        "card_id": card_id or None,
    }

    policy, _ = constitution_ship_policy(repo)
    if policy == "forbid":
        log["status"] = "ship_forbidden"
        log["steps"].append({"step": "constitution", "ok": False, "detail": "constitution ship: forbid"})
        _persist(log)
        return log

    loaded, path, errors = (None, config_path(repo), [])
    if cfg is None:
        loaded, path, errors = load_ship_config(repo)
        cfg = loaded
    else:
        errors = validate_ship_config(cfg)
        path = config_path(repo)

    log["config_path"] = str(path)
    if errors:
        # Fail safe: stop before deploy and say what is missing.
        log["status"] = "ship_blocked"
        log["missing"] = errors
        log["steps"].append({
            "step": "config",
            "ok": False,
            "detail": "Ship stopped before deploy. Missing or invalid config: " + "; ".join(errors),
        })
        _persist(log)
        return log

    branch, pr_url, steps = create_branch_and_pr(repo, cfg, title, body, branch, base, runner, dry_run)
    log["branch"] = branch
    log["pr_url"] = pr_url
    log["steps"].extend(steps)
    if not pr_url:
        log["status"] = "ship_failed"
        _persist(log)
        return log

    ci_ok, ci_steps = wait_ci(repo, pr_url, cfg, runner, dry_run)
    log["steps"].extend(ci_steps)
    log["ci"] = {"ok": ci_ok}
    if not ci_ok:
        log["status"] = "ship_failed"
        log["steps"].append({"step": "abort", "ok": False, "detail": "CI failed; not merging or deploying"})
        _persist(log)
        return log

    merge_ok, merge_steps, merged = merge_pr(repo, pr_url, cfg, runner, dry_run)
    log["steps"].extend(merge_steps)
    if not merge_ok:
        log["status"] = "ship_failed"
        _persist(log)
        return log

    if cfg.get("merge", True) is False and not cfg.get("deploy_on_open"):
        log["status"] = "pr_open"
        log["steps"].append({"step": "deploy", "ok": True, "detail": "skipped: merge false and deploy_on_open not set", "skipped": True})
        _persist(log)
        return log

    # Final gate before deploy: re-check required fields (fail-safe).
    missing = missing_before_deploy(cfg)
    if missing:
        log["status"] = "ship_blocked"
        log["missing"] = missing
        log["steps"].append({"step": "pre_deploy", "ok": False, "detail": "stopped before deploy: " + "; ".join(missing)})
        _persist(log)
        return log

    dep_ok, dep_steps, deploy_id = deploy(repo, cfg, runner, dry_run)
    log["steps"].extend(dep_steps)
    log["deploy_id"] = deploy_id
    base_branch = base or cfg.get("base_branch") or "main"
    if not dep_ok:
        log["status"] = "ship_failed"
        rb_ok, rb_steps = rollback(repo, cfg, runner, dry_run, merged, base=base_branch)
        log["steps"].extend(rb_steps)
        log["rollback"] = {"ok": rb_ok, "reason": "deploy_failed"}
        log["status"] = "shipped_rolled_back" if rb_ok else "ship_failed"
        if card_id and not dry_run:
            log["card"] = reopen_card(card_id, {"status": log["status"], "pr_url": pr_url, "smoke": [], "deploy_id": deploy_id})
        _persist(log)
        return log

    if dry_run:
        smoke_ok, smoke_results = True, [{"type": "dry-run", "ok": True, "detail": "smoke skipped in dry-run"}]
    else:
        smoke_ok, smoke_results = smoke_checks(cfg, runner, repo, int(cfg.get("timeout") or 600))
    log["smoke"] = smoke_results
    log["steps"].append({"step": "smoke", "ok": smoke_ok, "detail": json.dumps(smoke_results)[:1500]})
    if not smoke_ok:
        rb_ok, rb_steps = rollback(repo, cfg, runner, dry_run, merged, base=base_branch)
        log["steps"].extend(rb_steps)
        log["rollback"] = {"ok": rb_ok, "reason": "smoke_failed"}
        log["status"] = "shipped_rolled_back"
        if card_id and not dry_run:
            log["card"] = reopen_card(card_id, {
                "status": "shipped_rolled_back",
                "pr_url": pr_url,
                "smoke": smoke_results,
                "deploy_id": deploy_id,
            })
        _persist(log)
        return log

    log["status"] = "shipped"
    if card_id and not dry_run:
        try:
            import board
            path = board.CARDS / f"{card_id}.json"
            card = board.read_json(path)
            if card:
                card["column"] = "done"
                card["runState"] = "shipped"
                card["ship"] = {"status": "shipped", "pr_url": pr_url, "deploy_id": deploy_id, "smoke": smoke_results}
                card["updatedAt"] = now()
                board.save_card(card)
                log["card"] = {"ok": True, "column": "done", "id": card_id}
        except Exception as e:
            log["card"] = {"ok": False, "detail": str(e)}
    _persist(log)
    return log


def _persist(log):
    SHIP_HOME.mkdir(parents=True, exist_ok=True)
    name = time.strftime("%Y%m%d-%H%M%S", time.gmtime(log.get("at") or now()))
    write_json(SHIP_HOME / f"{name}.json", log)
    write_json(SHIP_HOME / "latest.json", log)
    return log


def recent_ships(limit=20):
    if not SHIP_HOME.is_dir():
        return []
    files = sorted(SHIP_HOME.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    out = []
    for f in files:
        if f.name == "latest.json":
            continue
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
        if len(out) >= limit:
            break
    return out


def cmd_example(_a):
    print(EXAMPLE)


def cmd_validate(a):
    cfg, path, errors = load_ship_config(a.workdir)
    policy, _ = constitution_ship_policy(a.workdir)
    result = {
        "path": str(path),
        "exists": path.is_file(),
        "ok": not errors and policy != "forbid",
        "errors": errors,
        "constitution_ship": policy,
    }
    print(json.dumps(result, ensure_ascii=False, indent=1))
    raise SystemExit(0 if result["ok"] else 1)


def cmd_run(a):
    result = ship_run(
        workdir=a.workdir,
        dry_run=a.dry_run,
        title=a.title,
        body=a.body,
        card_id=a.card,
        base=a.base,
        branch=a.branch,
    )
    print(json.dumps(result, ensure_ascii=False, indent=1))
    if result.get("status") in ("shipped", "pr_open") or (result.get("status") == "shipping" and a.dry_run):
        raise SystemExit(0)
    # dry-run with full pipeline ends as shipped
    if a.dry_run and result.get("status") == "shipped":
        raise SystemExit(0)
    raise SystemExit(0 if result.get("status") == "shipped" else 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("example-config").set_defaults(f=cmd_example)
    p = sub.add_parser("validate")
    p.add_argument("--workdir", default=".")
    p.set_defaults(f=cmd_validate)
    p = sub.add_parser("run")
    p.add_argument("--workdir", default=".")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--title", default="")
    p.add_argument("--body", default="")
    p.add_argument("--card", default="")
    p.add_argument("--base", default="")
    p.add_argument("--branch", default="")
    p.set_defaults(f=cmd_run)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
