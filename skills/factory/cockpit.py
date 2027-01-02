#!/usr/bin/env python3
"""Live cockpit for the software factory, read from Claude Code's own transcripts.

  cockpit.py               start it in the background (if needed) and open the browser
  cockpit.py --no-open     start it and only print the address
  cockpit.py --stop        stop it
  cockpit.py --json        print the state once, without a server
  cockpit.py --watch ID    one JSON line for each phase change of a run, for the shared dashboard; ends with the launch
  cockpit.py --cloud       rebuild cloud/index.html, the shared dashboard, from cockpit.html

It binds to 127.0.0.1 only and needs the token in the address. Set FACTORY_TRUSTED_ORIGINS
(comma-separated hosts or origins) when opening it through Tailscale Serve or another
reverse proxy. Besides your delivery verdict, the planning board may write ideas/cards
under FACTORY_HOME/board and can start a local Claude Code `/factory` run when a card
moves to Development. While the cockpit is running it can tick due `/factory signals`
schedules for projects that have `.factory/signals.yaml`.
"""
import glob, hashlib, hmac, http.server, json, os, pathlib, re, secrets, signal, subprocess, sys, threading, time, urllib.parse, urllib.request
from datetime import datetime
import ontology

import board
import constitution as const_mod
import signals as signals_mod

CLAUDE = pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude")
HOME = pathlib.Path(os.environ.get("FACTORY_HOME") or CLAUDE / "factory")
PORT = int(os.environ.get("FACTORY_PORT", "8787"))
PAGE = pathlib.Path(__file__).with_name("cockpit.html")

# USD per million tokens: input, 5 min cache write, 1 h cache write, cache read, output.
# https://platform.claude.com/docs/en/about-claude/pricing, read on 2026-12-30.
PRICES_AS_OF = "2026-12-30"
PRICES = {"opus-5-6": (4, 5, 8, .2, 20), "sonnet-5-6": (2, 2.5, 4, .1, 10),
          "haiku-5-5": (.1, .125, .2, .01, .5), "fable-5-2": (8, 10, 16, .2, 40)}
HAIKU_LONG = (.5, .625, 1, .05, 2.5)  # prompts over 100,000 tokens
ROLES = {"Spec": "Spec", "Plan": "Plan", "Plano": "Plan", "Implement": "Implement", "Implementação": "Implement",
         "Validate": "Validate", "Validação": "Validate", "Fix": "Fix", "Correção": "Fix"}
CACHE, LOCK = {}, threading.Lock()


def machine_label():
    """Label written to the shared dashboard. Never the machine hostname unless the user sets FACTORY_MACHINE_NAME."""
    named = (os.environ.get("FACTORY_MACHINE_NAME") or "").strip()
    if named:
        return named
    path = HOME / "machine.id"
    if not path.exists():
        HOME.mkdir(parents=True, exist_ok=True)
        path.write_text("local-" + secrets.token_hex(4), encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return path.read_text(encoding="utf-8").strip() or "local"


def project_label(workdir):
    """Project folder name only when FACTORY_SEND_PROJECT_NAME is opted in."""
    flag = (os.environ.get("FACTORY_SEND_PROJECT_NAME") or "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        return os.path.basename((workdir or "").rstrip("/")) or "project"
    return "project"


def cached(path, fn):
    """Parse a file again only when it has changed."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key, stamp = (str(path), fn.__name__), (st.st_mtime_ns, st.st_size)
    if CACHE.get(key, (None,))[0] != stamp:
        CACHE[key] = (stamp, fn(path))
    return CACHE[key][1]


def lines(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        for l in f:
            try:
                yield json.loads(l)
            except ValueError:
                pass  # the last line may be half written


def epoch(t):
    return datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp() if t else None


def whole(path):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def parse_launches(path):
    """Every launch of factory.js in one session, by workflow run id."""
    uses, out = {}, {}
    for d in lines(path):
        content = (d.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for x in content:
            if x.get("type") == "tool_use" and x.get("name") == "Workflow":
                i = x.get("input") or {}
                if str(i.get("scriptPath", "")).endswith("factory.js"):
                    a = i.get("args")
                    try:
                        a = json.loads(a) if isinstance(a, str) else a
                    except ValueError:
                        a = None
                    uses[x["id"]] = (a or {}, epoch(d.get("timestamp")))
            elif x.get("type") == "tool_result" and x.get("tool_use_id") in uses:
                r = d.get("toolUseResult")
                if isinstance(r, dict) and r.get("runId"):
                    a, at = uses[x["tool_use_id"]]
                    out[r["runId"]] = {"args": a, "at": at}
    return out


def parse_agent(path):
    seen, tools, action, last, model = {}, 0, "", None, ""
    for d in lines(path):
        last = epoch(d.get("timestamp")) or last
        m = d.get("message") or {}
        if d.get("type") != "assistant":
            continue
        model = m.get("model") or model
        if m.get("usage"):
            seen[m.get("id")] = (m.get("model") or model, m["usage"])  # repeated on every block of a message
        for x in m.get("content") or []:
            if isinstance(x, dict) and x.get("type") == "tool_use":
                tools += 1
                i = x.get("input") or {}
                action = str(i.get("description") or i.get("file_path") or x.get("name"))[:140]
    tokens, cost, unpriced = 0, 0.0, False
    usage = {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0}
    for name, u in seen.values():
        w = u.get("cache_creation") or {}
        w1 = w.get("ephemeral_1h_input_tokens", 0)
        w5 = u.get("cache_creation_input_tokens", 0) - w1
        inp = u.get("input_tokens", 0) or 0
        out = u.get("output_tokens", 0) or 0
        cache_read = u.get("cache_read_input_tokens", 0) or 0
        # Price still uses the full Anthropic vector (incl. cache read).
        n = (inp, w5, w1, cache_read, out)
        price = next((v for k, v in PRICES.items() if k in name), None)
        if price and "haiku-5-5" in name and sum(n[:4]) > 100_000:
            price = HAIKU_LONG
        # Display/budget token total excludes cache reads (cost remains primary).
        tokens += inp + out + max(0, w5) + max(0, w1)
        usage["input"] += inp
        usage["output"] += out
        usage["cache_read"] += cache_read
        usage["cache_creation"] += max(0, w5) + max(0, w1)
        if price:
            cost += sum(a * b for a, b in zip(n, price)) / 1e6
        elif sum(n):
            unpriced = True
    family = next((k for k in ("opus", "sonnet", "haiku", "fable") if k in model), "")
    return {
        "model": family, "tokens": tokens, "cost": cost, "unpriced": unpriced,
        "usage": usage, "tools": tools, "action": action, "last": last,
    }


def parse_journal(path):
    return list(lines(path))


def alive(pid):
    if os.name != "posix":
        return True  # no safe way to ask on Windows
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def live_sessions():
    out = set()
    for f in glob.glob(str(CLAUDE / "sessions" / "*.json")):
        d = whole(f) or {}
        if d.get("pid") and alive(d["pid"]):
            out.add(d.get("sessionId"))
    return out


def launch(session, run_id, info, alive, now):
    base = pathlib.Path(session[:-6])
    folder = base / "subagents" / "workflows" / run_id
    journal = cached(folder / "journal.jsonl", parse_journal) or []
    final = cached(base / "workflows" / f"{run_id}.json", whole)
    result = (final or {}).get("result")
    result = result if isinstance(result, dict) else {}
    results = {d["agentId"]: d.get("result") for d in journal if d.get("type") == "result" and d.get("agentId")}
    timing = {p.get("agentId"): p for p in (final or {}).get("workflowProgress", []) if p.get("type") == "workflow_agent"}
    oks = {a["label"]: a["ok"] for a in result.get("agents", []) if isinstance(a, dict) and "label" in a}

    agents, last = [], info["at"] or 0
    for d in journal:
        if d.get("type") != "started":
            continue
        aid = d["agentId"]
        a = cached(folder / f"agent-{aid}.jsonl", parse_agent) or {"model": "", "tokens": 0, "cost": 0, "unpriced": False, "tools": 0, "action": "", "last": None}
        try:
            start = os.stat(folder / f"agent-{aid}.meta.json").st_mtime
        except OSError:
            start = None
        p = timing.get(aid, {})
        if p.get("startedAt"):
            start = p["startedAt"] / 1000
        end = a["last"]
        if p.get("startedAt") and p.get("durationMs"):
            end = (p["startedAt"] + p["durationMs"]) / 1000
        label = d.get("label") or p.get("label") or "agent"
        role = ROLES.get(d.get("phase") or p.get("phaseTitle"), "Other")
        if start and end and end < start:
            end = start
        last = max(last, end or start or 0)
        agents.append({**a, "id": aid, "label": label, "role": role, "start": start, "end": end,
                       "done": aid in results, "ok": oks.get(label, True if aid in results and role in ("Spec", "Plan", "Validate") else None)})
    if final:
        state = result.get("status") or "stopped"
    elif alive and now - last < 1800:
        state = "running"
    else:
        state = "stopped"

    plan = next((results[a["id"]] for a in agents if a["role"] == "Plan" and isinstance(results.get(a["id"]), dict) and "criteria" in results[a["id"]]), None)
    checked = next((results[a["id"]] for a in agents if a["label"] == "check assumptions" and isinstance(results.get(a["id"]), dict)), None)
    spec = next((results[a["id"]] for a in agents if a["role"] == "Spec" and isinstance(results.get(a["id"]), dict)), None)
    source = plan or spec or {}
    verdicts, defects = {}, []
    for a in agents:
        r = results.get(a["id"])
        if a["role"] != "Validate" or not isinstance(r, dict):
            continue
        m = re.search(r"(?:ronda|round) (\d+)", a["label"])
        rnd = int(m.group(1)) if m else 1
        for x in r.get("results", []):
            verdicts.setdefault(rnd, {})[x["id"]] = {"v": x["verdict"], "e": x["evidence"]}
            if x["verdict"] == "fail":
                defects.append({"round": rnd, "severity": "criterion", "category": x.get("category"), "where": x["id"], "problem": x["evidence"]})
        for x in r.get("issues", []):
            defects.append({"round": rnd, "severity": x["severity"], "category": x.get("category"), "where": x["where"], "problem": x["problem"]})
    criteria = [{"id": c["id"], "requirement": c.get("requirement", ""), "text": c["text"], "kind": c["kind"],
                 "rounds": {str(r): v[c["id"]] for r, v in verdicts.items() if c["id"] in v}} for c in source.get("criteria", [])]
    return {"id": run_id, "state": state, "at": info["at"], "last": last, "agents": agents, "criteria": criteria,
            "requirements": source.get("requirements", []), "rounds": max(verdicts, default=0), "maxRounds": info["args"].get("maxRounds") or 4,
            "defects": defects, "specChanges": (plan or {}).get("specChanges", []), "open": result.get("openIssues", []),
            "blocked": result.get("blockedOnUser", []) + result.get("specProblems", []),
            "assumptionCheck": result.get("assumptionCheck") or (checked or {}).get("checks", []),
            "recurrences": result.get("recurrences", []), "escalation": result.get("escalation"),
            "specDiagnosis": result.get("specDiagnosis"), "criterionFlags": result.get("criterionFlags") or [],
            "criteriaLock": result.get("criteriaLock"), "lockViolation": result.get("lockViolation"),
            "criterionCosts": result.get("criterionCosts") or [], "budget": result.get("budget") or info["args"].get("budget"),
            "cleanCheckout": result.get("cleanCheckout"),
            "breaker": result.get("breaker"), "constitutionCheck": result.get("constitutionCheck"),
            "shipRequested": result.get("shipRequested") if "shipRequested" in result else bool(info["args"].get("ship")),
            "shipDryRun": result.get("shipDryRun") if "shipDryRun" in result else bool(info["args"].get("shipDryRun") or info["args"].get("dryRun")),
            "specPath": result.get("specPath") or info["args"].get("specPath"), "lessons": len(info["args"].get("lessons") or [])}


def state():
    with LOCK:
        now, alive = time.time(), live_sessions()
        verdicts = whole(HOME / "verdicts.json") or {}
        records = [r for f in glob.glob(str(HOME / "runs" / "*.json")) if (r := whole(f))]
        runs = {}
        for f in glob.glob(str(CLAUDE / "projects" / "*" / "*.jsonl")):
            sid = pathlib.Path(f).stem
            for run_id, info in (cached(f, parse_launches) or {}).items():
                l = launch(f, run_id, info, sid in alive, now)
                a = info["args"]
                rec = next((r for r in records if r["workdir"] == a.get("workdir") and a.get("startedAt") and abs(r["startedAt"] - a["startedAt"]) < 2), None)
                key = rec["id"] if rec else f"{sid[:8]}-{a.get('startedAt') or run_id}"
                run = runs.setdefault(key, {"key": key, "session": sid, "workdir": a.get("workdir", ""), "record": rec, "launches": [],
                                            "title": rec["title"] if rec else str(a.get("goal") or "Run")[:90],
                                            "startedAt": a.get("startedAt") or info["at"]})
                run["launches"].append(l)
        for r in records:
            if r["id"] not in runs:  # registered, not launched yet
                runs[r["id"]] = {"key": r["id"], "session": "", "workdir": r["workdir"], "record": r, "launches": [], "title": r["title"], "startedAt": r["startedAt"]}
        out = []
        for run in runs.values():
            ls = sorted(run["launches"], key=lambda l: l["at"] or 0)
            rec = run.pop("record") or {}
            tail = ls[-1] if ls else None
            st = tail["state"] if tail else ("running" if rec.get("verdict") == "running" and now - run["startedAt"] < 1800 else "stopped")
            if st != "running" and rec.get("verdict") in ("stopped", "failed", "blocked", "partial"):
                st = rec["verdict"]
            agents = [a for l in ls for a in l["agents"]]
            spec = next((a["end"] for a in agents if a["role"] == "Spec" and a["done"]), None)
            ended = None if st == "running" else rec.get("deliveredAt") or (tail["last"] if tail else None)
            usage = {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0}
            for a in agents:
                u = a.get("usage") or {}
                for k in usage:
                    try:
                        usage[k] += int(u.get(k) or 0)
                    except (TypeError, ValueError):
                        pass
            run.update(launches=ls, state=st, endedAt=ended, human=h if (h := verdicts.get(run["key"]) or {}).get("verdict") else None, version=rec.get("version"),
                       test=run["workdir"].startswith(("/tmp/", "/var/tmp/")), rounds=sum(l["rounds"] for l in ls),
                       tokens=sum(a["tokens"] for a in agents), cost=sum(a["cost"] for a in agents), unpriced=any(a["unpriced"] for a in agents),
                       usage=usage,
                       leadTime=ended - spec if ended and spec and st == "passed" else None)
            out.append(run)
        out.sort(key=lambda r: -(r["startedAt"] or 0))
        evals = [e for f in sorted(glob.glob(str(HOME / "evals" / "*.json"))) if (e := cached(f, whole)) and e.get("graded")]
        loop = hashlib.sha256(PAGE.with_name("factory.js").read_bytes()).hexdigest()[:8]
        planning = board.board_state(out)
        planning["signalRuns"] = signals_mod.list_signal_runs(15)
        # Prefer a card workdir that already has signals config; else any card; else cwd.
        try:
            cards = planning.get("cards") or []
            candidates = []
            for c in cards:
                w = c.get("workdir")
                if not w:
                    continue
                # Prefer signal-originated cards, then those with a config file.
                score = 0
                if c.get("fromSignal") or c.get("column") == "signals":
                    score += 2
                if signals_mod.config_path(w).is_file():
                    score += 3
                candidates.append((score, w))
            candidates.sort(key=lambda x: -x[0])
            wd = candidates[0][1] if candidates else os.getcwd()
            planning["signalRoutines"] = signals_mod.list_routines(wd)
            planning["signalsWorkdir"] = wd
        except Exception:  # noqa: BLE001
            planning["signalRoutines"] = {"routines": [], "errors": []}
            planning["signalsWorkdir"] = os.getcwd()
        return {"now": now, "pricesAsOf": PRICES_AS_OF, "runs": out, "evals": evals, "loopVersion": loop,
                "memory": memory(out), "build": build(), "plus": extras(out), "board": planning}


def shared(run):
    """The part of a run that the shared dashboard shows: who worked when, never what they wrote or read."""
    agents = {}
    for i, a in enumerate(a for l in run["launches"] for a in l["agents"]):
        name = a["label"].split(":")[0].replace("|", " ")[:40]  # what follows the colon is a task title
        flag = lambda v: "" if v is None else int(v)
        agents[f"{i:02}"] = "|".join(str(x) for x in (name, a["role"], a["model"], round(a["start"] or 0), round(a["end"] or a["start"] or 0),
                                                      flag(a["done"]), flag(a["ok"]), a["tools"], a["tokens"], round(a["cost"], 3)))
    defects = {}
    for d in (d for l in run["launches"] for d in l["defects"]):
        n = defects.setdefault(d["category"] or "unclassified", [0, 0])
        n[0] += 1
        n[1] += d["severity"] != "minor"
    return {"agents": agents, "defects": defects, "maxRounds": run["launches"][-1]["maxRounds"] if run["launches"] else 4}


def watch(key, beat=300, wait=600):
    """Follow the launch that is running now, or the next one, and print what changed as fields to merge."""
    sent, since, began, first = {}, time.time(), time.time(), True
    while True:
        run = next((r for r in state()["runs"] if r["key"] == key), None)
        launches = run["launches"] if run else []
        live = bool(launches) and launches[-1]["state"] == "running"
        if first and not live:
            if time.time() - began > wait:
                return print(json.dumps({"stopped": "no launch found"}))
            time.sleep(3)
            continue
        agents = [a for l in launches for a in l["agents"]]
        now = shared(run)["agents"]
        if first:  # agents of earlier launches were reported then
            sent = {f"{i:02}": True for i in range(len(agents) - len(launches[-1]["agents"]))}
            first = False
        # A new agent is worth a message once its model is known.
        ready = {k: a["done"] for (k, a) in zip(now, agents) if a["done"] or a["model"] or time.time() - (a["start"] or 0) > 20}
        new = [k for k, done in ready.items() if sent.get(k) != done]
        if live and not new and time.time() - since > beat:
            new = [k for k, a in zip(now, agents) if not a["done"]]
        if new:
            print(json.dumps({"agents": {k: now[k] for k in new}}, ensure_ascii=False, separators=(",", ":")), flush=True)
            sent.update({k: ready.get(k, False) for k in new})
            since = time.time()
        if not live:
            return
        time.sleep(4)


def parse_log(path):
    """What an agent did, in order: its own words, its actions and how each one ended."""
    out, by = [], {}
    for d in lines(path):
        content = (d.get("message") or {}).get("content")
        if d.get("type") not in ("assistant", "user") or not isinstance(content, list):
            continue
        at = epoch(d.get("timestamp"))
        for x in content:
            if not isinstance(x, dict):
                continue
            if x.get("type") == "text" and d["type"] == "assistant" and x["text"].strip():
                out.append({"at": at, "tool": "", "title": x["text"].strip()[:1200]})
            elif x.get("type") == "tool_use" and x.get("name") != "StructuredOutput":
                i = x.get("input") or {}
                what = i.get("command") or i.get("file_path") or i.get("pattern") or i.get("url") or i.get("query") or ""
                e = {"at": at, "tool": x["name"], "title": str(i.get("description") or what or x["name"])[:200], "what": str(what)[:2000], "end": None, "error": False, "output": ""}
                by[x.get("id")] = e
                out.append(e)
            elif x.get("type") == "tool_result" and x.get("tool_use_id") in by:
                c = x.get("content")
                text = c if isinstance(c, str) else "\n".join(y.get("text", "") for y in c or [] if isinstance(y, dict))
                by[x["tool_use_id"]].update(end=at, error=bool(x.get("is_error")), output=text[:1500])
    return out


def step(run_id, agent_id):
    if not re.fullmatch(r"wf_[\w-]{1,60}", run_id) or not re.fullmatch(r"\w{1,60}", agent_id):
        return None
    found = glob.glob(str(CLAUDE / "projects" / "*" / "*" / "subagents" / "workflows" / run_id / f"agent-{agent_id}.jsonl"))
    if not found:
        return None
    with LOCK:
        journal = cached(pathlib.Path(found[0]).with_name("journal.jsonl"), parse_journal) or []
        result = next((d.get("result") for d in journal if d.get("type") == "result" and d.get("agentId") == agent_id), None)
        log = cached(found[0], parse_log) or []
    return {"log": log[-300:], "earlier": max(0, len(log) - 300), "result": result}


def parse_note(path):
    text = pathlib.Path(path).read_text(encoding="utf-8", errors="replace")
    head = re.match(r"---\n(.*?)\n---\n?", text, re.S)
    meta = dict(re.findall(r"^\s*(name|description|type):\s*(.+)$", head.group(1), re.M)) if head else {}
    body = text[head.end():] if head else text
    return {"name": meta.get("name") or pathlib.Path(path).stem, "description": meta.get("description", ""), "kind": meta.get("type", ""),
            "text": body.strip()[:3000], "links": re.findall(r"\[\[([^\]]+)\]\]", body)}


def memory(runs):
    """The memory as nodes and links: lessons, their topics, the projects they came from, and Claude's own notes."""
    nodes, links = {}, []

    def node(id, type, label, **more):
        nodes.setdefault(id, {"id": id, "type": type, "label": label, **more})
        return id

    def project(path):
        return node(f"p:{path}", "project", os.path.basename(path.rstrip("/")) or path, text=path)

    lessons = whole(HOME / "memory" / "lessons.json") or {}
    for k, l in lessons.items():
        node(f"l:{k}", "lesson", k.replace("-", " "), text=l.get("rule", ""), when=l.get("when", ""), evidence=l.get("evidence", ""),
             wins=l.get("wins", 0), losses=l.get("losses", 0), retired=l.get("status") == "retired", enforced=l.get("status") == "enforced")
        for t in l.get("tags", []):
            links.append([f"l:{k}", node(f"t:{t}", "topic", t), "topic"])
    for r in (whole(HOME / "memory" / "runs.json") or {}).values():
        gap = lambda x: abs((x["startedAt"] or 0) - r.get("startedAt", 0))
        here = r.get("machine") in (None, "local", machine_label())
        local = min((x for x in runs if here and x["workdir"] and gap(x) < 180), key=gap, default=None)
        away = r.get("project") or "another machine"
        same = next((x["workdir"] for x in runs if x["workdir"] and not x["test"] and os.path.basename(x["workdir"].rstrip("/")) == away), None)
        for key, name in (("lessonsLearned", "learned in"), ("lessonsUsed", "used in")):
            for k in r.get(key) or []:
                if k in lessons:
                    where = project(local["workdir"] if local else same) if local or same else node(f"p:?{away}", "project", away, text=f"On machine {r.get('machine') or 'unknown'}")
                    links.append([f"l:{k}", where, name])
    for r in runs:
        if r["workdir"] and not r["test"]:
            project(r["workdir"])
    notes = {}
    for f in glob.glob(str(CLAUDE / "projects" / "*" / "memory" / "*.md")):
        if os.path.basename(f) != "MEMORY.md" and (n := cached(f, parse_note)):
            notes[n["name"]] = n
            node(f"n:{n['name']}", "note", n["name"].replace("-", " "), text=n["description"], evidence=n["text"])
    for p in [n for n in nodes.values() if n["type"] == "project" and not n["id"].startswith("p:?")]:
        f = os.path.join(p["text"], "specs", "memory.md")
        if n := cached(f, parse_note):
            links.append([node(f"m:{p['id']}", "note", f"decisions for {p['label']}", text=f, evidence=n["text"]), p["id"], "note of"])
    for name, n in notes.items():
        for target in n["links"]:
            if target in notes and target != name:
                links.append([f"n:{name}", f"n:{target}", "linked to"])
    ontology.extend(nodes, links, runs, lessons, whole(HOME / "memory" / "runs.json") or {})
    seen = {}
    for a, b, name in links:
        seen.setdefault((a, b, name), 0)
        seen[(a, b, name)] += 1
    return {"nodes": list(nodes.values()), "links": [{"a": a, "b": b, "name": n, "count": c} for (a, b, n), c in seen.items()],
            "ontology": ontology.memory_info(),
            "updated": os.stat(HOME / "memory" / "lessons.json").st_mtime if lessons else None}


DECISION_FILES = ("design-principles.md", "project-goals.md", "empirical-research.md")


def extras(runs):
    """What version 1.4 added: decision files, blind builds, cross-model review, mutation score, A/B evals, enforced lessons, lander queue."""
    projects = {}
    for r in runs:
        w = r.get("workdir")
        if not w or r.get("test") or not os.path.isdir(w):
            continue
        projects.setdefault(w, r)
    decisions, quality = [], []
    for w in projects:
        specs = pathlib.Path(w) / "specs"
        found = {f: (specs / f).exists() for f in DECISION_FILES}
        decisions.append({"project": os.path.basename(w.rstrip("/")), **{f[:-3]: v for f, v in found.items()}})
        for q in sorted(glob.glob(str(specs / "*" / "quality.json"))) + sorted(glob.glob(str(specs / "quality.json"))):
            d = cached(q, whole)
            if isinstance(d, dict):
                quality.append({"project": os.path.basename(w.rstrip("/")), "mutation": d.get("mutation"), "crossModel": d.get("crossModel"),
                                 "breaker": d.get("breaker"), "at": os.stat(q).st_mtime})
    blind, cross = [], []
    for r in runs:
        for l in r.get("launches", []):
            for a in l.get("agents", []):
                label = a.get("label", "")
                if "(blind)" in label or "(às cegas)" in label or label.startswith("pick T") or label.startswith("escolher T"):
                    blind.append({"run": r["key"], "title": r["title"], "label": a["label"], "done": a.get("done"), "test": r.get("test")})
            res = l.get("result") or {}
    ab = [e for f in sorted(glob.glob(str(HOME / "evals" / "ab" / "ab-*.json"))) if (e := cached(f, whole)) and e.get("graded")]
    lessons = whole(HOME / "memory" / "lessons.json") or {}
    enforced = [{"id": k, "rule": v.get("rule", ""), "wins": v.get("wins", 0), "check": v.get("enforcedAs", "")} for k, v in lessons.items() if v.get("status") == "enforced"]
    candidates = [{"id": k, "rule": v.get("rule", ""), "wins": v.get("wins", 0)} for k, v in lessons.items()
                  if v.get("status", "active") == "active" and v.get("wins", 0) >= 3 and v.get("wins", 0) > v.get("losses", 0)]
    lander = []
    for f in sorted(glob.glob(str(HOME / "lander" / "*.json"))):
        q = cached(f, whole)
        if isinstance(q, dict):
            items = q.get("queue", [])
            lander.append({"repo": q.get("name", ""), "queued": [x for x in items if x.get("status") == "queued"],
                           "landed": sum(x.get("status") == "landed" for x in items), "returned": [x for x in items if x.get("status") == "returned"],
                           "last": (q.get("history") or [None])[-1]})
    ships = []
    for f in sorted(glob.glob(str(HOME / "ship" / "*.json")), key=os.path.getmtime, reverse=True):
        if os.path.basename(f) == "latest.json":
            continue
        s = cached(f, whole)
        if isinstance(s, dict):
            smoke = s.get("smoke") or []
            ships.append({
                "status": s.get("status"), "pr_url": s.get("pr_url"), "deploy_id": s.get("deploy_id"),
                "branch": s.get("branch"), "at": s.get("at"), "dry_run": s.get("dry_run"),
                "smoke_ok": (not smoke) or all(x.get("ok") for x in smoke if isinstance(x, dict)),
                "smoke_ran": bool(smoke),
                "rollback": s.get("rollback"),
            })
        if len(ships) >= 12:
            break
    return {"decisions": decisions, "quality": sorted(quality, key=lambda x: -x["at"]), "blind": blind, "ab": ab,
            "enforced": enforced, "candidates": candidates, "lander": lander, "ships": ships}


def build():
    return hashlib.sha256(PAGE.read_bytes()).hexdigest()[:8]


def plugin_version():
    """Plugin version from .claude-plugin/plugin.json, or a local fallback."""
    here = pathlib.Path(__file__).resolve()
    for cand in (
        here.parents[2] / ".claude-plugin" / "plugin.json",
        here.parent / "plugin.json",
        here.parents[1] / "plugin.json",
    ):
        try:
            data = json.loads(cand.read_text(encoding="utf-8"))
            ver = str((data or {}).get("version") or "").strip()
            if ver:
                return ver
        except (OSError, ValueError, TypeError):
            continue
    return "dev"


def render_page(cloud=False):
    page = PAGE.read_text(encoding="utf-8")
    if cloud:
        page = page.replace("const CLOUD=false", "const CLOUD=true")
        page = page.replace("Factory cockpit", "Factory memory")
        page = page.replace(
            "<style>",
            '<meta name="claude:search" content="Live factory dashboard shared across machines: production line by project, agents by phase, cost, lead time, memory graph, lessons and runs.">\n<style>',
            1,
        )
    return page.replace("__BUILD__", build()).replace("__VERSION__", plugin_version())


def judge(body):
    d = json.loads(body)
    if d.get("verdict") not in ("accepted", "rejected", None) or not re.fullmatch(r"[\w-]{1,120}", str(d.get("key"))):
        raise ValueError("invalid verdict")
    with LOCK:
        path = HOME / "verdicts.json"
        all_ = whole(path) or {}
        if d["verdict"]:
            all_[d["key"]] = {"verdict": d["verdict"], "category": str(d.get("category") or "")[:60], "reason": str(d.get("reason") or "")[:2000], "at": round(time.time())}
        else:
            all_[d["key"]] = {"verdict": None, "at": round(time.time())}  # kept, so that an older copy does not bring it back
        HOME.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(all_, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)


def token():
    path = HOME / "cockpit.token"
    if not path.exists():
        HOME.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(secrets.token_urlsafe(24))
    return path.read_text().strip()


def _parse_host_port(value):
    """Return (host, port_or_None) from a Host header, netloc, or origin URL. Lower-cased host."""
    value = (value or "").strip()
    if not value:
        return "", None
    if "://" in value:
        from urllib.parse import urlparse
        u = urlparse(value)
        value = u.netloc or ""
    value = value.strip().lower()
    if value.startswith("[") and "]" in value:
        host, _, rest = value[1:].partition("]")
        port = rest[1:] if rest.startswith(":") and rest[1:].isdigit() else None
        return host, int(port) if port else None
    if value.count(":") == 1:
        host, _, port = value.partition(":")
        if port.isdigit():
            return host, int(port)
    return value, None


def _host_key(host, port=None):
    if not host:
        return ""
    if ":" in host and not host.startswith("["):
        # Raw IPv6 without brackets.
        return f"[{host}]:{port}" if port is not None else f"[{host}]"
    return f"{host}:{port}" if port is not None else host


def trusted_hosts():
    """Hosts allowed in the Host header. Local loopback plus FACTORY_TRUSTED_ORIGINS."""
    allowed = {
        _host_key("127.0.0.1", PORT), "127.0.0.1",
        _host_key("localhost", PORT), "localhost",
        _host_key("::1", PORT), "[::1]", "::1",
    }
    raw = (os.environ.get("FACTORY_TRUSTED_ORIGINS") or "").strip()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        host, port = _parse_host_port(part)
        if not host:
            continue
        allowed.add(_host_key(host))
        if port is not None:
            allowed.add(_host_key(host, port))
    return allowed


def host_allowed(host_header):
    """True if Host is loopback or listed in FACTORY_TRUSTED_ORIGINS (DNS-rebinding guard)."""
    host, port = _parse_host_port(host_header)
    if not host:
        return False
    trusted = trusted_hosts()
    if _host_key(host, port) in trusted or _host_key(host) in trusted:
        return True
    # Accept host:443 / host:80 when only the bare host was configured (Tailscale Serve).
    if port in (80, 443) and _host_key(host) in trusted:
        return True
    if port is None and (
        _host_key(host, PORT) in trusted
        or _host_key(host, 443) in trusted
        or _host_key(host, 80) in trusted
    ):
        return True
    return False


def origin_allowed(origin_header, host_header):
    """For mutating requests: if Origin is sent, it must match a trusted host/origin."""
    origin = (origin_header or "").strip()
    if not origin:
        return True  # same-origin tools sometimes omit Origin; Host+token still required
    o_host, o_port = _parse_host_port(origin)
    if not o_host:
        return False
    if host_allowed(_host_key(o_host, o_port) if o_port is not None else o_host):
        return True
    h_host, _ = _parse_host_port(host_header)
    return bool(h_host) and o_host == h_host and host_allowed(host_header)


class Handler(http.server.BaseHTTPRequestHandler):
    def reply(self, code, body=b"", kind="application/json"):
        self.send_response(code)
        for k, v in (("Content-Type", f"{kind}; charset=utf-8"), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                     ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), ("X-Frame-Options", "DENY"),
                     ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; form-action 'none'")):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def allowed(self, mutate=False):
        # Host check stops DNS rebinding; token authenticates the page. Mutating calls
        # also require Origin (when present) to match FACTORY_TRUSTED_ORIGINS / Host.
        if not host_allowed(self.headers.get("Host", "")):
            return False
        if not hmac.compare_digest(self.headers.get("X-Token", "").encode(), token().encode()):
            return False
        if mutate and not origin_allowed(self.headers.get("Origin", ""), self.headers.get("Host", "")):
            return False
        return True

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/ping"):
            if not host_allowed(self.headers.get("Host", "")):
                return self.reply(403)
            if path == "/":
                return self.reply(200, render_page().encode("utf-8"), "text/html")
            return self.reply(200, b'"factory-cockpit"')
        if not path.startswith("/api/"):
            return self.reply(404)
        if not self.allowed(mutate=False):
            return self.reply(403)
        m = re.fullmatch(r"/api/step/([\w-]+)/(\w+)", path)
        if m:
            d = step(*m.groups())
            return self.reply(200, json.dumps(d, ensure_ascii=False).encode()) if d else self.reply(404)
        if path == "/api/state":
            return self.reply(200, json.dumps(state(), ensure_ascii=False).encode())
        m = re.fullmatch(r"/api/board/ideas/(idea-[\w-]+)", path)
        if m:
            try:
                return self.reply(200, json.dumps(board.get_idea(m.group(1)), ensure_ascii=False).encode())
            except (KeyError, ValueError):
                return self.reply(404)
        m = re.fullmatch(r"/api/board/cards/(card-[\w-]+)/spec", path)
        if m:
            try:
                return self.reply(200, json.dumps(board.read_spec(m.group(1)), ensure_ascii=False).encode())
            except (KeyError, ValueError, RuntimeError):
                return self.reply(404)
        m = re.fullmatch(r"/api/board/cards/(card-[\w-]+)", path)
        if m:
            try:
                return self.reply(200, json.dumps(board.get_card(m.group(1)), ensure_ascii=False).encode())
            except (KeyError, ValueError):
                return self.reply(404)
        if path == "/api/signals/runs":
            return self.reply(200, json.dumps(signals_mod.list_signal_runs(30), ensure_ascii=False).encode())
        if path == "/api/signals/routines":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            wd = (qs.get("workdir") or [os.getcwd()])[0]
            include_yaml = (qs.get("yaml") or ["0"])[0] in ("1", "true", "yes")
            return self.reply(200, json.dumps(
                signals_mod.list_routines(wd, include_yaml=include_yaml), ensure_ascii=False,
            ).encode())
        return self.reply(404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        path = self.path.split("?")[0]
        if not self.allowed(mutate=True):
            return self.reply(403)
        if path == "/api/verdict":
            if n > 20_000:
                return self.reply(403)
            try:
                judge(self.rfile.read(n))
            except (ValueError, AttributeError):
                return self.reply(400)
            return self.reply(200, b"{}")
        if path.startswith("/api/signals/"):
            if n > 250_000:
                return self.reply(403)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("body must be an object")
                out = signals_post(path, body)
            except (ValueError, KeyError, RuntimeError) as e:
                return self.reply(400, json.dumps({"error": str(e)}, ensure_ascii=False).encode())
            return self.reply(200, json.dumps(out, ensure_ascii=False).encode())
        if not path.startswith("/api/board/") or n > 250_000:
            return self.reply(403)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("body must be an object")
            out = board_post(path, body)
        except (ValueError, KeyError, RuntimeError) as e:
            return self.reply(400, json.dumps({"error": str(e)}, ensure_ascii=False).encode())
        self.reply(200, json.dumps(out, ensure_ascii=False).encode())

    def log_message(self, *_):
        pass


def board_post(path, body):
    """Mutations for the planning board. Local FACTORY_HOME only."""
    if path == "/api/board/ideas":
        return board.create_idea(body.get("title") or "")
    m = re.fullmatch(r"/api/board/ideas/(idea-[\w-]+)/chat", path)
    if m:
        return board.append_chat(m.group(1), body.get("text") or "")
    m = re.fullmatch(r"/api/board/ideas/(idea-[\w-]+)/spec", path)
    if m:
        return board.draft_spec_from_idea(m.group(1))
    if path == "/api/board/cards":
        return board.create_card_from_spec(body)
    m = re.fullmatch(r"/api/board/cards/(card-[\w-]+)/move", path)
    if m:
        runs = {r["key"]: r for r in state()["runs"]}
        return board.move_card(m.group(1), body.get("column"), runs)
    m = re.fullmatch(r"/api/board/cards/(card-[\w-]+)/link", path)
    if m:
        return board.link_run_key(m.group(1), body.get("runKey"))
    m = re.fullmatch(r"/api/board/cards/(card-[\w-]+)", path)
    if m:
        return board.update_card(m.group(1), body)
    raise ValueError("unknown board endpoint")


def signals_post(path, body):
    """Signal dismiss / promote / turn-into-spec / run / schedule tick / routines."""
    m = re.fullmatch(r"/api/signals/(card-[\w-]+)/dismiss", path)
    if m:
        return signals_mod.dismiss_signal(m.group(1), body.get("reason") or "")
    m = re.fullmatch(r"/api/signals/(card-[\w-]+)/promote", path)
    if m:
        return signals_mod.promote_signal_to_todo(m.group(1))
    m = re.fullmatch(r"/api/signals/(card-[\w-]+)/spec", path)
    if m:
        return signals_mod.turn_signal_into_spec(m.group(1), body.get("spec"))
    if path == "/api/signals/run":
        workdir = body.get("workdir") or os.getcwd()
        return signals_mod.run_signals(
            workdir,
            source=body.get("source") or "all",
            dry_run=bool(body.get("dryRun")),
            routine_name=body.get("routine") or body.get("routineName"),
        )
    if path == "/api/signals/tick":
        workdirs = body.get("workdirs") or []
        if not workdirs:
            # Default: unique workdirs from signal/todo cards plus cwd.
            workdirs = sorted({c.get("workdir") for c in board.list_cards() if c.get("workdir")} | {os.getcwd()})
        return {"results": signals_mod.cockpit_scheduler_tick(workdirs)}
    if path == "/api/signals/routines/validate":
        workdir = body.get("workdir") or os.getcwd()
        loaded = signals_mod.load_config(workdir)
        name = body.get("name") or body.get("routine")
        if name:
            routines = loaded["config"].get("routines") or {}
            if name not in routines:
                raise ValueError(f"routine not found: {name}")
            err = signals_mod.validate_routine(name, routines[name])
        else:
            err = loaded.get("errors") or signals_mod.validate_config(loaded["config"])
        return {"errors": err, "migratedFrom": loaded["config"].get("_migratedFrom"),
                "routines": list((loaded["config"].get("routines") or {}).keys())}
    if path == "/api/signals/routines/save":
        workdir = body.get("workdir") or os.getcwd()
        if body.get("yaml"):
            data = const_mod.parse_simple_yaml(body["yaml"])
            if not isinstance(data, dict):
                raise ValueError("yaml must be a mapping")
            cfg = signals_mod.migrate_config(data)
            return signals_mod.save_config(workdir, cfg)
        name = body.get("name")
        if not name:
            raise ValueError("name or yaml required")
        return signals_mod.upsert_routine(workdir, name, body.get("routine") or body)
    m = re.fullmatch(r"/api/signals/routines/([\w.-]+)/pause", path)
    if m:
        workdir = body.get("workdir") or os.getcwd()
        return signals_mod.set_routine_paused(workdir, m.group(1), True)
    m = re.fullmatch(r"/api/signals/routines/([\w.-]+)/resume", path)
    if m:
        workdir = body.get("workdir") or os.getcwd()
        return signals_mod.set_routine_paused(workdir, m.group(1), False)
    m = re.fullmatch(r"/api/signals/routines/([\w.-]+)/run", path)
    if m:
        workdir = body.get("workdir") or os.getcwd()
        return signals_mod.run_signals(
            workdir,
            source=body.get("source") or "all",
            dry_run=bool(body.get("dryRun")),
            routine_name=m.group(1),
        )
    raise ValueError("unknown signals endpoint")


_SCHEDULER_STARTED = False


def start_signals_scheduler():
    """Background tick while the cockpit process is alive."""
    global _SCHEDULER_STARTED
    if _SCHEDULER_STARTED:
        return
    _SCHEDULER_STARTED = True

    def loop():
        while True:
            time.sleep(60)
            try:
                workdirs = sorted({c.get("workdir") for c in board.list_cards() if c.get("workdir")})
                if workdirs:
                    signals_mod.cockpit_scheduler_tick(workdirs)
            except Exception:
                pass

    threading.Thread(target=loop, name="factory-signals-scheduler", daemon=True).start()


def running():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/ping", timeout=1) as r:
            return r.read() == b'"factory-cockpit"'
    except OSError:
        return False


def main(argv):
    pid = HOME / "cockpit.pid"
    if "--json" in argv:
        return print(json.dumps(state(), ensure_ascii=False))
    if "--watch" in argv:
        return watch(argv[argv.index("--watch") + 1])
    if "--cloud" in argv:
        return PAGE.with_name("cloud").joinpath("index.html").write_text(render_page(cloud=True), encoding="utf-8")
    if "--serve" in argv:
        start_signals_scheduler()
        server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
        pid.write_text(str(os.getpid()))
        return server.serve_forever()
    if "--stop" in argv:
        if running() and pid.exists():
            os.kill(int(pid.read_text()), signal.SIGTERM)
        pid.unlink(missing_ok=True)
        return print("cockpit stopped")
    address = f"http://127.0.0.1:{PORT}/?v={build()}#{token()}"
    if not running():
        subprocess.Popen([sys.executable, "-B", os.path.abspath(__file__), "--serve"], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(30):
            time.sleep(.1)
            if running():
                break
        else:
            raise SystemExit(f"the cockpit did not start; port {PORT} may be in use (change it with FACTORY_PORT)")
    print(address)
    if "--no-open" not in argv:
        import webbrowser
        webbrowser.open(address)


if __name__ == "__main__":
    main(sys.argv[1:])
