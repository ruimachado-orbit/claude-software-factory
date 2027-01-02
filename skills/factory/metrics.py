#!/usr/bin/env python3
"""Record factory runs. The cockpit (cockpit.py) shows them.

  metrics.py start --title T --workdir W    register a run and start the clock
  metrics.py result ID OUTPUT_FILE          store the result of one workflow launch
  metrics.py finish ID VERDICT              delivered | partial | blocked | failed | stopped
  metrics.py export ID [--kind K] [--used ..] [--learned ..]   the record for the shared dashboard
  metrics.py sync RUNS_FILE                 what this machine's older runs still have to send there, as db_write ops
  metrics.py snapshot LESSONS [RUNS]        keep a local copy of the memory for the cockpit, from db_list files
  metrics.py pick FILE --tags a,b           choose the lessons that fit, from a db_list file

Data lives in $FACTORY_HOME, else $CLAUDE_CONFIG_DIR/factory, else ~/.claude/factory.
"""
import argparse, hashlib, json, os, pathlib, re, sys, time, unicodedata

import cockpit
import ontology

CLAUDE = pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude")
HOME = pathlib.Path(os.environ.get("FACTORY_HOME") or CLAUDE / "factory")
RUNS, HERE = HOME / "runs", pathlib.Path(__file__).resolve().parent
VERDICTS = HOME / "verdicts.json"
COCKPIT = f'python3 "{HERE / "cockpit.py"}"'


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def load(run_id):
    path = RUNS / f"{run_id}.json"
    if not re.fullmatch(r"[\w-]+", run_id) or not path.exists():
        raise SystemExit(f"unknown run: {run_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def save(run):
    write(RUNS / f"{run['id']}.json", json.dumps(run, ensure_ascii=False, indent=1))


def summary(run):
    launches = run["launches"]
    agents = [a for l in launches for a in l["agents"]]
    judged = [a for a in agents if a["ok"] is not None]
    spec = next((l["specAt"] for l in launches if l.get("specAt")), None)
    end = run.get("deliveredAt")
    first = next((l["history"][0] for l in launches if l["history"]), None)
    return {
        "leadTime": end - spec if end and spec and run["verdict"] in ("delivered", "partial") else None,
        "totalTime": end - run["startedAt"] if end else None,
        "rounds": sum(len(l["history"]) for l in launches),
        "agentsOk": sum(a["ok"] for a in judged),
        "agentsJudged": len(judged),
        "agentsTotal": len(agents),
        "firstPass": [first["passed"], first["total"]] if first else None,
        "tokens": sum(l["tokens"] for l in launches),
    }


def version():
    """Changes whenever the loop or its instructions change, so that runs can be compared."""
    return hashlib.sha256(b"".join((HERE / f).read_bytes() for f in ("factory.js", "SKILL.md"))).hexdigest()[:8]


def duration(s):
    if s is None:
        return "n/a"
    s = round(s)
    return f"{s}s" if s < 60 else f"{s//60}m{s%60:02}s" if s < 3600 else f"{s//3600}h{s%3600//60:02}m"


def start(a):
    now = time.time()
    plain = unicodedata.normalize("NFKD", a.title).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:32].strip("-") or "run"
    base = run_id = time.strftime("%Y%m%d-%H%M%S-", time.localtime(now)) + slug
    n = 2
    while (RUNS / f"{run_id}.json").exists():
        run_id, n = f"{base}-{n}", n + 1
    save({"id": run_id, "title": a.title, "kind": a.kind, "workdir": a.workdir, "startedAt": now,
          "deliveredAt": None, "verdict": "running", "version": version(), "launches": []})
    print(json.dumps({"id": run_id, "startedAt": int(now), "cockpit": COCKPIT}))


def result(a):
    run = load(a.id)
    raw = json.loads(pathlib.Path(a.file).read_text(encoding="utf-8"))
    res = raw.get("result") or {}
    timing = {p["label"]: p for p in raw.get("workflowProgress", []) if p.get("type") == "workflow_agent"}
    agents = []
    for x in res.get("agents", []):
        p = timing.get(x["label"], {})
        begin, ms = p.get("startedAt"), p.get("durationMs")
        agents.append({
            "label": x["label"], "role": x["role"], "model": x["model"], "ok": x["ok"],
            "start": begin / 1000 if begin else None,
            "end": (begin + ms) / 1000 if begin and ms else None,
            "tokens": p.get("tokens", 0),
        })
    launch = {
        "source": str(pathlib.Path(a.file).resolve()),
        "status": res.get("status", "error"),
        "specPath": res.get("specPath"),
        "specAt": next((x["end"] for x in agents if x["role"] == "Spec"), None),
        "requirements": res.get("requirements", []),
        "criteria": res.get("criteria", []),
        "openIssues": res.get("openIssues", []),
        "history": res.get("history", []),
        "agents": agents,
        "tokens": raw.get("totalTokens", 0),
    }
    # Recording the same file twice must not count it twice.
    run["launches"] = [l for l in run["launches"] if l["source"] != launch["source"]] + [launch]
    save(run)
    print(f"{launch['status']}: {len(launch['history'])} round(s), {len(agents)} agents")


def finish(a):
    run = load(a.id)
    run["verdict"] = a.verdict
    run["deliveredAt"] = run["deliveredAt"] or time.time()
    save(run)
    s = summary(run)
    rate = f"{s['agentsOk']}/{s['agentsJudged']}" + (f" ({round(100*s['agentsOk']/s['agentsJudged'])}%)" if s["agentsJudged"] else "")
    print(f"Lead time (spec → delivery): {duration(s['leadTime'])} · total: {duration(s['totalTime'])} · "
          f"rounds: {s['rounds']} · agents succeeded: {rate}")
    print(f"Cockpit: {COCKPIT}")


def verdict(run_id):
    """The user's verdict without their free text, which may quote the work."""
    v = (json.loads(VERDICTS.read_text(encoding="utf-8")) if VERDICTS.exists() else {}).get(run_id)
    return {"human": {k: v[k] for k in ("verdict", "category", "at") if k in v}} if v else {}


def measured():
    """What the cockpit read from the transcripts, by run id. Empty when it cannot be read."""
    try:
        return {r["key"]: r for r in cockpit.state()["runs"]}
    except Exception as e:
        print(f"cost not available: {e}", file=sys.stderr)
        return {}


def record(run, seen, kind=None, used=(), learned=()):
    """Numbers and a generic kind of work. Project and machine labels stay neutral unless the user opts in."""
    live = seen.get(run["id"]) or {}
    roles = {}
    for l in run["launches"]:
        for x in l["agents"]:
            if x["ok"] is not None:
                good, total = roles.get(x["role"], (0, 0))
                roles[x["role"]] = (good + x["ok"], total + 1)
    # The run id holds the title, so only its timestamp leaves the machine.
    return {"path": f"runs/{run['id'][:15]}", "data": {
        "ontology": ontology.version(),
        "kind": kind or run.get("kind") or "", "project": cockpit.project_label(run["workdir"]), "machine": cockpit.machine_label(),
        "cost": round(live["cost"], 2) if live.get("cost") is not None else None, "test": bool(live.get("test")), "startedAt": round(run["startedAt"]),
        "deliveredAt": round(run["deliveredAt"]) if run["deliveredAt"] else None,
        "verdict": run["verdict"], **summary(run),
        "roles": {k: {"ok": g, "total": t} for k, (g, t) in roles.items()},
        "lessonsUsed": list(used), "lessonsLearned": list(learned),
        **(cockpit.shared(live) if live else {}), **verdict(run["id"]),
    }}


def export(a):
    words = lambda t: [w for w in t.split(",") if w]
    print(json.dumps(record(load(a.id), measured(), a.kind, words(a.used), words(a.learned)), ensure_ascii=False))


def sync(a):
    """Runs that ended without being reported, such as interrupted ones. Recent ones are left to their own session."""
    docs, seen, ops = documents(pathlib.Path(a.file).read_text(encoding="utf-8")), measured(), []
    for f in sorted(RUNS.glob("*.json")):
        run = json.loads(f.read_text(encoding="utf-8"))
        live, doc = seen.get(run["id"]) or {}, docs.get(run["id"][:15])
        mine = verdict(run["id"])
        if doc and doc["data"].get("verdict") != "running" and mine and mine["human"]["at"] > (doc["data"].get("human") or {}).get("at", 0):
            ops.append({"op": "merge", "path": f"runs/{run['id'][:15]}", "data": mine, "ifVersion": doc["version"]})
        if run["verdict"] == "running":
            if live.get("state") in (None, "running", "waiting"):
                continue
            run["verdict"], ended = "stopped", live.get("endedAt")
        else:
            ended = run["deliveredAt"]
        if (doc and doc["data"].get("verdict") != "running") or time.time() - (ended or run["startedAt"]) < a.older:
            continue
        old = doc["data"] if doc else {}
        op = {"op": "set", **record(run, seen, old.get("kind"), old.get("lessonsUsed", ()), old.get("lessonsLearned", ()))}
        ops.append({**op, "ifVersion": doc["version"]} if doc else op)
    print(json.dumps(ops[:50], ensure_ascii=False))


def documents(text):
    """Every {id, data} object in a db_list file, whatever surrounds it."""
    decoder, i, seen = json.JSONDecoder(), 0, {}

    def walk(v):
        if isinstance(v, dict):
            if isinstance(v.get("id"), str) and isinstance(v.get("data"), dict):
                seen[v["id"]] = v
            else:
                for x in v.values():
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    while (i := min((k for k in (text.find("{", i), text.find("[", i)) if k >= 0), default=-1)) >= 0:
        try:
            v, i = decoder.raw_decode(text, i)
            walk(v)
        except ValueError:
            i += 1
    return seen


def adopt(docs):
    """Bring in the verdicts the user gave on the shared dashboard; the newest one wins."""
    known = json.loads(VERDICTS.read_text(encoding="utf-8")) if VERDICTS.exists() else {}
    ids, changed = {f.stem[:15]: f.stem for f in RUNS.glob("*.json")}, False
    for k, d in docs.items():
        h, key = d["data"].get("human"), ids.get(k)
        machine = cockpit.machine_label()
        if key and h and d["data"].get("machine") in (None, "local", machine) and h.get("at", 0) > known.get(key, {}).get("at", 0):
            known[key], changed = h, True
    if changed:
        write(VERDICTS, json.dumps(known, ensure_ascii=False, indent=1))


def snapshot(a):
    for name, file in (("lessons", a.lessons), ("runs", a.runs)):
        if file:
            docs = documents(pathlib.Path(file).read_text(encoding="utf-8"))
            write(HOME / "memory" / f"{name}.json", json.dumps({k: d["data"] for k, d in docs.items()}, ensure_ascii=False, indent=1))
            print(f"{name}: {len(docs)}", file=sys.stderr)
            if name == "runs":
                adopt(docs)


def pick(a):
    want = {t.strip().lower() for t in a.tags.split(",") if t.strip()}
    docs = documents(pathlib.Path(a.file).read_text(encoding="utf-8"))
    ranked = []
    for key, doc in docs.items():
        l = doc["data"]
        tags = {str(t).lower() for t in l.get("tags", [])}
        match = len(tags & want) + (0.5 if tags & {"general", "geral"} else 0)
        if l.get("status") in ("retired", "enforced") or not match or not l.get("rule"):  # enforced lessons are checks now, not prompt text
            continue
        wins, losses = l.get("wins", 0), l.get("losses", 0)
        ranked.append((match * (wins + 1) / (wins + losses + 2), key, l))
    ranked.sort(key=lambda x: (-x[0], x[1]))
    print(json.dumps([{"id": k, "when": l.get("when", ""), "rule": l["rule"]} for _, k, l in ranked[:a.limit]], ensure_ascii=False))
    print(f"{len(docs)} lessons stored, {len(ranked)} fit, {min(len(ranked), a.limit)} chosen", file=sys.stderr)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("start"); p.add_argument("--title", required=True); p.add_argument("--workdir", required=True); p.add_argument("--kind", default=""); p.set_defaults(f=start)
    p = sub.add_parser("result"); p.add_argument("id"); p.add_argument("file"); p.set_defaults(f=result)
    p = sub.add_parser("finish"); p.add_argument("id"); p.add_argument("verdict", choices=["delivered", "partial", "blocked", "failed", "stopped"]); p.set_defaults(f=finish)
    p = sub.add_parser("export"); p.add_argument("id"); p.add_argument("--kind", default=""); p.add_argument("--used", default=""); p.add_argument("--learned", default=""); p.set_defaults(f=export)
    p = sub.add_parser("sync"); p.add_argument("file"); p.add_argument("--older", type=float, default=3600); p.set_defaults(f=sync)
    p = sub.add_parser("snapshot"); p.add_argument("lessons"); p.add_argument("runs", nargs="?"); p.set_defaults(f=snapshot)
    p = sub.add_parser("pick"); p.add_argument("file"); p.add_argument("--tags", required=True); p.add_argument("--limit", type=int, default=6); p.set_defaults(f=pick)
    args = ap.parse_args()
    args.f(args)
