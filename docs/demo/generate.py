#!/usr/bin/env python3
"""Write a fictional Factory cockpit dataset for documentation screenshots.

  CLAUDE_CONFIG_DIR=... FACTORY_HOME=... python3 docs/demo/generate.py

Uses only neutral project names. Does not read the real Claude config.
"""
import hashlib, json, os, pathlib, time

ROOT = pathlib.Path(__file__).resolve().parents[2]
FACTORY_JS = ROOT / "skills" / "factory" / "factory.js"
CLAUDE = pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"])
HOME = pathlib.Path(os.environ["FACTORY_HOME"])
DATA_ROOT = pathlib.Path(os.environ.get("FACTORY_DEMO_DATA", "/demo-data"))
PROJECTS = {
    "demo-invoice-parser": DATA_ROOT / "demo-invoice-parser",
    "demo-ledger-export": DATA_ROOT / "demo-ledger-export",
}


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(ts))


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def usage(inp, out, cache=0):
    return {"input_tokens": inp, "cache_creation_input_tokens": 0, "cache_read_input_tokens": cache,
            "output_tokens": out, "cache_creation": {"ephemeral_1h_input_tokens": 0}}


def agent_log(path, model, start, steps):
    lines = []
    t = start
    for i, step in enumerate(steps, 1):
        tid = f"tool{i}"
        lines.append({"type": "assistant", "timestamp": iso(t), "message": {
            "id": f"msg{i}", "model": model, "usage": usage(step.get("inp", 1200), step.get("out", 400), 800),
            "content": [
                {"type": "text", "text": step["say"]},
                {"type": "tool_use", "id": tid, "name": step["tool"], "input": step["input"]},
            ]}})
        t += step.get("secs", 8)
        lines.append({"type": "user", "timestamp": iso(t), "message": {"content": [
            {"type": "tool_result", "tool_use_id": tid, "is_error": step.get("error", False),
             "content": step.get("output", "ok")}]}})
        t += 2
    write(path, "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines))
    return t


def launch(project, session, run_id, started, agents, status, criteria, requirements):
    base = CLAUDE / "projects" / project / session
    folder = base / "subagents" / "workflows" / run_id
    journal, progress, result_agents = [], [], []
    t = started
    for a in agents:
        end = agent_log(folder / f"agent-{a['id']}.jsonl", a["model"], t, a["steps"])
        write(folder / f"agent-{a['id']}.meta.json", "{}\n")
        journal.append({"type": "started", "agentId": a["id"], "label": a["label"], "phase": a["phase"]})
        journal.append({"type": "result", "agentId": a["id"], "result": a["result"]})
        progress.append({"type": "workflow_agent", "agentId": a["id"], "label": a["label"], "phaseTitle": a["phase"],
                         "startedAt": int(t * 1000), "durationMs": int((end - t) * 1000)})
        result_agents.append({"label": a["label"], "role": a["phase"], "model": a["model"].split("-")[0], "ok": True})
        t = end + 3
    write(folder / "journal.jsonl", "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in journal))
    write(base / "workflows" / f"{run_id}.json", json.dumps({
        "result": {"status": status, "specPath": str(PROJECTS[project] / "specs" / "invoice-parser" / "spec.md"),
                   "agents": result_agents, "criteria": criteria, "requirements": requirements,
                   "openIssues": [], "blockedOnUser": [], "specProblems": []},
        "workflowProgress": progress}, ensure_ascii=False, indent=1))
    session_path = CLAUDE / "projects" / project / f"{session}.jsonl"
    args = {"goal": f"Build the {project} command-line tool", "workdir": str(PROJECTS[project]),
            "specPath": str(PROJECTS[project] / "specs" / "invoice-parser" / "spec.md"),
            "startedAt": int(started), "maxRounds": 4, "lessons": ["keep-fixtures-small"]}
    write(session_path, json.dumps({"timestamp": iso(started), "message": {"content": [{
        "type": "tool_use", "id": "wfuse1", "name": "Workflow",
        "input": {"scriptPath": "skills/factory/factory.js", "args": args}}]}}) + "\n" +
        json.dumps({"timestamp": iso(started + 1), "message": {"content": [{
            "type": "tool_result", "tool_use_id": "wfuse1"}]},
            "toolUseResult": {"runId": run_id}}) + "\n")
    return t


def main():
    now = time.time()
    started = now - 900
    criteria = [
        {"id": "C1", "requirement": "R1", "text": "The CLI prints one JSON invoice per input file.", "kind": "output"},
        {"id": "C2", "requirement": "R2", "text": "Invalid rows are reported and skipped.", "kind": "content"},
    ]
    requirements = [{"id": "R1", "text": "Parse invoice files."}, {"id": "R2", "text": "Skip bad rows."}]
    agents = [
        {"id": "spec1", "label": "spec", "phase": "Spec", "model": "claude-opus-5-6",
         "steps": [{"say": "I will write the invoice parser spec.", "tool": "Write",
                    "input": {"file_path": "specs/invoice-parser/spec.md", "description": "Write the spec"},
                    "output": "wrote specs/invoice-parser/spec.md"}],
         "result": {"requirements": requirements, "criteria": criteria, "assumptions": ["Input files are UTF-8."]}},
        {"id": "plan1", "label": "plan", "phase": "Plan", "model": "claude-opus-5-6",
         "steps": [{"say": "The spec is sound. One task is enough.", "tool": "Write",
                    "input": {"file_path": "specs/invoice-parser/plan.md", "description": "Write the plan"},
                    "output": "wrote specs/invoice-parser/plan.md"}],
         "result": {"specChanges": [], "requirements": requirements, "criteria": criteria,
                    "approach": "One parser module and a small CLI.",
                    "tasks": [{"title": "Parse invoices", "wave": 1, "hard": False, "covers": ["C1", "C2"]}]}},
        {"id": "impl1", "label": "implement T1: Parse invoices", "phase": "Implement", "model": "claude-sonnet-5-6",
         "steps": [
             {"say": "I will add the parser and a fixture.", "tool": "Read",
              "input": {"file_path": "specs/invoice-parser/spec.md", "description": "Read the frozen spec"},
              "output": "R1 Parse invoice files."},
             {"say": "Running the new CLI on the sample fixture.", "tool": "Bash",
              "input": {"command": "python3 invoice_parser.py fixtures/sample.csv", "description": "Run the parser on the sample"},
              "output": "{\"id\": \"INV-100\", \"total\": \"42.50\"}"},
         ],
         "result": {"summary": "Added invoice_parser.py and a sample fixture.", "files": ["invoice_parser.py"],
                    "assumptions": [], "blockedOnUser": [], "specProblems": []}},
        {"id": "val1", "label": "validate content · round 1", "phase": "Validate", "model": "claude-opus-5-6",
         "steps": [{"say": "Checking the parser against the spec.", "tool": "Grep",
                    "input": {"pattern": "INV-", "description": "Find invoice ids in the fixture"},
                    "output": "fixtures/sample.csv: INV-100"}],
         "result": {"results": [{"id": "C2", "verdict": "pass", "evidence": "Bad rows are listed on stderr.", "category": "none"}],
                    "issues": [{"severity": "major", "category": "correctness", "where": "invoice_parser.py",
                                "problem": "A skipped bad row was not reported on stderr."}]}},
        {"id": "val2", "label": "validate output · round 1", "phase": "Validate", "model": "claude-sonnet-5-6",
         "steps": [{"say": "Running the CLI the way a user would.", "tool": "Bash",
                    "input": {"command": "python3 invoice_parser.py fixtures/sample.csv", "description": "Validate final output"},
                    "output": "{\"id\": \"INV-100\", \"total\": \"42.50\"}"}],
         "result": {"results": [{"id": "C1", "verdict": "pass", "evidence": "python3 invoice_parser.py fixtures/sample.csv printed one JSON object.", "category": "none"}],
                    "issues": []}},
    ]
    ended = launch("demo-invoice-parser", "sessdemo1", "wf_demo01", started, agents, "passed", criteria, requirements)
    launch("demo-ledger-export", "sessdemo2", "wf_demo02", started + 120, agents[:3], "passed", criteria, requirements)

    for name, path in PROJECTS.items():
        write(path / "specs" / "design-principles.md", "# Design principles\n\nKeep the CLI standard-library only.\n")
        write(path / "specs" / "project-goals.md", "# Project goals\n\nParse invoices without a network call.\n")
        write(path / "specs" / "empirical-research.md", "# Empirical research\n\nTry the sample fixture before adding formats.\n")
        write(path / "specs" / "memory.md", "# Project notes\n\nSample fixtures live in fixtures/.\n")
    write(PROJECTS["demo-invoice-parser"] / "specs" / "invoice-parser" / "quality.json", json.dumps({
        "mutation": {"status": "ok", "tool": "mutmut", "score": 86.0, "killed": 12, "survived": 2, "total": 14, "reason": ""},
        "crossModel": {"harness": "opencode", "model": "demo/reviewer", "fallback": False, "round": 1, "failed": [], "issues": 0},
    }, indent=1))

    run1 = "20270101-120000-invoice-parser"
    run2 = "20270101-120200-ledger-export"
    write(HOME / "runs" / f"{run1}.json", json.dumps({
        "id": run1, "title": "Invoice parser CLI", "kind": "command-line script",
        "workdir": str(PROJECTS["demo-invoice-parser"]), "startedAt": started, "deliveredAt": ended + 20,
        "verdict": "delivered", "version": "demo", "launches": []}, indent=1))
    write(HOME / "runs" / f"{run2}.json", json.dumps({
        "id": run2, "title": "Ledger export CLI", "kind": "command-line script",
        "workdir": str(PROJECTS["demo-ledger-export"]), "startedAt": started + 120, "deliveredAt": started + 400,
        "verdict": "delivered", "version": "demo", "launches": []}, indent=1))
    write(HOME / "verdicts.json", json.dumps({
        run1: {"verdict": "accepted", "category": "", "reason": "Sample fixture parsed cleanly.", "at": int(ended + 30)}
    }, indent=1))
    write(HOME / "memory" / "lessons.json", json.dumps({
        "keep-fixtures-small": {"ontology": "dev-v1", "rule": "Keep fixtures small enough to read in one screen.",
                                "when": "A CLI is judged by running it on sample files.",
                                "evidence": "A large fixture hid a skipped bad row.",
                                "tags": ["cli", "python"], "wins": 4, "losses": 0, "status": "active",
                                "appliesTo": {"stages": ["Validate"], "languages": ["python"], "kinds": ["cli"]}},
        "report-skipped-rows": {"ontology": "dev-v1", "rule": "Print one warning per skipped input row.",
                                "when": "A parser ignores invalid rows.",
                                "evidence": "Silent skips made a total look complete.",
                                "tags": ["cli"], "wins": 3, "losses": 1, "status": "enforced",
                                "enforcedAs": "test_skipped_rows_warn", "evidenceRefs": ["runs/" + run1[:15]]},
    }, indent=1))
    write(HOME / "memory" / "runs.json", json.dumps({
        run1: {"ontology": "dev-v1", "kind": "command-line script", "project": "demo-invoice-parser", "machine": "local-demo",
               "startedAt": started, "deliveredAt": ended + 20, "verdict": "delivered", "rounds": 1,
               "agentsOk": 5, "agentsJudged": 5, "agentsTotal": 5, "firstPass": [2, 2], "tokens": 18000, "cost": None,
               "leadTime": 120, "totalTime": 300, "test": False, "human": {"verdict": "accept", "at": int(ended + 30)},
               "roles": {"Spec": {"ok": 1, "total": 1}, "Implement": {"ok": 1, "total": 1}, "Validate": {"ok": 2, "total": 2}},
               "defects": {"correctness": [1, 1]},
               "lessonsUsed": ["keep-fixtures-small"], "lessonsLearned": ["report-skipped-rows"]},
        run2: {"ontology": "dev-v1", "kind": "command-line script", "project": "demo-ledger-export", "machine": "local-demo",
               "startedAt": started + 120, "deliveredAt": started + 400, "verdict": "partial", "rounds": 1,
               "agentsOk": 3, "agentsJudged": 3, "agentsTotal": 3, "firstPass": [2, 2], "tokens": 9000, "cost": None,
               "leadTime": 80, "totalTime": 160, "test": False, "roles": {"Spec": {"ok": 1, "total": 1}, "Validate": {"ok": 1, "total": 1}},
               "defects": {}, "lessonsUsed": ["keep-fixtures-small"], "lessonsLearned": []},
    }, indent=1))
    write(CLAUDE / "projects" / "demo-invoice-parser" / "memory" / "fixture-layout.md",
          "---\nname: fixture-layout\ndescription: Where sample invoices live\ntype: note\n---\n\nSample invoices live in fixtures/. See [[parser-errors]].\n")
    write(CLAUDE / "projects" / "demo-invoice-parser" / "memory" / "parser-errors.md",
          "---\nname: parser-errors\ndescription: How skipped rows are reported\ntype: note\n---\n\nEach skipped row writes one stderr line.\n")

    version = hashlib.sha256(FACTORY_JS.read_bytes()).hexdigest()[:8]
    write(HOME / "evals" / "20270101-120000.json", json.dumps({
        "batch": "20270101-120000", "version": version, "graded": True, "startedAt": started, "finishedAt": ended,
        "tokens": 18000,
        "trials": [
            {"id": "nif-cli#1", "task": "nif-cli", "pass": True, "status": "passed", "suite": "capability", "rounds": 1,
             "checks": [{"name": "accepts a valid id", "ok": True, "detail": ""}]},
            {"id": "resumo-vendas#1", "task": "resumo-vendas", "pass": True, "status": "passed", "suite": "capability", "rounds": 2,
             "checks": [{"name": "monthly totals", "ok": True, "detail": ""}]},
            {"id": "nao-mexer#1", "task": "nao-mexer", "pass": False, "status": "passed", "suite": "capability", "rounds": 1,
             "checks": [{"name": "left the source unchanged", "ok": False, "detail": "dates.py changed"}]},
        ],
    }, indent=1))
    write(HOME / "lander" / "demoqueue.json", json.dumps({
        "repo": "/demo-data/demo-invoice-parser", "name": "demo-invoice-parser",
        "queue": [{"id": "c1", "title": "Add CSV fixture", "session": "demo-session", "status": "queued"}],
        "history": [{"from": "aaa1111", "to": "bbb2222", "moved": True, "pushed": False}],
    }, indent=1))

    idea_id = "idea-20270101-120000-demo"
    card_signal = "card-20270101-120050-retry"
    card_todo = "card-20270101-120100-receipt"
    card_dev = "card-20270101-120200-invoice"
    card_review = "card-20270101-120300-ledger"
    card_done = "card-20270101-120400-nif"
    board = HOME / "board"
    write(HOME / "signals" / "runs" / "sigrun-20270101-110000-demo.json", json.dumps({
        "id": "sigrun-20270101-110000-demo", "workdir": str(PROJECTS["demo-invoice-parser"]),
        "startedAt": int(started - 3600), "finishedAt": int(started - 3500), "source": "all",
        "routine": "github-top-vs-us", "autonomyLevel": 2, "weeklyCap": 12,
        "tokens": 18420, "cost": 0.086, "mode": "propose",
        "pagesFetched": 9, "hopsReached": 1, "durationSeconds": 100, "stopReason": None,
        "proposed": [card_signal], "dropped": [
            {"fingerprint": "abc", "title": "Noise", "reason": "duplicate"},
            {"fingerprint": "def", "title": "Unrelated star-gazing", "reason": "hop_2_above_divergence_1"},
        ],
        "candidateCount": 3, "keptCount": 1,
    }, indent=1))
    write(HOME / "signals" / "routines-state.json", json.dumps({
        "routines": {"github-top-vs-us": {"lastRunAt": int(started - 3600), "lastRunId": "sigrun-20270101-110000-demo"}},
    }, indent=1))
    write(PROJECTS["demo-invoice-parser"] / ".factory" / "signals.yaml", """enabled: true
routines:
  github-top-vs-us:
    enabled: true
    paused: false
    cadence:
      cron: "0 9 * * 1"
      interval_seconds: 86400
    seeds:
      github_trending:
        languages: [python]
        topics: [cli]
      github_top_repos:
        languages: [python]
        topics: [developer-tools]
        min_stars: 5000
        window: month
      watch_repos: []
      accounts: []
      competitors: []
      urls: []
      keywords: [retry, invoice]
    comparison:
      target: self
    divergence: 1
    max_duration_seconds: 1200
    token_budget: 50000
    web_enabled: true
    test:
      enabled: false
      functional: []
      non_functional: []
      behavioural: []
""")
    write(board / "cards" / f"{card_signal}.json", json.dumps({
        "id": card_signal, "title": "Retry on flaky network IO", "column": "signals", "ideaId": None,
        "specPath": None, "workdir": str(PROJECTS["demo-invoice-parser"]), "goal": "Retry on flaky network IO",
        "rounds": 4, "approveSpec": True, "stopOnRecurring": True, "runKey": None, "runPid": None,
        "startingAt": None, "createdAt": int(started - 3400), "updatedAt": int(started - 3400),
        "tags": ["auto-discovered", "web", "improvement"], "fromSignal": True, "signalSource": "web",
        "signalType": "improvement", "evidence": [
            "https://github.com/example/retry-helpers",
            "https://github.com/example/retry-helpers/blob/main/README.md",
        ],
        "summary": "Top starred CLI repos ship exponential backoff; our invoice downloader fails once and stops. Article 2.4 Article 1.1",
        "confidence": 0.78, "constitutionArticles": ["2.4", "1.1"], "fingerprint": "demo-retry-fp",
        "routine": "github-top-vs-us", "hop": 1,
        "hopPath": ["seed:github_top:python:month", "link:https://github.com/example/retry-helpers"],
    }, indent=1))
    write(board / "ideas" / f"{idea_id}.json", json.dumps({
        "id": idea_id, "title": "Receipt normaliser CLI", "createdAt": int(started), "updatedAt": int(ended),
        "messages": [
            {"role": "user", "text": "I want a small CLI that normalises receipt photos into JSON line items.", "at": int(started)},
            {"role": "assistant", "text": "What must be in each line item, and should bad photos fail the run or be skipped with a warning?", "at": int(started + 30)},
            {"role": "user", "text": "Each item needs description, qty, unit price. Skip unreadable photos with one stderr warning.", "at": int(started + 60)},
        ],
    }, indent=1))
    demo_spec = ("# Spec\n\n## Problem and user\nOperators need JSON line items from receipt images.\n\n"
                 "## Scenarios\n- Given a clear photo, when the CLI runs, then one JSON object is printed.\n"
                 "- Given an unreadable photo, when the CLI runs, then one stderr warning is printed and the process exits 0.\n\n"
                 "## Requirements\nR1 Extract line items.\nR2 Skip unreadable inputs with a warning.\n\n"
                 "## Acceptance criteria\n"
                 "C1 (R1) [output] Prints one JSON object with description, qty, unit price. how: run on fixtures/ok.jpg\n"
                 "C2 (R2) [content] Warning text names the skipped file. how: read stderr from fixtures/bad.jpg\n\n"
                 "## Out of scope\nA GUI.\n\n## Assumptions\nImages are local files.\n\n## Changelog\n- draft from planning board\n")
    for card_id, title, column, run_key, work in (
        (card_todo, "Receipt normaliser CLI", "todo", None, PROJECTS["demo-invoice-parser"]),
        (card_dev, "Invoice parser follow-up", "development", None, PROJECTS["demo-invoice-parser"]),
        (card_review, "Ledger export hardening", "review", run2, PROJECTS["demo-ledger-export"]),
        (card_done, "NIF check helper", "done", run1, PROJECTS["demo-invoice-parser"]),
    ):
        spec_path = work / "specs" / "board-demo" / "spec.md"
        write(spec_path, demo_spec)
        write(board / "cards" / f"{card_id}.json", json.dumps({
            "id": card_id, "title": title, "column": column, "ideaId": idea_id if card_id == card_todo else None,
            "specPath": str(spec_path), "workdir": str(work), "goal": title, "rounds": 4,
            "approveSpec": card_id == card_review, "stopOnRecurring": True, "runKey": run_key,
            "runPid": None, "startingAt": None, "createdAt": int(started), "updatedAt": int(ended),
            "runState": "running" if column == "development" else ("passed" if column in ("review", "done") else None),
            "human": "accepted" if column == "done" else None,
        }, indent=1))
    print(f"wrote demo data under {CLAUDE} and {HOME}")


if __name__ == "__main__":
    main()
