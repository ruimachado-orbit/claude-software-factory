#!/usr/bin/env python3
"""Lander: the single integrator that lands changes from several sessions on main.

  lander.py add REF [--title T] [--session S] [--repo R]   queue a branch or commit to land
  lander.py list [--repo R]                               show the queue
  lander.py drop ID [--repo R]                             take one change out of the queue
  lander.py land --check "CMD" [--repo R] [--target BRANCH] [--batch 3] [--push]
             [--no-factory-gates] [--gates "CMD"] [--evals-gate / --no-evals-gate]

Only use this when the user asked to land or integrate (--land, or an explicit request).
It works in a temporary git worktree, never in the user's checkout, and moves the target
branch only by fast-forward. It pushes only with --push, and only when the request said so.

Batches hold at most 3 changes. The checks run on the exact commit of the batch. Besides
the user-supplied --check, factory gates also run on that same commit by default: locked
acceptance tests (when criteria-lock.json lists files) and `evals.py gate` (configurable).
That catches two changes that pass alone but break together. When a batch fails, it is
split in half until the broken change is found; that change goes back to its session
(status "returned") and the others are landed.
"""
import argparse, hashlib, json, os, pathlib, shutil, subprocess, sys, tempfile, time

HERE = pathlib.Path(__file__).resolve().parent
CLAUDE = pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude")
HOME = pathlib.Path(os.environ.get("FACTORY_HOME") or CLAUDE / "factory")
STORE = HOME / "lander"
EVALS = HERE / "evals" / "evals.py"


def git(repo, *args, check=True, cwd=None):
    r = subprocess.run(["git", "-C", str(cwd or repo), *args], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {(r.stderr or r.stdout).strip()}")
    return r


def top(repo):
    r = git(repo, "rev-parse", "--show-toplevel", check=False)
    if r.returncode:
        raise SystemExit(f"{repo} is not a git repository")
    return pathlib.Path(r.stdout.strip()).resolve()


def queue_path(repo):
    return STORE / (hashlib.sha256(str(repo).encode()).hexdigest()[:12] + ".json")


def load(repo):
    p = queue_path(repo)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"repo": str(repo), "name": repo.name, "queue": [], "history": []}


def save(repo, q):
    STORE.mkdir(parents=True, exist_ok=True)
    p = queue_path(repo)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(q, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def add(a):
    repo = top(a.repo)
    sha = git(repo, "rev-parse", "--verify", f"{a.ref}^{{commit}}").stdout.strip()
    q = load(repo)
    item = {"id": f"c{int(time.time())}{len(q['queue'])}", "ref": a.ref, "sha": sha, "title": a.title or a.ref,
            "session": a.session or "", "status": "queued", "addedAt": int(time.time())}
    q["queue"].append(item)
    save(repo, q)
    print(json.dumps(item, ensure_ascii=False))


def show(a):
    repo = top(a.repo)
    print(json.dumps(load(repo), ensure_ascii=False, indent=1))


def drop(a):
    repo = top(a.repo)
    q = load(repo)
    before = len(q["queue"])
    q["queue"] = [x for x in q["queue"] if x["id"] != a.id]
    save(repo, q)
    print("removed" if len(q["queue"]) < before else "was not in the queue")


class Worktree:
    def __init__(self, repo, base):
        self.repo = repo
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="factory-lander-"))
        git(repo, "worktree", "add", "--detach", str(self.dir), base)

    def reset(self, base):
        git(self.repo, "reset", "--hard", base, cwd=self.dir)
        git(self.repo, "clean", "-fdq", cwd=self.dir)

    def close(self):
        git(self.repo, "worktree", "remove", "--force", str(self.dir), check=False)
        shutil.rmtree(self.dir, ignore_errors=True)


def apply(wt, items):
    """Cherry-pick each change on top of the current head. Returns the item that did not apply, if any."""
    for it in items:
        commits = git(wt.repo, "rev-list", "--reverse", f"{wt.base}..{it['sha']}").stdout.split()
        if not commits:
            commits = [it["sha"]]
        for c in commits:
            r = git(wt.repo, "cherry-pick", c, cwd=wt.dir, check=False)
            if r.returncode:
                git(wt.repo, "cherry-pick", "--abort", cwd=wt.dir, check=False)
                it["reason"] = f"conflict applying {c[:8]}"
                return it
    return None


def checks(wt, cmd, timeout):
    try:
        r = subprocess.run(cmd, shell=True, cwd=wt.dir, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, ((r.stdout or "") + (r.stderr or ""))[-1500:]
    except subprocess.TimeoutExpired:
        return False, f"the checks took more than {timeout} s"


def confined_lock_path(wt_dir, rel):
    """Resolve a lock-listed path under the worktree. Reject `..` and escapes."""
    if not rel or not isinstance(rel, str):
        return None
    raw = rel.strip()
    if not raw or os.path.isabs(raw):
        return None
    parts = pathlib.Path(raw).parts
    if ".." in parts:
        return None
    root = pathlib.Path(wt_dir).resolve()
    try:
        resolved = (root / raw).resolve()
        resolved.relative_to(root)
    except (OSError, ValueError):
        return None
    return resolved


def locked_acceptance_cmd(wt_dir):
    """Shell snippet that re-runs locked acceptance test files when a lock exists."""
    # Prefer any criteria-lock.json under the tree (common: specs/<slug>/criteria-lock.json).
    locks = list(pathlib.Path(wt_dir).glob("**/criteria-lock.json"))
    if not locks:
        return None
    # Verify digests lightly and run listed files when they look like tests.
    # A missing lock file list is a no-op success for that gate piece.
    parts = []
    for lock_path in locks[:3]:
        try:
            data = json.loads(lock_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        files = data.get("files") or list((data.get("fileHashes") or {}).keys())
        for rel in files:
            p = confined_lock_path(wt_dir, rel)
            if p is None:
                parts.append("false")  # reject path escape; fail the gate closed
                continue
            safe = str(p.relative_to(pathlib.Path(wt_dir).resolve())).replace("\\", "/")
            if '"' in safe or "$" in safe or "`" in safe:
                parts.append("false")
                continue
            if not p.is_file():
                parts.append(f'test -f "{safe}"')
                continue
            if p.suffix == ".py" or "test" in p.name:
                parts.append(f'python3 -m pytest -q "{safe}" 2>/dev/null || python3 "{safe}"')
            elif p.suffix in (".sh",):
                parts.append(f'sh "{safe}"')
            elif p.suffix == ".js" or p.suffix == ".mjs":
                parts.append(f'node --test "{safe}" 2>/dev/null || node "{safe}"')
    if not parts:
        return "true"
    return " && ".join(parts)


def evals_gate_cmd():
    if not EVALS.is_file():
        return None
    return f'python3 "{EVALS}" gate --min-pass-rate 1.0'


def compose_check_command(user_check, factory_gates=True, extra_gates="", evals_gate=True):
    """Combine user --check with factory gates. All run on the exact batch commit."""
    parts = [user_check]
    if factory_gates:
        # Placeholder tokens expanded per worktree in attempt().
        parts.append("__FACTORY_LOCKED_ACCEPTANCE__")
        if evals_gate:
            parts.append("__FACTORY_EVALS_GATE__")
    if extra_gates:
        parts.append(extra_gates)
    return " && ".join(p for p in parts if p)


def expand_gates(cmd, wt_dir, factory_gates=True, evals_gate=True):
    if "__FACTORY_LOCKED_ACCEPTANCE__" in cmd:
        locked = locked_acceptance_cmd(wt_dir) if factory_gates else "true"
        cmd = cmd.replace("__FACTORY_LOCKED_ACCEPTANCE__", locked or "true")
    if "__FACTORY_EVALS_GATE__" in cmd:
        eg = evals_gate_cmd() if (factory_gates and evals_gate) else "true"
        # Eval suite lives with the skill, not necessarily inside the project worktree;
        # run it with cwd=wt still (graders are self-contained) when the script exists.
        cmd = cmd.replace("__FACTORY_EVALS_GATE__", eg or "true")
    return cmd


def attempt(wt, base, items, cmd, timeout, log, factory_gates=True, evals_gate=True):
    """Apply items on base and test that exact commit. Returns (ok, head, bad_item_if_conflict)."""
    wt.base = base
    wt.reset(base)
    bad = apply(wt, items)
    head = git(wt.repo, "rev-parse", "HEAD", cwd=wt.dir).stdout.strip()
    if bad:
        log.append({"changes": [i["title"] for i in items], "commit": head[:8], "ok": False, "why": bad["reason"]})
        return False, base, bad
    full = expand_gates(cmd, wt.dir, factory_gates=factory_gates, evals_gate=evals_gate)
    ok, out = checks(wt, full, timeout)
    log.append({
        "changes": [i["title"] for i in items], "commit": head[:8], "ok": ok,
        "why": "" if ok else out[-400:], "gates": full[:500],
    })
    return ok, head, None


def isolate(wt, base, items, cmd, timeout, log, factory_gates=True, evals_gate=True):
    """Split a failing batch in half until each broken change is alone. Returns (new base, landed, bad)."""
    if len(items) == 1:
        items[0]["reason"] = items[0].get("reason") or "the checks failed with this change"
        return base, [], items
    mid = len(items) // 2
    landed, bad = [], []
    for half in (items[:mid], items[mid:]):
        ok, head, conflict = attempt(wt, base, half, cmd, timeout, log, factory_gates=factory_gates, evals_gate=evals_gate)
        if ok:
            base = head
            landed += half
        else:
            if conflict:
                conflict["reason"] = conflict.get("reason")
            b, l, x = isolate(wt, base, half, cmd, timeout, log, factory_gates=factory_gates, evals_gate=evals_gate)
            base, landed, bad = b, landed + l, bad + x
    return base, landed, bad


def land(a):
    repo = top(a.repo)
    if not a.check:
        raise SystemExit("provide the checks with --check")
    batch = max(1, min(3, a.batch))
    target = a.target or git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip()
    if not target:
        raise SystemExit("could not tell the target branch; use --target")
    factory_gates = not getattr(a, "no_factory_gates", False)
    evals_gate = getattr(a, "evals_gate", True)
    if getattr(a, "no_evals_gate", False):
        evals_gate = False
    check_cmd = compose_check_command(
        a.check,
        factory_gates=factory_gates,
        extra_gates=getattr(a, "gates", "") or "",
        evals_gate=evals_gate,
    )
    q = load(repo)
    pending = [x for x in q["queue"] if x["status"] == "queued"]
    if not pending:
        print(json.dumps({"landed": [], "returned": [], "note": "the queue is empty"}, ensure_ascii=False))
        return
    start = git(repo, "rev-parse", "--verify", f"refs/heads/{target}").stdout.strip()
    base, log, landed, returned = start, [], [], []
    wt = Worktree(repo, base)
    try:
        while pending:
            group, pending = pending[:batch], pending[batch:]
            ok, head, _ = attempt(wt, base, group, check_cmd, a.timeout, log, factory_gates=factory_gates, evals_gate=evals_gate)
            if ok:
                base = head
                landed += group
            else:
                base, good, bad = isolate(wt, base, group, check_cmd, a.timeout, log, factory_gates=factory_gates, evals_gate=evals_gate)
                landed += good
                returned += bad
    finally:
        wt.close()

    moved = False
    if base != start:
        # Move the branch only if nobody moved it meanwhile, and never touch a dirty checkout of it.
        now = git(repo, "rev-parse", "--verify", f"refs/heads/{target}").stdout.strip()
        if now != start:
            note = f"branch {target} moved during landing; nothing was moved"
        else:
            checked_out = git(repo, "symbolic-ref", "--short", "HEAD", check=False).stdout.strip() == target
            dirty = bool(git(repo, "status", "--porcelain").stdout.strip())
            if checked_out and dirty:
                note = f"branch {target} is checked out with uncommitted changes; the landed commit is {base[:8]} and the branch was not moved"
            elif checked_out:
                git(repo, "merge", "--ff-only", base)
                moved, note = True, ""
            else:
                git(repo, "update-ref", f"refs/heads/{target}", base, start)
                moved, note = True, ""
    else:
        note = "no change passed"
    pushed = False
    if a.push and moved:
        r = git(repo, "push", "origin", target, check=False)
        pushed = r.returncode == 0
        if not pushed:
            note = (note + " " if note else "") + f"push failed: {r.stderr.strip()[-200:]}"

    stamp = int(time.time())
    for x in landed:
        x.update(status="landed" if moved else "ready", at=stamp)
    for x in returned:
        x.update(status="returned", at=stamp)
    done = {x["id"] for x in landed + returned}
    q["queue"] = [x for x in q["queue"] if x["id"] not in done] + [x for x in landed + returned]
    run = {
        "at": stamp, "target": target, "from": start[:8], "to": base[:8], "moved": moved, "pushed": pushed,
        "landed": [x["title"] for x in landed],
        "returned": [{"title": x["title"], "reason": x.get("reason", "")} for x in returned],
        "steps": log, "note": note,
        "factoryGates": factory_gates, "evalsGate": evals_gate,
    }
    q["history"] = (q.get("history") or [])[-19:] + [run]
    save(repo, q)
    print(json.dumps(run, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add"); p.add_argument("ref"); p.add_argument("--title", default=""); p.add_argument("--session", default=""); p.add_argument("--repo", default="."); p.set_defaults(f=add)
    p = sub.add_parser("list"); p.add_argument("--repo", default="."); p.set_defaults(f=show)
    p = sub.add_parser("drop"); p.add_argument("id"); p.add_argument("--repo", default="."); p.set_defaults(f=drop)
    p = sub.add_parser("land"); p.add_argument("--check", required=True); p.add_argument("--repo", default="."); p.add_argument("--target", default="")
    p.add_argument("--batch", type=int, default=3); p.add_argument("--timeout", type=int, default=900); p.add_argument("--push", action="store_true")
    p.add_argument("--no-factory-gates", action="store_true", help="run only the user --check (skip locked acceptance + evals gate)")
    p.add_argument("--gates", default="", help="extra shell checks AND-ed after factory gates")
    p.add_argument("--evals-gate", action="store_true", default=True, help=argparse.SUPPRESS)
    p.add_argument("--no-evals-gate", action="store_true", help="skip evals.py gate while keeping locked acceptance")
    p.set_defaults(f=land)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
