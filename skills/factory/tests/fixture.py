"""Fictional Factory fixture for the tests: one local launch, one snapshot run and three lessons."""
import json, pathlib, time

SNAP = "20270101-120000-demo-invoice-parser"
SNAP_REF = "runs/" + SNAP[:15]
CRITERIA = [
    {"id": "C1", "requirement": "R1", "text": "Output mentions the total.", "kind": "output"},
    {"id": "C2", "requirement": "R1", "text": "Bad rows are reported.", "kind": "content"},
]


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(ts))


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def build(base):
    """Write a temp Claude config, Factory home and fake project. Returns their paths and ids."""
    base = pathlib.Path(base)
    claude, home, data = base / "claude", base / "home", base / "data"
    work = data / "demo-proj"
    write(work / "README.md", "# Demo project\n")
    now = int(time.time())
    t0 = now - 600
    requirements = [{"id": "R1", "text": "Parse the demo file."}]
    result = {"status": "passed", "specPath": str(work / "specs" / "demo" / "spec.md"),
              "agents": [{"label": "spec", "role": "Spec", "model": "opus", "ok": True},
                         {"label": "implement T1", "role": "Implement", "model": "sonnet", "ok": True},
                         {"label": "validate content \u00b7 round 1", "role": "Validate", "model": "opus", "ok": True}],
              "requirements": requirements, "criteria": CRITERIA, "openIssues": [], "blockedOnUser": [], "specProblems": []}
    journal = [
        {"type": "started", "agentId": "spec1", "label": "spec", "phase": "Spec"},
        {"type": "result", "agentId": "spec1", "result": {"requirements": requirements, "criteria": CRITERIA}},
        {"type": "started", "agentId": "impl1", "label": "implement T1", "phase": "Implement"},
        {"type": "result", "agentId": "impl1", "result": {"summary": "Added the parser."}},
        {"type": "started", "agentId": "val1", "label": "validate content \u00b7 round 1", "phase": "Validate"},
        {"type": "result", "agentId": "val1", "result": {
            "results": [{"id": "C1", "verdict": "pass", "evidence": "Prints the total.", "category": "none"},
                        {"id": "C2", "verdict": "fail", "evidence": "Bad rows are silent.", "category": "correctness"}],
            "issues": [{"severity": "major", "category": "correctness", "where": "demo.py",
                        "problem": "A bad row was not reported."}]}},
    ]
    progress = [
        {"type": "workflow_agent", "agentId": "spec1", "label": "spec", "phaseTitle": "Spec", "startedAt": (t0 + 0) * 1000, "durationMs": 10000},
        {"type": "workflow_agent", "agentId": "impl1", "label": "implement T1", "phaseTitle": "Implement", "startedAt": (t0 + 13) * 1000, "durationMs": 9000},
        {"type": "workflow_agent", "agentId": "val1", "label": "validate content \u00b7 round 1", "phaseTitle": "Validate", "startedAt": (t0 + 25) * 1000, "durationMs": 10000},
    ]
    run_id = "wf_demo01"
    session = claude / "projects" / "demo-proj" / "sessdemo1"
    folder = session / "subagents" / "workflows" / run_id
    write(folder / "journal.jsonl", "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in journal))
    write(folder / "agent-spec1.jsonl", json.dumps({"type": "assistant", "timestamp": iso(t0 + 5),
          "message": {"id": "m1", "model": "claude-opus-5-6", "usage": {"input_tokens": 100, "output_tokens": 50,
          "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "cache_creation": {"ephemeral_1h_input_tokens": 0}},
          "content": [{"type": "text", "text": "Spec ready."}]}}) + "\n")
    write(session / "workflows" / f"{run_id}.json", json.dumps({"result": result, "workflowProgress": progress}, ensure_ascii=False))
    args = {"goal": "Build the demo parser", "workdir": str(work), "specPath": result["specPath"], "startedAt": t0,
            "maxRounds": 4, "lessons": ["keep-fixtures-small"]}
    lines = [
        {"timestamp": iso(t0), "message": {"content": [{"type": "tool_use", "id": "wfuse1", "name": "Workflow",
            "input": {"scriptPath": "skills/factory/factory.js", "args": argv(args)}}]}},
        {"timestamp": iso(t0 + 1), "message": {"content": [{"type": "tool_result", "tool_use_id": "wfuse1"}]},
         "toolUseResult": {"runId": run_id}},
    ]
    write(claude / "projects" / "demo-proj" / "sessdemo1.jsonl", "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines))
    lessons = {
        "keep-fixtures-small": {"ontology": "dev-v1", "rule": "Keep fixtures small enough to read in one screen.",
                                "when": "A CLI is judged by running it on sample files.",
                                "evidence": "A large fixture hid a skipped bad row.", "tags": ["cli", "python"],
                                "wins": 2, "losses": 0, "status": "active",
                                "appliesTo": {"stages": ["Validate"], "languages": ["python"], "kinds": ["cli"]}},
        "report-skipped-rows": {"ontology": "dev-v1", "rule": "Print one warning per skipped input row.",
                                "when": "A parser ignores invalid rows.", "evidence": "Silent skips made a total look complete.",
                                "tags": ["cli"], "wins": 3, "losses": 1, "status": "enforced",
                                "enforcedAs": "test_skipped_rows_warn", "evidenceRefs": [SNAP_REF]},
        "criterion-first": {"ontology": "dev-v1", "rule": "Check each acceptance criterion before claiming done.",
                            "when": "A spec has numbered acceptance criteria.", "evidence": "A criterion passed only after a fix.",
                            "tags": ["general"], "wins": 1, "losses": 0, "status": "active"},
    }
    runs = {
        SNAP: {"ontology": "dev-v1", "kind": "code", "project": "demo-invoice-parser", "machine": "demo-machine",
               "startedAt": now - 300, "deliveredAt": now - 200, "verdict": "delivered", "rounds": 2,
               "agentsOk": 4, "agentsJudged": 5, "agentsTotal": 6, "firstPass": [1, 2], "tokens": 1200, "cost": None,
               "leadTime": 90, "totalTime": 100, "test": False, "human": {"verdict": "accept", "at": now - 190},
               "roles": {"reviewer-code": {"ok": 1, "total": 2}, "Spec": {"ok": 1, "total": 1}},
               "defects": {"correctness": [2, 1]},
               "lessonsUsed": ["keep-fixtures-small"], "lessonsLearned": ["report-skipped-rows"]}
    }
    write(home / "memory" / "lessons.json", json.dumps(lessons, ensure_ascii=False, indent=1))
    write(home / "memory" / "runs.json", json.dumps(runs, ensure_ascii=False, indent=1))
    write(home / "machine.id", "demo-machine")
    write(home / "verdicts.json", "{}")
    return {"base": base, "claude": claude, "home": home, "data": data, "work": work, "t0": t0}


def argv(args):
    return json.dumps(args)
