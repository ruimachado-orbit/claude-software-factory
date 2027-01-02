#!/usr/bin/env python3
"""Regression evals for the factory.

  evals.py check                                    prove the graders: solution passes, untouched start fails
  evals.py prepare [--trials 3] [--suite S] [--task ID ...]
                                                    make clean folders, print the Workflow args
  evals.py grade BATCH OUTPUT_FILE                  grade the outcomes, compare with the previous version
  evals.py graduate TASK | demote TASK              move a task between the two suites
  evals.py ab-prepare OLD NEW [--trials 1] [--task ID ...]
                                                    A/B: the old and the new factory on the same tasks, labelled A and B at random
  evals.py ab-grade BATCH OUTPUT_FILE               A/B: blind comparison, then reveal; exit 1 unless the new version wins
  evals.py gate [--min-pass-rate 1.0] [--suite S] [--batch BATCH]
                                                    CI gate: always prove graders; optionally fail on a graded batch below the threshold
"""
import argparse, hashlib, importlib.util, json, os, pathlib, shutil, subprocess, sys, tempfile, time

HERE = pathlib.Path(__file__).resolve().parent
FACTORY = HERE.parent / "factory.js"
CLAUDE = pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude")
HOME = pathlib.Path(os.environ.get("FACTORY_HOME") or CLAUDE / "factory") / "evals"


def tasks():
    return {p.parent.name: json.loads(p.read_text(encoding="utf-8")) for p in sorted(HERE.glob("tasks/*/task.json"))}


def grade_dir(task, folder):
    """Grade the outcome in a copy, so that grading never changes the evidence."""
    spec = importlib.util.spec_from_file_location(f"grade_{task.replace('-', '_')}", HERE / "tasks" / task / "grade.py")
    grader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(grader)
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
    out = []
    with tempfile.TemporaryDirectory(prefix="factory-grade-") as t:
        d = pathlib.Path(t) / "w"
        shutil.copytree(folder, d)

        def run(cmd, input=None):
            try:
                return subprocess.run(cmd, cwd=d, input=input, stdin=subprocess.DEVNULL if input is None else None, capture_output=True, text=True, timeout=20, env=env)
            except subprocess.TimeoutExpired:
                return subprocess.CompletedProcess(cmd, 124, "", "took more than 20 s")
        try:
            for name, ok, detail in grader.checks(d, run):
                if isinstance(detail, subprocess.CompletedProcess):
                    detail = f"exit {detail.returncode}; stdout {detail.stdout[:200]!r}; stderr {detail.stderr[-200:]!r}"
                out.append({"name": name, "ok": bool(ok), "detail": "" if ok else str(detail)[:500]})
        except Exception as e:  # a missing or broken file is a failed outcome, not a crash of the suite
            out.append({"name": "the grader could read the result", "ok": False, "detail": f"{type(e).__name__}: {e}"})
    return out


def check(_):
    bad = 0
    for name in tasks():
        src = HERE / "tasks" / name
        with tempfile.TemporaryDirectory() as t:
            start, done = pathlib.Path(t) / "a", pathlib.Path(t) / "b"
            shutil.copytree(src / "start", start) if (src / "start").exists() else start.mkdir()
            shutil.copytree(start, done)
            shutil.copytree(src / "solution", done, dirs_exist_ok=True)
            fails = [c for c in grade_dir(name, done) if not c["ok"]]
            idle = all(c["ok"] for c in grade_dir(name, start))
        good = not fails and not idle
        bad += not good
        print(f"{'ok ' if good else 'BAD'} {name}" + "".join(f"\n    the solution fails: {c['name']}: {c['detail']}" for c in fails) + ("\n    passes without doing anything" if idle else ""))
    raise SystemExit(bool(bad))


def prepare(a):
    chosen = {k: v for k, v in tasks().items() if (not a.task or k in a.task) and (a.suite in ("all", v["suite"]) or a.task)}
    if not chosen or set(a.task or []) - set(chosen):
        raise SystemExit("no task matches the request")
    batch, root = time.strftime("%Y%m%d-%H%M%S"), pathlib.Path(tempfile.mkdtemp(prefix="factory-eval-"))
    trials = []
    for name, t in chosen.items():
        for i in range(1, a.trials + 1):
            d = root / f"{name}-{i}"
            src = HERE / "tasks" / name / "start"
            shutil.copytree(src, d) if src.exists() else d.mkdir()
            trials.append({"id": f"{name}#{i}", "args": {"goal": t["goal"], "request": t["goal"], "context": t.get("context", ""), "workdir": str(d),
                           "specPath": str(d / "specs" / "spec.md"), "startedAt": int(time.time()), "language": "português europeu", "maxRounds": 3}})
    version = hashlib.sha256(FACTORY.read_bytes()).hexdigest()[:8]
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / f"{batch}.json").write_text(json.dumps({"batch": batch, "version": version, "startedAt": time.time(), "graded": False,
        "trials": [{"id": t["id"], "task": t["id"].split("#")[0], "dir": t["args"]["workdir"]} for t in trials]}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"scriptPath": str(HERE / "evals.js"), "args": {"batch": batch, "version": version, "factory": str(FACTORY), "trials": trials}}, ensure_ascii=False))


def table(b):
    rows = {}
    for t in b["trials"]:
        rows.setdefault(t["task"], []).append(t["pass"])
    return rows


def grade(a):
    path = HOME / f"{a.batch}.json"
    b = json.loads(path.read_text(encoding="utf-8"))
    raw = json.loads(pathlib.Path(a.file).read_text(encoding="utf-8"))
    said = {t["id"]: t for t in (raw.get("result") or {}).get("trials", [])}
    suites = {k: v["suite"] for k, v in tasks().items()}
    for t in b["trials"]:
        r = said.get(t["id"], {})
        t["checks"] = grade_dir(t["task"], t["dir"])
        t.update(status=r.get("status", "error"), rounds=r.get("rounds", 0), suite=suites.get(t["task"]), **{"pass": all(c["ok"] for c in t["checks"])})
    b.update(graded=True, tokens=raw.get("totalTokens", 0), finishedAt=time.time())
    path.write_text(json.dumps(b, ensure_ascii=False, indent=1), encoding="utf-8")
    olds = [o for p in sorted(HOME.glob("*.json")) if (o := json.loads(p.read_text(encoding="utf-8"))).get("graded") and o["version"] != b["version"] and o["batch"] < b["batch"]]
    before = {}
    for o in olds:
        before.update(table(o))
    regress = []
    print(f"Factory {b['version']}, {len(b['trials'])} trial(s), {b['tokens']:,} tokens")
    for task, ps in table(b).items():
        old = before.get(task)
        worse = old and sum(ps) / len(ps) < sum(old) / len(old)
        regress += [task] if worse or (suites[task] == "regression" and not all(ps)) else []
        print(f"  {task} [{suites[task]}]: {sum(ps)}/{len(ps)}" + (f", before {sum(old)}/{len(old)}" if old else "") + ("  REGRESSION" if task in regress else "")
              + ("  ready to graduate to regression" if suites[task] == "capability" and len(ps) >= 3 and all(ps) else ""))
    for t in b["trials"]:
        for c in t["checks"]:
            if not c["ok"]:
                print(f"    {t['id']} failed: {c['name']}. {c['detail']}")
    false = [t["id"] for t in b["trials"] if t["status"] == "passed" and not t["pass"]]
    alarm = [t["id"] for t in b["trials"] if t["status"] != "passed" and t["pass"]]
    print(f"False approvals by the validators: {len(false)} {false or ''}\nFalse alarms: {len(alarm)} {alarm or ''}")
    raise SystemExit(1 if regress else 0)


def move(a):
    if a.task not in tasks():
        raise SystemExit("unknown task")
    p = HERE / "tasks" / a.task / "task.json"
    t = json.loads(p.read_text(encoding="utf-8"))
    t["suite"] = "regression" if a.cmd == "graduate" else "capability"
    p.write_text(json.dumps(t, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{a.task}: {t['suite']}")


# ---------- A/B: does a change to the factory make it better? ----------
AB = HOME / "ab"
PLUGIN_FILES = ("factory.js", "SKILL.md")


def resolve(path):
    """A version is a plugin folder, a skill folder, or a factory.js. Returns (factory.js, label)."""
    p = pathlib.Path(path).expanduser().resolve()
    for cand in (p, p / "factory.js", p / "skills" / "factory" / "factory.js"):
        if cand.is_file() and cand.name == "factory.js":
            return cand
    raise SystemExit(f"could not find factory.js in {path}")


def fingerprint(factory):
    h = hashlib.sha256()
    for name in PLUGIN_FILES:
        f = factory.parent / name
        if f.exists():
            h.update(f.read_bytes())
    return h.hexdigest()[:8]


def ab_prepare(a):
    old, new = resolve(a.old), resolve(a.new)
    chosen = {k: v for k, v in tasks().items() if not a.task or k in a.task}
    if not chosen or set(a.task or []) - set(chosen):
        raise SystemExit("no task matches the request")
    batch = "ab-" + time.strftime("%Y%m%d-%H%M%S")
    root = pathlib.Path(tempfile.mkdtemp(prefix="factory-eval-ab-"))
    # Blind labels: which of A and B is the new version is decided at random and kept out of the workflow args.
    import random
    new_label = random.choice(["A", "B"])
    labels = {new_label: new, "B" if new_label == "A" else "A": old}
    frozen = {}
    for lab, f in labels.items():
        d = AB / batch / lab
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, d / "factory.js")
        if (f.parent / "SKILL.md").exists():
            shutil.copy2(f.parent / "SKILL.md", d / "SKILL.md")
        frozen[lab] = str(d / "factory.js")
    trials = []
    for name, t in chosen.items():
        for i in range(1, a.trials + 1):
            for lab in ("A", "B"):
                d = root / f"{name}-{i}-{lab}"
                src = HERE / "tasks" / name / "start"
                shutil.copytree(src, d) if src.exists() else d.mkdir()
                trials.append({"id": f"{name}#{i}#{lab}", "factory": frozen[lab],
                               "args": {"goal": t["goal"], "request": t["goal"], "context": t.get("context", ""), "workdir": str(d),
                                        "specPath": str(d / "specs" / "spec.md"), "startedAt": int(time.time()), "language": "português europeu", "maxRounds": 3,
                                        "mutate": str(HERE.parent / "mutate.py"), "crossreview": str(HERE.parent / "crossreview.py")}})
    random.shuffle(trials)
    AB.mkdir(parents=True, exist_ok=True)
    (AB / f"{batch}.json").write_text(json.dumps({
        "batch": batch, "kind": "ab", "graded": False, "startedAt": time.time(),
        "versions": {"old": {"path": str(old), "fingerprint": fingerprint(old)}, "new": {"path": str(new), "fingerprint": fingerprint(new)}},
        "labels": {new_label: "new", "B" if new_label == "A" else "A": "old"},
        "trials": [{"id": t["id"], "task": t["id"].split("#")[0], "label": t["id"].split("#")[2], "dir": t["args"]["workdir"]} for t in trials]},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"scriptPath": str(HERE / "evals.js"), "args": {"batch": batch, "version": "A/B", "factory": frozen["A"], "trials": trials}}, ensure_ascii=False))


def side_stats(trials):
    n = len(trials)
    passed = sum(t["pass"] for t in trials)
    rounds = [t["rounds"] for t in trials if t.get("rounds")]
    return {"trials": n, "passed": passed, "passRate": round(passed / n, 3) if n else 0,
            "avgRounds": round(sum(rounds) / len(rounds), 2) if rounds else None,
            "falseApprovals": sum(1 for t in trials if t["status"] == "passed" and not t["pass"])}


def judge(a, b):
    """Blind comparison of two sides. Returns 1 if a is better, -1 if b is better, 0 for a tie, and the reason."""
    if a["passRate"] != b["passRate"]:
        return (1 if a["passRate"] > b["passRate"] else -1), "pass rate"
    if a["falseApprovals"] != b["falseApprovals"]:
        return (1 if a["falseApprovals"] < b["falseApprovals"] else -1), "fewer false approvals"
    if a["avgRounds"] is not None and b["avgRounds"] is not None and a["avgRounds"] != b["avgRounds"]:
        return (1 if a["avgRounds"] < b["avgRounds"] else -1), "fewer rounds"
    return 0, "tie"


def ab_grade(a):
    path = AB / f"{a.batch}.json"
    b = json.loads(path.read_text(encoding="utf-8"))
    raw = json.loads(pathlib.Path(a.file).read_text(encoding="utf-8"))
    said = {t["id"]: t for t in (raw.get("result") or {}).get("trials", [])}
    for t in b["trials"]:
        r = said.get(t["id"], {})
        t["checks"] = grade_dir(t["task"], t["dir"])
        t.update(status=r.get("status", "error"), rounds=r.get("rounds", 0), **{"pass": all(c["ok"] for c in t["checks"])})
    sides = {lab: side_stats([t for t in b["trials"] if t["label"] == lab]) for lab in ("A", "B")}
    verdict, why = judge(sides["A"], sides["B"])
    winner = "A" if verdict > 0 else "B" if verdict < 0 else None
    new_label = next(k for k, v in b["labels"].items() if v == "new")
    old_label = "B" if new_label == "A" else "A"
    keep_new = winner == new_label
    b.update(graded=True, finishedAt=time.time(), tokens=raw.get("totalTokens", 0),
             sides={b["labels"][k]: v for k, v in sides.items()}, blind={"A": sides["A"], "B": sides["B"], "winner": winner, "reason": why},
             winner=b["labels"][winner] if winner else "tie", keepNew=keep_new, reason=why)
    path.write_text(json.dumps(b, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Blind comparison, {len(b['trials'])} trial(s):")
    for lab in ("A", "B"):
        x = sides[lab]
        print(f"  {lab}: {x['passed']}/{x['trials']} correct, average rounds {x['avgRounds'] if x['avgRounds'] is not None else 'n/a'}, false approvals {x['falseApprovals']}")
    print(f"  Blind winner: {winner or 'tie'} ({why})")
    print(f"Reveal: A = {'new' if new_label == 'A' else 'old'} version ({b['versions']['new' if new_label == 'A' else 'old']['fingerprint']}), "
          f"B = {'new' if new_label == 'B' else 'old'} version ({b['versions']['new' if new_label == 'B' else 'old']['fingerprint']})")
    if keep_new:
        print("Decision: the new version won. It may stay.")
    elif winner is None:
        print("Decision: tie. The new version did not prove it is better: the old one stays.")
    else:
        print("Decision: the old version won. The old one stays; the new one should not replace it.")
    for t in b["trials"]:
        for c in t["checks"]:
            if not c["ok"]:
                print(f"    {t['id']} failed: {c['name']}. {c['detail']}")
    raise SystemExit(0 if keep_new else 1)


def default_gate_suite():
    """Prefer regression once any task has graduated; otherwise score every task."""
    if any((v.get("suite") == "regression") for v in tasks().values()):
        return "regression"
    return "all"


def gate(a):
    """Cheap CI gate: grader integrity always; optional pass-rate threshold on a graded batch."""
    # Reuse check(); it SystemExits on failure.
    try:
        check(a)
    except SystemExit as ex:
        if ex.code:
            raise
    rate = float(getattr(a, "min_pass_rate", 1.0) or 1.0)
    suite = getattr(a, "suite", None) or default_gate_suite()
    batch = getattr(a, "batch", None)
    if not batch:
        print(f"gate: graders ok · no batch (min-pass-rate {rate}, suite {suite})")
        raise SystemExit(0)
    path = HOME / f"{batch}.json"
    if not path.exists():
        raise SystemExit(f"gate: batch not found: {path}")
    b = json.loads(path.read_text(encoding="utf-8"))
    if not b.get("graded"):
        raise SystemExit("gate: batch is not graded yet")
    suites = {k: v["suite"] for k, v in tasks().items()}
    # Until tasks graduate, every shipped task is capability. A regression-only
    # filter would then score nothing and make land/CI batch gates useless.
    if suite == "regression" and not any(v == "regression" for v in suites.values()):
        suite = "all"
    trials = [t for t in b["trials"] if suite == "all" or suites.get(t.get("task") or t["id"].split("#")[0]) == suite]
    if not trials:
        raise SystemExit(f"gate: no trials for suite {suite} in batch {batch}")
    for t in trials:
        if "pass" not in t and "checks" in t:
            t["pass"] = all(c.get("ok") for c in t["checks"])
    passed = sum(1 for t in trials if t.get("pass"))
    got = passed / len(trials)
    print(f"gate: batch {batch} suite={suite} pass-rate {passed}/{len(trials)}={got:.3f} (min {rate})")
    bad = []
    if got + 1e-9 < rate:
        bad.append(f"pass-rate {got:.3f} < {rate}")
    if suite in ("regression", "all"):
        for t in trials:
            task = t.get("task") or t["id"].split("#")[0]
            if suites.get(task) == "regression" and not t.get("pass"):
                bad.append(f"regression failure: {t['id']}")
    if bad:
        print("gate FAILED: " + "; ".join(bad))
        raise SystemExit(1)
    print("gate ok")
    raise SystemExit(0)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").set_defaults(f=check)
    p = sub.add_parser("gate"); p.add_argument("--min-pass-rate", type=float, default=1.0); p.add_argument("--suite", choices=["all", "regression", "capability"], default=None); p.add_argument("--batch", default=None); p.set_defaults(f=gate)
    p = sub.add_parser("prepare"); p.add_argument("--trials", type=int, default=3); p.add_argument("--suite", choices=["all", "regression", "capability"], default="all"); p.add_argument("--task", action="append"); p.set_defaults(f=prepare)
    p = sub.add_parser("grade"); p.add_argument("batch"); p.add_argument("file"); p.set_defaults(f=grade)
    p = sub.add_parser("ab-prepare"); p.add_argument("old"); p.add_argument("new"); p.add_argument("--trials", type=int, default=1); p.add_argument("--task", action="append"); p.set_defaults(f=ab_prepare)
    p = sub.add_parser("ab-grade"); p.add_argument("batch"); p.add_argument("file"); p.set_defaults(f=ab_grade)
    for c in ("graduate", "demote"):
        p = sub.add_parser(c); p.add_argument("task"); p.set_defaults(f=move)
    args = ap.parse_args()
    args.f(args)
