#!/usr/bin/env python3
"""Software development ontology (dev-v1) for the Factory memory graph.

The vocabulary lives in ontology/dev-v1.json. This module validates a memory graph against it
and extends the flat graph (lessons, topics, projects, notes) with typed development entities:
runs, roles, acceptance criteria, findings, decisions and checks.
"""
import json, pathlib, re, time

HERE = pathlib.Path(__file__).resolve().parent
TERMS_PATH = HERE / "ontology" / "dev-v1.json"
_CACHE = None


def terms():
    global _CACHE
    if _CACHE is None:
        _CACHE = json.loads(TERMS_PATH.read_text(encoding="utf-8"))
    return _CACHE


def version():
    return terms()["id"]


def slug(text, limit=48):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:limit] or "item"


def validate(graph):
    """Return the vocabulary errors of a memory graph; an empty list means it follows dev-v1."""
    t, errors = terms(), []
    nodes = {n["id"]: n for n in graph.get("nodes", [])}
    for n in graph.get("nodes", []):
        if n.get("type") not in t["classes"]:
            errors.append(f"unknown class {n.get('type')!r} on {n.get('id')}")
    for l in graph.get("links", []):
        rule = t["relations"].get(l.get("name"))
        if not rule:
            errors.append(f"unknown relation {l.get('name')!r}")
            continue
        a, b = nodes.get(l.get("a")), nodes.get(l.get("b"))
        if not a or not b:
            errors.append(f"dangling link {l.get('a')} -> {l.get('b')}")
            continue
        if a["type"] not in rule["from"] or b["type"] not in rule["to"]:
            errors.append(f"bad relation {l.get('name')}: {a['type']} -> {b['type']}")
    return errors


def _add(nodes, nid, cls, label, **more):
    if nid not in nodes:
        nodes[nid] = {"id": nid, "type": cls, "label": label, **{k: v for k, v in more.items() if v is not None}}
    return nid


def _project_node(nodes, nodes_by_label, workdir="", label="", machine="", test=False):
    if test or not (workdir or label):
        return None
    name = label or pathlib.Path(workdir.rstrip("/")).name or workdir
    if name in nodes_by_label:
        return nodes_by_label[name]
    for nid, n in nodes.items():
        if n["type"] == "project" and n["label"] == name:
            nodes_by_label[name] = nid
            return nid
    nid = f"p:?{name}" if not workdir.startswith("/") else f"p:{workdir}"
    _add(nodes, nid, "project", name, text=f"On machine {machine or 'unknown'}")
    nodes_by_label[name] = nid
    return nid


def _run_node(nodes, key, d, machine_label):
    started = d.get("startedAt") or 0
    human = (d.get("human") or {}).get("verdict") if isinstance(d.get("human"), dict) else None
    verdict = d.get("verdict") or "running"
    label = f"{d.get('project') or 'run'} · {time.strftime('%d %b %H:%M', time.localtime(started))}"
    text = " · ".join(str(x) for x in (verdict, human, f"{d.get('rounds', 0)} round(s)" if d.get("rounds") is not None else None,
                                       f"{d.get('agentsOk', '?')}/{d.get('agentsJudged', '?')} agents ok" if d.get("agentsJudged") is not None else None) if x)
    return _add(nodes, f"r:{key}", "run", label, text=text, verdict=verdict, human=human, startedAt=d.get("startedAt"),
                deliveredAt=d.get("deliveredAt"), rounds=d.get("rounds"), machine=d.get("machine") or machine_label,
                project=d.get("project"), kind=d.get("kind"), test=bool(d.get("test")), leadTime=d.get("leadTime"),
                tokens=d.get("tokens"), cost=d.get("cost"))


def _decision_node(nodes, links, run_id, key, d):
    human = (d.get("human") or {}).get("verdict") if isinstance(d.get("human"), dict) else None
    verdict = d.get("verdict") or "running"
    label = verdict + (f" · {human}" if human else "")
    did = _add(nodes, f"d:{key}", "decision", label, text=f"Verdict: {verdict}" + (f" · Human: {human}" if human else ""),
               verdict=verdict, human=human)
    links.append([run_id, did, "verdict"])


def _role_links(nodes, links, run_id, roles):
    """roles is {role: count} or {role: {ok, total}}."""
    for role, value in sorted((roles or {}).items()):
        total = value.get("total", 0) if isinstance(value, dict) else int(value or 0)
        if total <= 0:
            continue
        rid = _add(nodes, f"role:{slug(role)}", "role", role, text="Agent role")
        for _ in range(total):
            links.append([rid, run_id, "worked on"])


def _lesson_refs(nodes, links, lesson_id, refs):
    for ref in refs or []:
        ref = str(ref).strip()
        if not ref:
            continue
        if ref.startswith("runs/"):
            ref = ref[5:]
        target = None
        for nid, n in nodes.items():
            if n["type"] not in ("run", "finding", "criterion"):
                continue
            tail = nid.split(":", 1)[1]
            if ref == nid or ref == tail or (n["type"] == "run" and len(ref) >= 8 and tail.startswith(ref)):
                target = nid
                break
        if target:
            links.append([lesson_id, target, "evidenced by"])


def extend(nodes, links, live_runs, lessons, snap_runs):
    """Extend a flat memory graph (nodes dict, links list of [a, b, name]) with dev-v1 entities."""
    nodes_by_label = {}
    for nid, n in nodes.items():
        if n["type"] == "project":
            nodes_by_label[n["label"]] = nid

    # Snapshot runs (lessons/runs copied from the shared artifact, possibly from other machines).
    seen_keys = set()
    for key, d in (snap_runs or {}).items():
        if not isinstance(d, dict):
            continue
        seen_keys.add(key)
        run_id = _run_node(nodes, key, d, d.get("machine"))
        _project = _project_node(nodes, nodes_by_label, label=d.get("project") or "project", machine=d.get("machine"))
        if _project:
            links.append([run_id, _project, "targets"])
        _decision_node(nodes, links, run_id, key, d)
        _role_links(nodes, links, run_id, d.get("roles"))
        for field, name in (("lessonsLearned", "learned in"), ("lessonsUsed", "used in")):
            for lk in d.get(field) or []:
                if f"l:{lk}" in nodes:
                    links.append([f"l:{lk}", run_id, name])
        for cat, counts in sorted((d.get("defects") or {}).items()):
            total = counts[0] if isinstance(counts, (list, tuple)) and counts else counts if isinstance(counts, int) else 0
            if not total:
                continue
            fid = _add(nodes, f"f:{key}:{slug(cat)}", "finding", cat or "unclassified",
                       text=f"{total} finding(s)" + (f", {counts[1]} non-minor" if isinstance(counts, (list, tuple)) and len(counts) > 1 else ""),
                       count=total)
            links.append([run_id, fid, "yields"])

    # Live runs discovered from Claude Code transcripts have criteria, findings and agents.
    for r in live_runs or []:
        key = r.get("key")
        if not key:
            continue
        known = key in seen_keys
        state, human = r.get("state") or "running", r.get("human") or {}
        agents = [a for l in r.get("launches") or [] for a in l.get("agents") or []]
        run_id = f"r:{key}"
        if not known:
            d = {"startedAt": r.get("startedAt"), "deliveredAt": r.get("endedAt"), "verdict": state,
                 "human": human if isinstance(human, dict) and human.get("verdict") else None,
                 "rounds": r.get("rounds"), "agentsOk": sum(1 for a in agents if a.get("ok") is True),
                 "agentsJudged": sum(1 for a in agents if a.get("ok") is not None),
                 "machine": r.get("machine"), "kind": r.get("kind"), "test": r.get("test"), "leadTime": r.get("leadTime"),
                 "tokens": r.get("tokens"), "cost": r.get("cost"), "project": pathlib.Path(r.get("workdir", "").rstrip("/")).name or "run"}
            run_id = _run_node(nodes, key, d, r.get("machine") or "")
            _project = _project_node(nodes, nodes_by_label, workdir=r.get("workdir", ""), test=bool(r.get("test")))
            if _project:
                links.append([run_id, _project, "targets"])
            _decision_node(nodes, links, run_id, key, d)
            role_counts = {}
            for a in agents:
                role = str(a.get("role") or "Other")
                role_counts[role] = role_counts.get(role, 0) + 1
            _role_links(nodes, links, run_id, role_counts)
        criteria_ids = set()
        for xi, l in enumerate(r.get("launches") or []):
            for c in l.get("criteria") or []:
                cid = str(c.get("id") or "")
                if not cid or cid in criteria_ids:
                    continue
                criteria_ids.add(cid)
                nid = _add(nodes, f"c:{key}:{cid}", "criterion", cid, text=c.get("text", ""), kind=c.get("kind"), rounds=c.get("rounds") or {})
                links.append([run_id, nid, "has criterion"])
            for di, d0 in enumerate(l.get("defects") or []):
                cat = d0.get("category") if d0.get("category") not in (None, "", "none", "nenhuma") else ""
                fid = _add(nodes, f"f:{key}:{xi}:{di}", "finding", cat or d0.get("where") or "finding",
                           text=d0.get("problem", ""), severity=d0.get("severity"), round=d0.get("round"), where=d0.get("where"))
                links.append([run_id, fid, "yields"])
                if d0.get("severity") == "criterion" and f"c:{key}:{d0.get('where')}" in nodes:
                    links.append([fid, f"c:{key}:{d0.get('where')}", "about"])

    # Lessons: checks that enforce them and evidence references to runs/findings/criteria.
    for k, l in (lessons or {}).items():
        lesson_id = f"l:{k}"
        if lesson_id not in nodes:
            continue
        for field in ("appliesTo", "enforcedAs", "evidenceRefs"):
            if field in l:
                nodes[lesson_id][field] = l[field]
        _lesson_refs(nodes, links, lesson_id, l.get("evidenceRefs"))
        check = str(l.get("enforcedAs") or "").strip()
        if check:
            kid = _add(nodes, f"k:{slug(check)}", "check", check, text=f"Check that enforces the lesson {k.replace('-', ' ')}")
            links.append([lesson_id, kid, "enforced by"])
    return nodes, links


def memory_info():
    t = terms()
    return {"id": t["id"], "classes": sorted(t["classes"]), "relations": sorted(t["relations"])}
