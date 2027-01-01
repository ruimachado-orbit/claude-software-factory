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
"""
import argparse, hashlib, importlib.util, json, os, pathlib, shutil, subprocess, sys, tempfile, time

HERE = pathlib.Path(__file__).resolve().parent
FACTORY = HERE.parent / "factory.js"
HOME = pathlib.Path(os.environ.get("FACTORY_HOME") or pathlib.Path.home() / ".claude" / "factory") / "evals"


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
                return subprocess.CompletedProcess(cmd, 124, "", "demorou mais de 20 s")
        try:
            for name, ok, detail in grader.checks(d, run):
                if isinstance(detail, subprocess.CompletedProcess):
                    detail = f"código {detail.returncode}; stdout {detail.stdout[:200]!r}; stderr {detail.stderr[-200:]!r}"
                out.append({"name": name, "ok": bool(ok), "detail": "" if ok else str(detail)[:500]})
        except Exception as e:  # a missing or broken file is a failed outcome, not a crash of the suite
            out.append({"name": "o corretor conseguiu ler o resultado", "ok": False, "detail": f"{type(e).__name__}: {e}"})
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
        print(f"{'ok ' if good else 'MAU'} {name}" + "".join(f"\n    a solução falha: {c['name']}: {c['detail']}" for c in fails) + ("\n    passa sem se fazer nada" if idle else ""))
    raise SystemExit(bool(bad))


def prepare(a):
    chosen = {k: v for k, v in tasks().items() if (not a.task or k in a.task) and (a.suite in ("all", v["suite"]) or a.task)}
    if not chosen or set(a.task or []) - set(chosen):
        raise SystemExit("nenhuma tarefa corresponde ao pedido")
    batch, root = time.strftime("%Y%m%d-%H%M%S"), pathlib.Path(tempfile.mkdtemp(prefix="trabalho-"))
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
    print(f"Factory {b['version']}, {len(b['trials'])} tentativa(s), {b['tokens']:,} tokens")
    for task, ps in table(b).items():
        old = before.get(task)
        worse = old and sum(ps) / len(ps) < sum(old) / len(old)
        regress += [task] if worse or (suites[task] == "regression" and not all(ps)) else []
        print(f"  {task} [{suites[task]}]: {sum(ps)}/{len(ps)}" + (f", antes {sum(old)}/{len(old)}" if old else "") + ("  REGRESSÃO" if task in regress else "")
              + ("  pronta a passar para regressão" if suites[task] == "capability" and len(ps) >= 3 and all(ps) else ""))
    for t in b["trials"]:
        for c in t["checks"]:
            if not c["ok"]:
                print(f"    {t['id']} falhou: {c['name']}. {c['detail']}")
    false = [t["id"] for t in b["trials"] if t["status"] == "passed" and not t["pass"]]
    alarm = [t["id"] for t in b["trials"] if t["status"] != "passed" and t["pass"]]
    print(f"Falsas aprovações dos validadores: {len(false)} {false or ''}\nFalsos alarmes: {len(alarm)} {alarm or ''}")
    raise SystemExit(1 if regress else 0)


def move(a):
    if a.task not in tasks():
        raise SystemExit("tarefa desconhecida")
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
    raise SystemExit(f"não encontrei factory.js em {path}")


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
        raise SystemExit("nenhuma tarefa corresponde ao pedido")
    batch = "ab-" + time.strftime("%Y%m%d-%H%M%S")
    root = pathlib.Path(tempfile.mkdtemp(prefix="trabalho-ab-"))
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
        return (1 if a["passRate"] > b["passRate"] else -1), "taxa de sucesso"
    if a["falseApprovals"] != b["falseApprovals"]:
        return (1 if a["falseApprovals"] < b["falseApprovals"] else -1), "menos falsas aprovações"
    if a["avgRounds"] is not None and b["avgRounds"] is not None and a["avgRounds"] != b["avgRounds"]:
        return (1 if a["avgRounds"] < b["avgRounds"] else -1), "menos rondas"
    return 0, "empate"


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
    print(f"Comparação às cegas, {len(b['trials'])} tentativa(s):")
    for lab in ("A", "B"):
        x = sides[lab]
        print(f"  {lab}: {x['passed']}/{x['trials']} certas, rondas médias {x['avgRounds'] if x['avgRounds'] is not None else 'n/d'}, falsas aprovações {x['falseApprovals']}")
    print(f"  Vencedor às cegas: {winner or 'empate'} ({why})")
    print(f"Revelação: A = versão {'nova' if new_label == 'A' else 'antiga'} ({b['versions']['new' if new_label == 'A' else 'old']['fingerprint']}), "
          f"B = versão {'nova' if new_label == 'B' else 'antiga'} ({b['versions']['new' if new_label == 'B' else 'old']['fingerprint']})")
    if keep_new:
        print("Decisão: a versão nova ganhou. Pode ficar.")
    elif winner is None:
        print("Decisão: empate. A versão nova não provou que é melhor: fica a antiga.")
    else:
        print("Decisão: a versão antiga ganhou. Fica a antiga; a nova não deve substituí-la.")
    for t in b["trials"]:
        for c in t["checks"]:
            if not c["ok"]:
                print(f"    {t['id']} falhou: {c['name']}. {c['detail']}")
    raise SystemExit(0 if keep_new else 1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").set_defaults(f=check)
    p = sub.add_parser("prepare"); p.add_argument("--trials", type=int, default=3); p.add_argument("--suite", choices=["all", "regression", "capability"], default="all"); p.add_argument("--task", action="append"); p.set_defaults(f=prepare)
    p = sub.add_parser("grade"); p.add_argument("batch"); p.add_argument("file"); p.set_defaults(f=grade)
    p = sub.add_parser("ab-prepare"); p.add_argument("old"); p.add_argument("new"); p.add_argument("--trials", type=int, default=1); p.add_argument("--task", action="append"); p.set_defaults(f=ab_prepare)
    p = sub.add_parser("ab-grade"); p.add_argument("batch"); p.add_argument("file"); p.set_defaults(f=ab_grade)
    for c in ("graduate", "demote"):
        p = sub.add_parser(c); p.add_argument("task"); p.set_defaults(f=move)
    args = ap.parse_args()
    args.f(args)
