#!/usr/bin/env python3
"""Write a fictional Factory cockpit dataset for documentation and visual QA.

  CLAUDE_CONFIG_DIR=... FACTORY_HOME=... python3 docs/demo/generate.py

Uses only neutral project names. Does not read the real Claude config.
FACTORY_DEMO_DATA chooses where the fake project folders go (default /demo-data).

The seed covers overview run statuses, lander/ship/evals, every planning-board
column, ideas chat, signal routines with history, and cards rich enough to open
the signal detail sheet.
"""
import hashlib, json, os, pathlib, shutil, subprocess, time

ROOT = pathlib.Path(__file__).resolve().parents[2]
FACTORY_JS = ROOT / "skills" / "factory" / "factory.js"
CLAUDE = pathlib.Path(os.environ["CLAUDE_CONFIG_DIR"])
HOME = pathlib.Path(os.environ["FACTORY_HOME"])
DATA_ROOT = pathlib.Path(os.environ.get("FACTORY_DEMO_DATA", "/demo-data"))
PROJECTS = {
    "demo-invoice-parser": DATA_ROOT / "demo-invoice-parser",
    "demo-ledger-export": DATA_ROOT / "demo-ledger-export",
    "demo-receipt-scan": DATA_ROOT / "demo-receipt-scan",
}

CONSTITUTION = """---
version: 1
autonomy_level: 2
signals_per_week: 12
ship: allow
allowed_sources: [web, test]
---

# Constitution for demo projects

## Mission and non-goals

1.1 Mission: turn invoice, ledger, and receipt files into checked JSON without a network call.
1.2 Non-goal: become a hosted SaaS or a silent auto-deployer.

## Inviolable rules

2.1 MUST keep sample fixtures on the local machine.
2.4 MUST require evidence links for every improvement signal.
2.5 MUST force `--approve-spec` for cards that originated from auto-discovered signals.

## Definition of ready

3.1 Ready work has problem, scenarios, requirements, acceptance criteria, out of scope, assumptions, and changelog.
3.3 A constitution violation means the work is not ready; report status `constitution_violation`.

## Evolution policy

4.2 The agent may propose fixes and small UX polish (autonomy level 1).

## Technical, data, privacy and security constraints

5.1 Helpers use Python 3.8+ and the standard library only.
"""

SIGNALS_YAML = """enabled: true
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
      keywords: [retry, invoice, receipt]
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
  competitor-watch:
    enabled: true
    paused: true
    cadence:
      cron: "0 10 * * 3"
      interval_seconds: 172800
    seeds:
      github_trending:
        languages: [python]
        topics: [cli]
      github_top_repos:
        languages: [python]
        topics: [cli]
        min_stars: 1000
        window: week
      watch_repos: []
      accounts: []
      competitors: []
      urls: []
      keywords: [ledger, export]
    comparison:
      target: self
    divergence: 2
    max_duration_seconds: 900
    token_budget: 30000
    web_enabled: true
    test:
      enabled: false
      functional: []
      non_functional: []
      behavioural: []
"""

DEMO_SPEC = (
    "# Spec\n\n## Problem and user\nOperators need JSON line items from receipt images.\n\n"
    "## Scenarios\n- Given a clear photo, when the CLI runs, then one JSON object is printed.\n"
    "- Given an unreadable photo, when the CLI runs, then one stderr warning is printed and the process exits 0.\n\n"
    "## Requirements\nR1 Extract line items.\nR2 Skip unreadable inputs with a warning.\n\n"
    "## Acceptance criteria\n"
    "C1 (R1) [output] Prints one JSON object with description, qty, unit price. how: run on fixtures/ok.jpg\n"
    "C2 (R2) [content] Warning text names the skipped file. how: read stderr from fixtures/bad.jpg\n\n"
    "## Out of scope\nA GUI.\n\n## Assumptions\nImages are local files.\n\n## Changelog\n- draft from planning board\n"
)


def board_spec(problem):
    return DEMO_SPEC.replace("Operators need JSON line items from receipt images.", problem, 1)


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


def reset_tree(path):
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)


def keep_alive():
    """A live dummy PID so the cockpit treats the in-progress session as running."""
    pid_path = HOME / "demo-session.pid"
    if pid_path.exists():
        try:
            old = int(pid_path.read_text(encoding="utf-8").strip())
            os.kill(old, 0)
            return old
        except (OSError, ValueError):
            pass
    proc = subprocess.Popen(["sleep", "86400"], start_new_session=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    write(pid_path, str(proc.pid) + "\n")
    return proc.pid


def launch(project, session, run_id, started, agents, status, criteria, requirements,
           spec_rel="invoice-parser", extra=None, finished=True, live_pid=None):
    base = CLAUDE / "projects" / project / session
    folder = base / "subagents" / "workflows" / run_id
    journal, progress, result_agents = [], [], []
    t = started
    spec_path = str(PROJECTS[project] / "specs" / spec_rel / "spec.md")
    for a in agents:
        end = agent_log(folder / f"agent-{a['id']}.jsonl", a["model"], t, a["steps"])
        write(folder / f"agent-{a['id']}.meta.json", "{}\n")
        journal.append({"type": "started", "agentId": a["id"], "label": a["label"], "phase": a["phase"]})
        if a.get("done", True):
            journal.append({"type": "result", "agentId": a["id"], "result": a["result"]})
        progress.append({"type": "workflow_agent", "agentId": a["id"], "label": a["label"], "phaseTitle": a["phase"],
                         "startedAt": int(t * 1000), "durationMs": int((end - t) * 1000)})
        result_agents.append({"label": a["label"], "role": a["phase"], "model": a["model"].split("-")[0],
                              "ok": a.get("ok", True)})
        t = end + 3
    write(folder / "journal.jsonl", "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in journal))
    if finished:
        result = {"status": status, "specPath": spec_path, "agents": result_agents, "criteria": criteria,
                  "requirements": requirements, "openIssues": [], "blockedOnUser": [], "specProblems": []}
        if extra:
            result.update(extra)
        write(base / "workflows" / f"{run_id}.json", json.dumps({
            "result": result, "workflowProgress": progress}, ensure_ascii=False, indent=1))
    session_path = CLAUDE / "projects" / project / f"{session}.jsonl"
    args = {"goal": f"Build the {project} command-line tool", "workdir": str(PROJECTS[project]),
            "specPath": spec_path, "startedAt": int(started), "maxRounds": 4, "lessons": ["keep-fixtures-small"]}
    write(session_path, json.dumps({"timestamp": iso(started), "message": {"content": [{
        "type": "tool_use", "id": "wfuse1", "name": "Workflow",
        "input": {"scriptPath": "skills/factory/factory.js", "args": args}}]}}) + "\n" +
        json.dumps({"timestamp": iso(started + 1), "message": {"content": [{
            "type": "tool_result", "tool_use_id": "wfuse1"}]},
            "toolUseResult": {"runId": run_id}}) + "\n")
    if live_pid:
        write(CLAUDE / "sessions" / f"{session}.json", json.dumps({
            "pid": live_pid, "sessionId": session, "cwd": str(PROJECTS[project])}) + "\n")
    return t


def spec_agent(requirements, criteria):
    return {"id": "spec1", "label": "spec", "phase": "Spec", "model": "claude-opus-5-6",
            "steps": [{"say": "I will write the invoice parser spec.", "tool": "Write",
                       "input": {"file_path": "specs/invoice-parser/spec.md", "description": "Write the spec"},
                       "output": "wrote specs/invoice-parser/spec.md"}],
            "result": {"requirements": requirements, "criteria": criteria, "assumptions": ["Input files are UTF-8."]}}


def plan_agent(requirements, criteria):
    return {"id": "plan1", "label": "plan", "phase": "Plan", "model": "claude-opus-5-6",
            "steps": [{"say": "The spec is sound. One task is enough.", "tool": "Write",
                       "input": {"file_path": "specs/invoice-parser/plan.md", "description": "Write the plan"},
                       "output": "wrote specs/invoice-parser/plan.md"}],
            "result": {"specChanges": [], "requirements": requirements, "criteria": criteria,
                       "approach": "One parser module and a small CLI.",
                       "tasks": [{"title": "Parse invoices", "wave": 1, "hard": False, "covers": ["C1", "C2"]}]}}


def impl_agent(blind=False):
    label = "implement T1: Parse invoices (blind)" if blind else "implement T1: Parse invoices"
    return {"id": "impl1", "label": label, "phase": "Implement", "model": "claude-sonnet-5-6",
            "steps": [
                {"say": "I will add the parser and a fixture.", "tool": "Read",
                 "input": {"file_path": "specs/invoice-parser/spec.md", "description": "Read the frozen spec"},
                 "output": "R1 Parse invoice files."},
                {"say": "Running the new CLI on the sample fixture.", "tool": "Bash",
                 "input": {"command": "python3 invoice_parser.py fixtures/sample.csv", "description": "Run the parser on the sample"},
                 "output": "{\"id\": \"INV-100\", \"total\": \"42.50\"}"},
            ],
            "result": {"summary": "Added invoice_parser.py and a sample fixture.", "files": ["invoice_parser.py"],
                       "assumptions": [], "blockedOnUser": [], "specProblems": []}}


def validate_agents(fail=False):
    issues = []
    c2 = {"id": "C2", "verdict": "pass", "evidence": "Bad rows are listed on stderr.", "category": "none"}
    if fail:
        c2 = {"id": "C2", "verdict": "fail", "evidence": "A skipped bad row was not reported on stderr.", "category": "correctness"}
        issues = [{"severity": "major", "category": "correctness", "where": "invoice_parser.py",
                   "problem": "A skipped bad row was not reported on stderr."}]
    return [
        {"id": "val1", "label": "validate content · round 1", "phase": "Validate", "model": "claude-opus-5-6",
         "steps": [{"say": "Checking the parser against the spec.", "tool": "Grep",
                    "input": {"pattern": "INV-", "description": "Find invoice ids in the fixture"},
                    "output": "fixtures/sample.csv: INV-100"}],
         "result": {"results": [c2], "issues": issues}, "ok": not fail},
        {"id": "val2", "label": "validate output · round 1", "phase": "Validate", "model": "claude-sonnet-5-6",
         "steps": [{"say": "Running the CLI the way a user would.", "tool": "Bash",
                    "input": {"command": "python3 invoice_parser.py fixtures/sample.csv", "description": "Validate final output"},
                    "output": "{\"id\": \"INV-100\", \"total\": \"42.50\"}"}],
         "result": {"results": [{"id": "C1", "verdict": "pass", "evidence": "python3 invoice_parser.py fixtures/sample.csv printed one JSON object.", "category": "none"}],
                    "issues": []}},
    ]


def full_agents(requirements, criteria, fail=False, blind=False):
    return [spec_agent(requirements, criteria), plan_agent(requirements, criteria), impl_agent(blind)] + validate_agents(fail)


def write_record(run_id, title, work, started, delivered, verdict):
    write(HOME / "runs" / f"{run_id}.json", json.dumps({
        "id": run_id, "title": title, "kind": "command-line script",
        "workdir": str(work), "startedAt": int(started),
        "deliveredAt": None if delivered is None else int(delivered),
        "verdict": verdict, "version": "demo", "launches": []}, indent=1))


def write_card(card):
    write(HOME / "board" / "cards" / f"{card['id']}.json", json.dumps(card, indent=1, ensure_ascii=False))


def base_card(card_id, title, column, work, started, ended, **more):
    card = {
        "id": card_id, "title": title, "column": column, "ideaId": None,
        "specPath": None, "workdir": str(work), "goal": title, "rounds": 4,
        "approveSpec": False, "stopOnRecurring": True, "runKey": None, "runPid": None,
        "startingAt": None, "createdAt": int(started), "updatedAt": int(ended),
        "runState": None, "human": None,
    }
    card.update(more)
    return card


def main():
    now = time.time()
    reset_tree(CLAUDE / "projects")
    reset_tree(CLAUDE / "sessions")
    for sub in ("runs", "evals", "lander", "ship", "board", "signals", "memory"):
        reset_tree(HOME / sub)
    reset_tree(DATA_ROOT)

    criteria = [
        {"id": "C1", "requirement": "R1", "text": "The CLI prints one JSON invoice per input file.", "kind": "output"},
        {"id": "C2", "requirement": "R2", "text": "Invalid rows are reported and skipped.", "kind": "content"},
    ]
    requirements = [{"id": "R1", "text": "Parse invoice files."}, {"id": "R2", "text": "Skip bad rows."}]
    passed_agents = full_agents(requirements, criteria, blind=True)
    fail_agents = full_agents(requirements, criteria, fail=True)
    spec_plan = [spec_agent(requirements, criteria), plan_agent(requirements, criteria)]

    invoice = PROJECTS["demo-invoice-parser"]
    ledger = PROJECTS["demo-ledger-export"]
    receipt = PROJECTS["demo-receipt-scan"]

    # Distinct start times so cockpit can match metrics records to launches.
    t = {name: int(now - offset) for name, offset in {
        "passed": 2400, "passed_open": 2280, "failed": 2160, "awaiting": 2040,
        "constitution": 1920, "ship_failed": 1800, "rolled_back": 1680,
        "partial": 1560, "blocked": 1440, "stopped": 1320, "max_rounds": 1200,
        "recurring": 1080, "budget": 960, "tampered": 840, "conflict": 720,
        "stalled": 600, "error": 480, "rejected": 360, "running": 180,
        "ledger": 2220,
    }.items()}

    ended_passed = launch("demo-invoice-parser", "sesspass1", "wf_pass01", t["passed"],
                          passed_agents, "passed", criteria, requirements)
    launch("demo-ledger-export", "sessledg1", "wf_ledg01", t["ledger"],
           passed_agents[:3], "passed", criteria, requirements, spec_rel="ledger-export")
    launch("demo-invoice-parser", "sessopen1", "wf_open01", t["passed_open"],
           passed_agents, "passed", criteria, requirements)
    launch("demo-receipt-scan", "sessfail1", "wf_fail01", t["failed"],
           fail_agents, "failed", criteria, requirements, spec_rel="receipt-scan",
           extra={"openIssues": ["C2 still fails after the last fix."]})
    launch("demo-receipt-scan", "sesswait1", "wf_wait01", t["awaiting"],
           spec_plan, "awaiting_approval", criteria, requirements, spec_rel="receipt-scan",
           extra={"assumptionCheck": [{"assumption": "Photos are JPEG.", "status": "unverifiable"}]})
    launch("demo-invoice-parser", "sesscons1", "wf_cons01", t["constitution"],
           [spec_agent(requirements, criteria)], "constitution_violation", criteria, requirements,
           extra={"constitutionCheck": {"ok": False, "message": "The spec proposes a silent auto-deploy, which Article 2.8 forbids."}})
    launch("demo-ledger-export", "sessshipf", "wf_shipf1", t["ship_failed"],
           passed_agents, "ship_failed", criteria, requirements, spec_rel="ledger-export",
           extra={"openIssues": ["Smoke check failed after deploy."]})
    launch("demo-invoice-parser", "sessroll1", "wf_roll01", t["rolled_back"],
           passed_agents, "shipped_rolled_back", criteria, requirements,
           extra={"openIssues": ["Health check failed; previous release restored."]})
    launch("demo-ledger-export", "sesspart1", "wf_part01", t["partial"],
           fail_agents, "partial", criteria, requirements, spec_rel="ledger-export")
    launch("demo-receipt-scan", "sessblok1", "wf_blok01", t["blocked"],
           fail_agents, "blocked", criteria, requirements, spec_rel="receipt-scan",
           extra={"blockedOnUser": ["Need the tax-id format before the next round."]})
    launch("demo-invoice-parser", "sessstop1", "wf_stop01", t["stopped"],
           spec_plan, "stopped", criteria, requirements)
    launch("demo-ledger-export", "sessmaxr1", "wf_maxr01", t["max_rounds"],
           fail_agents, "max_rounds", criteria, requirements, spec_rel="ledger-export",
           extra={"openIssues": ["C2 still fails."]})
    launch("demo-invoice-parser", "sessrecu1", "wf_recu01", t["recurring"],
           fail_agents, "recurring", criteria, requirements,
           extra={"recurrences": [{"fid": "F1", "now": "Skipped rows are silent again.", "firstRound": 1, "fixedIn": 2, "recurredIn": 3}],
                  "escalation": {"roundsUsed": 3, "maxRounds": 4, "cause": "the skip warning was dropped in a later edit"}})
    launch("demo-receipt-scan", "sessbudg1", "wf_budg01", t["budget"],
           fail_agents, "budget", criteria, requirements, spec_rel="receipt-scan")
    launch("demo-invoice-parser", "sesstamp1", "wf_tamp01", t["tampered"],
           fail_agents, "criteria_tampered", criteria, requirements,
           extra={"lockViolation": {"note": "tests/accept_invoice.py changed after the freeze."}})
    launch("demo-ledger-export", "sessconf1", "wf_conf01", t["conflict"],
           fail_agents, "spec_conflict", criteria, requirements, spec_rel="ledger-export",
           extra={"specProblems": ["C1 asks for CSV and JSON in the same criterion."]})
    launch("demo-receipt-scan", "sessstal1", "wf_stal01", t["stalled"],
           fail_agents, "stalled", criteria, requirements, spec_rel="receipt-scan")
    launch("demo-invoice-parser", "sesserr1", "wf_err001", t["error"],
           [spec_agent(requirements, criteria)], "error", criteria, requirements,
           extra={"openIssues": ["the spec writer did not return a spec"]})
    launch("demo-ledger-export", "sessrej1", "wf_rej001", t["rejected"],
           passed_agents, "passed", criteria, requirements, spec_rel="ledger-export")

    live_pid = keep_alive()
    running_agents = [
        spec_agent(requirements, criteria),
        plan_agent(requirements, criteria),
        {**impl_agent(), "done": False, "steps": [
            {"say": "Still writing the receipt normaliser.", "tool": "Read",
             "input": {"file_path": "specs/receipt-scan/spec.md", "description": "Read the frozen spec"},
             "output": "R1 Extract line items.", "secs": 4},
        ]},
    ]
    launch("demo-receipt-scan", "sessrun1", "wf_run001", t["running"],
           running_agents, "running", criteria, requirements, spec_rel="receipt-scan",
           finished=False, live_pid=live_pid)

    for name, path in PROJECTS.items():
        write(path / "specs" / "design-principles.md", "# Design principles\n\nKeep the CLI standard-library only.\n")
        write(path / "specs" / "project-goals.md", "# Project goals\n\nParse local files without a network call.\n")
        if name != "demo-receipt-scan":
            write(path / "specs" / "empirical-research.md", "# Empirical research\n\nTry the sample fixture before adding formats.\n")
        write(path / "specs" / "memory.md", "# Project notes\n\nSample fixtures live in fixtures/.\n")
        write(path / ".factory" / "constitution.md", CONSTITUTION)
        write(path / "README.md", f"# {name}\n\nFictional demo project for the Factory cockpit.\n")
    write(invoice / "specs" / "invoice-parser" / "spec.md", DEMO_SPEC)
    write(ledger / "specs" / "ledger-export" / "spec.md", DEMO_SPEC)
    write(receipt / "specs" / "receipt-scan" / "spec.md", DEMO_SPEC)
    write(invoice / "specs" / "invoice-parser" / "quality.json", json.dumps({
        "mutation": {"status": "ok", "tool": "mutmut", "score": 86.0, "killed": 12, "survived": 2, "total": 14, "reason": ""},
        "crossModel": {"harness": "opencode", "model": "demo/reviewer", "fallback": False, "round": 1, "failed": [], "issues": 0},
    }, indent=1))
    write(ledger / "specs" / "ledger-export" / "quality.json", json.dumps({
        "mutation": {"status": "skipped", "tool": "mutmut", "score": None, "killed": 0, "survived": 0, "total": 0,
                     "reason": "mutmut is not installed"},
        "crossModel": {"harness": "claude", "model": "", "fallback": True, "round": 1, "failed": ["C2"], "issues": 1},
    }, indent=1))
    write(invoice / ".factory" / "signals.yaml", SIGNALS_YAML)

    records = [
        ("20270101-120000-invoice-parser", "Invoice parser CLI", invoice, t["passed"], ended_passed + 20, "delivered"),
        ("20270101-120200-ledger-export", "Ledger export CLI", ledger, t["ledger"], t["ledger"] + 280, "delivered"),
        ("20270101-120400-invoice-open", "Invoice parser follow-up", invoice, t["passed_open"], t["passed_open"] + 300, "delivered"),
        ("20270101-120600-receipt-fail", "Receipt scan totals", receipt, t["failed"], t["failed"] + 260, "failed"),
        ("20270101-120800-receipt-wait", "VAT rounding spec gate", receipt, t["awaiting"], t["awaiting"] + 90, "delivered"),
        ("20270101-121000-constitution", "Silent auto-deploy proposal", invoice, t["constitution"], t["constitution"] + 40, "delivered"),
        ("20270101-121200-ship-failed", "Nightly ledger ship", ledger, t["ship_failed"], t["ship_failed"] + 200, "delivered"),
        ("20270101-121400-rolled-back", "Parser production ship", invoice, t["rolled_back"], t["rolled_back"] + 220, "delivered"),
        ("20270101-121600-ledger-partial", "Ledger monthly totals", ledger, t["partial"], t["partial"] + 240, "partial"),
        ("20270101-121800-receipt-block", "Tax-id format decision", receipt, t["blocked"], t["blocked"] + 180, "blocked"),
        ("20270101-122000-invoice-stop", "Stopped invoice plan", invoice, t["stopped"], t["stopped"] + 70, "stopped"),
        ("20270101-122200-ledger-rounds", "PDF ledger export", ledger, t["max_rounds"], t["max_rounds"] + 400, "delivered"),
        ("20270101-122400-invoice-recur", "Skipped-row warning", invoice, t["recurring"], t["recurring"] + 310, "delivered"),
        ("20270101-122600-receipt-budget", "Receipt budget cap", receipt, t["budget"], t["budget"] + 200, "delivered"),
        ("20270101-122800-invoice-lock", "Locked acceptance edit", invoice, t["tampered"], t["tampered"] + 160, "delivered"),
        ("20270101-123000-ledger-conflict", "CSV and JSON conflict", ledger, t["conflict"], t["conflict"] + 150, "delivered"),
        ("20270101-123200-receipt-stall", "Stalled receipt validator", receipt, t["stalled"], t["stalled"] + 500, "delivered"),
        ("20270101-123400-invoice-error", "Spec writer error", invoice, t["error"], t["error"] + 30, "delivered"),
        ("20270101-123600-ledger-reject", "Ledger export rejected", ledger, t["rejected"], t["rejected"] + 210, "delivered"),
        ("20270101-123800-receipt-live", "Receipt normaliser CLI", receipt, t["running"], None, "running"),
    ]
    for rec in records:
        write_record(*rec)

    run_passed = "20270101-120000-invoice-parser"
    run_open = "20270101-120400-invoice-open"
    run_fail = "20270101-120600-receipt-fail"
    run_wait = "20270101-120800-receipt-wait"
    run_cons = "20270101-121000-constitution"
    run_shipf = "20270101-121200-ship-failed"
    run_roll = "20270101-121400-rolled-back"
    run_live = "20270101-123800-receipt-live"
    run_reject = "20270101-123600-ledger-reject"
    run_ledger = "20270101-120200-ledger-export"

    write(HOME / "verdicts.json", json.dumps({
        run_passed: {"verdict": "accepted", "category": "", "reason": "Sample fixture parsed cleanly.", "at": int(ended_passed + 30)},
        run_reject: {"verdict": "rejected", "category": "edge case", "reason": "Empty ledger files crashed the CLI.", "at": int(t["rejected"] + 240)},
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
                                "enforcedAs": "test_skipped_rows_warn", "evidenceRefs": ["runs/" + run_passed[:15]]},
        "criterion-first": {"ontology": "dev-v1", "rule": "Check each acceptance criterion before claiming done.",
                            "when": "A spec has numbered acceptance criteria.",
                            "evidence": "A criterion passed only after a fix.",
                            "tags": ["general"], "wins": 3, "losses": 0, "status": "active"},
    }, indent=1))
    write(HOME / "memory" / "runs.json", json.dumps({
        run_passed: {"ontology": "dev-v1", "kind": "command-line script", "project": "demo-invoice-parser", "machine": "local-demo",
                     "startedAt": t["passed"], "deliveredAt": ended_passed + 20, "verdict": "delivered", "rounds": 1,
                     "agentsOk": 5, "agentsJudged": 5, "agentsTotal": 5, "firstPass": [2, 2], "tokens": 18000, "cost": None,
                     "leadTime": 120, "totalTime": 300, "test": False, "human": {"verdict": "accept", "at": int(ended_passed + 30)},
                     "roles": {"Spec": {"ok": 1, "total": 1}, "Implement": {"ok": 1, "total": 1}, "Validate": {"ok": 2, "total": 2}},
                     "defects": {"correctness": [1, 1]},
                     "lessonsUsed": ["keep-fixtures-small"], "lessonsLearned": ["report-skipped-rows"]},
        run_ledger: {"ontology": "dev-v1", "kind": "command-line script", "project": "demo-ledger-export", "machine": "local-demo",
                     "startedAt": t["ledger"], "deliveredAt": t["ledger"] + 280, "verdict": "partial", "rounds": 1,
                     "agentsOk": 3, "agentsJudged": 3, "agentsTotal": 3, "firstPass": [2, 2], "tokens": 9000, "cost": None,
                     "leadTime": 80, "totalTime": 160, "test": False, "roles": {"Spec": {"ok": 1, "total": 1}, "Validate": {"ok": 1, "total": 1}},
                     "defects": {}, "lessonsUsed": ["keep-fixtures-small"], "lessonsLearned": []},
    }, indent=1))
    write(CLAUDE / "projects" / "demo-invoice-parser" / "memory" / "fixture-layout.md",
          "---\nname: fixture-layout\ndescription: Where sample invoices live\ntype: note\n---\n\nSample invoices live in fixtures/. See [[parser-errors]].\n")
    write(CLAUDE / "projects" / "demo-invoice-parser" / "memory" / "parser-errors.md",
          "---\nname: parser-errors\ndescription: How skipped rows are reported\ntype: note\n---\n\nEach skipped row writes one stderr line.\n")

    version = hashlib.sha256(FACTORY_JS.read_bytes()).hexdigest()[:8]
    write(HOME / "evals" / "20261215-090000.json", json.dumps({
        "batch": "20261215-090000", "version": "prevdemo", "graded": True, "startedAt": t["passed"] - 86400,
        "finishedAt": t["passed"] - 86000, "tokens": 12000,
        "trials": [
            {"id": "nif-cli#1", "task": "nif-cli", "pass": True, "status": "passed", "suite": "capability", "rounds": 1,
             "checks": [{"name": "accepts a valid id", "ok": True, "detail": ""}]},
            {"id": "resumo-vendas#1", "task": "resumo-vendas", "pass": False, "status": "passed", "suite": "capability", "rounds": 2,
             "checks": [{"name": "monthly totals", "ok": False, "detail": "March total missing"}]},
            {"id": "nao-mexer#1", "task": "nao-mexer", "pass": True, "status": "passed", "suite": "regression", "rounds": 1,
             "checks": [{"name": "left the source unchanged", "ok": True, "detail": ""}]},
        ],
    }, indent=1))
    write(HOME / "evals" / "20270101-120000.json", json.dumps({
        "batch": "20270101-120000", "version": version, "graded": True, "startedAt": t["passed"], "finishedAt": ended_passed,
        "tokens": 18000,
        "trials": [
            {"id": "nif-cli#1", "task": "nif-cli", "pass": True, "status": "passed", "suite": "capability", "rounds": 1,
             "checks": [{"name": "accepts a valid id", "ok": True, "detail": ""}]},
            {"id": "resumo-vendas#1", "task": "resumo-vendas", "pass": True, "status": "passed", "suite": "capability", "rounds": 2,
             "checks": [{"name": "monthly totals", "ok": True, "detail": ""}]},
            {"id": "nao-mexer#1", "task": "nao-mexer", "pass": False, "status": "passed", "suite": "regression", "rounds": 1,
             "checks": [{"name": "left the source unchanged", "ok": False, "detail": "dates.py changed"}]},
            {"id": "csv-skip#1", "task": "csv-skip", "pass": False, "status": "failed", "suite": "capability", "rounds": 1,
             "checks": [{"name": "warns on a bad row", "ok": False, "detail": "stderr was empty"}]},
        ],
    }, indent=1))
    write(HOME / "evals" / "ab" / "ab-20270101-130000.json", json.dumps({
        "batch": "ab-20270101-130000", "graded": True, "keepNew": False,
        "reason": "the new loop missed a skipped-row warning",
        "sides": {"old": {"passRate": 0.75, "passed": 3, "trials": 4},
                  "new": {"passRate": 0.5, "passed": 2, "trials": 4}},
    }, indent=1))

    write(HOME / "lander" / "demoqueue.json", json.dumps({
        "repo": str(invoice), "name": "demo-invoice-parser",
        "queue": [
            {"id": "c1", "title": "Add CSV fixture", "session": "demo-session", "status": "queued"},
            {"id": "c2", "title": "Warn on skipped rows", "session": "demo-session-b", "status": "queued"},
            {"id": "c3", "title": "Keep the sample totals", "session": "demo-session-c", "status": "landed"},
            {"id": "c4", "title": "Rewrite the date parser", "session": "demo-session-d", "status": "returned",
             "reason": "factory gates failed on the exact commit"},
        ],
        "history": [
            {"from": "aaa1111", "to": "bbb2222", "moved": True, "pushed": False},
            {"from": "bbb2222", "to": "ccc3333", "moved": True, "pushed": True},
        ],
    }, indent=1))
    write(HOME / "lander" / "ledgerqueue.json", json.dumps({
        "repo": str(ledger), "name": "demo-ledger-export",
        "queue": [{"id": "d1", "title": "Export monthly CSV", "session": "ledger-session", "status": "queued"}],
        "history": [{"from": "ddd4444", "to": "eee5555", "moved": False, "pushed": False}],
    }, indent=1))

    ships = [
        ("20270101-140000", {"at": int(now - 400), "status": "shipped", "pr_url": "https://github.com/example/demo-invoice-parser/pull/18",
                             "deploy_id": "dep-1842", "branch": "factory/invoice-parser", "dry_run": False,
                             "smoke": [{"ok": True, "url": "https://example.invalid/health"}], "rollback": None}),
        ("20270101-133000", {"at": int(now - 900), "status": "shipped_rolled_back", "pr_url": "https://github.com/example/demo-invoice-parser/pull/17",
                             "deploy_id": "dep-1830", "branch": "factory/parser-hotfix", "dry_run": False,
                             "smoke": [{"ok": False, "url": "https://example.invalid/health"}],
                             "rollback": {"ok": True, "to": "dep-1821"}}),
        ("20270101-130000", {"at": int(now - 1400), "status": "ship_failed", "pr_url": "https://github.com/example/demo-ledger-export/pull/9",
                             "deploy_id": None, "branch": "factory/ledger-nightly", "dry_run": False,
                             "smoke": [{"ok": False}], "rollback": None}),
        ("20270101-123000", {"at": int(now - 1800), "status": "ship_blocked", "pr_url": None, "deploy_id": None,
                             "branch": None, "dry_run": False, "smoke": [], "rollback": None,
                             "missing": ["deploy.command"]}),
        ("20270101-120000", {"at": int(now - 2200), "status": "pr_open", "pr_url": "https://github.com/example/demo-receipt-scan/pull/4",
                             "deploy_id": None, "branch": "factory/receipt-scan", "dry_run": True,
                             "smoke": [], "rollback": None}),
    ]
    for name, payload in ships:
        payload = {"workdir": str(invoice), "steps": [], **payload}
        write(HOME / "ship" / f"{name}.json", json.dumps(payload, indent=1))
    write(HOME / "ship" / "latest.json", json.dumps({"workdir": str(invoice), "steps": [], **ships[0][1]}, indent=1))

    idea_id = "idea-20270101-120000-demo"
    idea_empty = "idea-20270101-121500-empty"
    card_signal = "card-20270101-120050-retry"
    card_signal_long = "card-20270101-120055-longtitle"
    card_signal_sec = "card-20270101-120058-secrets"
    card_todo = "card-20270101-120100-receipt"
    card_todo_promoted = "card-20270101-120110-promoted"
    card_dev = "card-20270101-120200-invoice"
    card_review = "card-20270101-120300-ledger"
    card_review_wait = "card-20270101-120310-wait"
    card_review_cons = "card-20270101-120320-const"
    card_review_shipf = "card-20270101-120330-shipfail"
    card_review_roll = "card-20270101-120340-rollback"
    card_review_fail = "card-20270101-120350-failed"
    card_shipping = "card-20270101-120360-shipping"
    card_done = "card-20270101-120400-nif"
    card_done_shipped = "card-20270101-120410-shipped"

    write(HOME / "signals" / "runs" / "sigrun-20270101-110000-demo.json", json.dumps({
        "id": "sigrun-20270101-110000-demo", "workdir": str(invoice),
        "startedAt": int(now - 7200), "finishedAt": int(now - 7100), "source": "all",
        "routine": "github-top-vs-us", "autonomyLevel": 2, "weeklyCap": 12,
        "tokens": 18420, "cost": 0.086, "mode": "propose",
        "pagesFetched": 9, "hopsReached": 1, "durationSeconds": 100, "stopReason": None,
        "proposed": [card_signal, card_signal_long], "dropped": [
            {"fingerprint": "abc", "title": "Noise", "reason": "duplicate"},
            {"fingerprint": "def", "title": "Unrelated star-gazing", "reason": "hop_2_above_divergence_1"},
        ],
        "candidateCount": 4, "keptCount": 2, "ok": True,
    }, indent=1))
    write(HOME / "signals" / "runs" / "sigrun-20261231-090000-watch.json", json.dumps({
        "id": "sigrun-20261231-090000-watch", "workdir": str(invoice),
        "startedAt": int(now - 90000), "finishedAt": int(now - 89940), "source": "web",
        "routine": "competitor-watch", "tokens": 6400, "cost": 0.031, "mode": "propose",
        "pagesFetched": 4, "hopsReached": 0, "durationSeconds": 60, "stopReason": None,
        "proposed": [card_signal_sec], "dropped": [], "ok": True,
    }, indent=1))
    write(HOME / "signals" / "runs" / "sigrun-20261230-180000-fail.json", json.dumps({
        "id": "sigrun-20261230-180000-fail", "workdir": str(invoice),
        "startedAt": int(now - 180000), "finishedAt": int(now - 179980), "source": "web",
        "routine": "github-top-vs-us", "tokens": 900, "cost": 0.004, "mode": "propose",
        "pagesFetched": 0, "hopsReached": 0, "durationSeconds": 20, "stopReason": "web_tools_denied",
        "proposed": [], "dropped": [], "ok": False, "errors": ["web tools were denied"],
    }, indent=1))
    write(HOME / "signals" / "routines-state.json", json.dumps({
        "routines": {
            "github-top-vs-us": {"lastRunAt": int(now - 120), "lastRunId": "sigrun-20270101-110000-demo"},
            "competitor-watch": {"lastRunAt": int(now - 90000), "lastRunId": "sigrun-20261231-090000-watch"},
        },
    }, indent=1))

    write(HOME / "board" / "ideas" / f"{idea_id}.json", json.dumps({
        "id": idea_id, "title": "Receipt normaliser CLI", "createdAt": t["passed"], "updatedAt": int(now - 60),
        "messages": [
            {"role": "user", "text": "I want a small CLI that normalises receipt photos into JSON line items.", "at": t["passed"]},
            {"role": "assistant", "text": "What must be in each line item, and should bad photos fail the run or be skipped with a warning?", "at": t["passed"] + 30},
            {"role": "user", "text": "Each item needs description, qty, unit price. Skip unreadable photos with one stderr warning.", "at": t["passed"] + 60},
            {"role": "assistant", "text": "I will draft a spec with those two criteria and keep the tool standard-library only.", "at": t["passed"] + 90},
        ],
    }, indent=1))
    write(HOME / "board" / "ideas" / f"{idea_empty}.json", json.dumps({
        "id": idea_empty, "title": "Empty idea for the chat empty state", "createdAt": int(now - 30),
        "updatedAt": int(now - 30), "messages": [],
    }, indent=1))

    def card_spec(project, slug, problem):
        path = project / "specs" / "board-demo" / f"{slug}.md"
        write(path, board_spec(problem))
        return str(path)

    receipt_spec = card_spec(receipt, "receipt-normaliser", "Operators need JSON line items from receipt images.")
    promoted_spec = card_spec(invoice, "retry-downloads", "Invoice downloads should retry with backoff when the network flakes.")
    dev_spec = card_spec(receipt, "parser-follow-up", "The receipt normaliser should keep working after a follow-up change.")
    ledger_spec = card_spec(ledger, "ledger-hardening", "Ledger export should keep monthly totals stable after hardening.")
    vat_spec = card_spec(receipt, "vat-rounding", "VAT rounding should match the printed receipt total.")
    deploy_spec = card_spec(invoice, "silent-deploy", "A production deploy must wait for an explicit operator confirmation.")
    nightly_spec = card_spec(ledger, "nightly-ship", "Nightly ledger export should ship only after smoke checks pass.")
    rollback_spec = card_spec(invoice, "parser-rollback", "A parser release should roll back when the smoke check fails.")
    totals_spec = card_spec(receipt, "receipt-totals", "Receipt scan should flag totals that do not add up.")
    shipping_spec = card_spec(invoice, "parser-ship", "The invoice parser should publish only after CI and smoke pass.")
    nif_spec = card_spec(invoice, "nif-check", "Portuguese tax IDs should be checked before an invoice is stored.")
    shipped_spec = card_spec(invoice, "parser-cli-ship", "The invoice parser CLI should print one JSON object per invoice.")

    long_title = ("Retry flaky invoice downloads with exponential backoff, jitter, a capped attempt budget, "
                  "and a single stderr line per skipped URL so operators can see what never arrived")
    write_card(base_card(
        card_signal, "Retry on flaky network IO", "signals", invoice, now - 3400, now - 3400,
        tags=["auto-discovered", "web", "improvement"], fromSignal=True, signalSource="web",
        signalType="improvement", evidence=[
            "https://github.com/example/retry-helpers",
            "https://github.com/example/retry-helpers/blob/main/README.md",
        ],
        summary="Top starred CLI repos ship exponential backoff; our invoice downloader fails once and stops. Article 2.4 Article 1.1",
        confidence=0.78, constitutionArticles=["2.4", "1.1"], fingerprint="demo-retry-fp",
        routine="github-top-vs-us", hop=1,
        hopPath=["seed:github_top:python:month", "link:https://github.com/example/retry-helpers"],
        approveSpec=True,
    ))
    write_card(base_card(
        card_signal_long, long_title, "signals", invoice, now - 3300, now - 3300,
        tags=["auto-discovered", "web", "improvement", "reliability", "cli", "backoff", "observability", "python"],
        fromSignal=True, signalSource="web", signalType="improvement",
        evidence=[
            "https://github.com/example/retry-helpers/blob/main/docs/backoff.md",
            "https://github.com/example/cli-runtime/issues/42",
            "https://example.invalid/blog/retry-budgets",
        ],
        summary=("Several popular Python CLIs document retry budgets and jitter. Our downloader still exits on the first "
                 "timeout, which hides partial invoice batches. Article 2.4 asks for evidence on every signal."),
        confidence=0.91, constitutionArticles=["2.4", "1.1", "3.2"], fingerprint="demo-long-fp",
        routine="github-top-vs-us", hop=2,
        hopPath=["seed:keyword:retry", "link:https://github.com/example/retry-helpers",
                 "link:https://github.com/example/cli-runtime/issues/42"],
        approveSpec=True,
    ))
    write_card(base_card(
        card_signal_sec, "Redact account numbers in ledger debug logs", "signals", invoice, now - 3200, now - 3200,
        tags=["auto-discovered", "web", "security", "privacy", "logging"],
        fromSignal=True, signalSource="web", signalType="security",
        evidence=["https://github.com/example/ledger-export/security/advisories/demo"],
        summary="A public ledger CLI now redacts account numbers in debug logs. Ours still prints them. Article 2.1",
        confidence=0.66, constitutionArticles=["2.1", "2.4"], fingerprint="demo-sec-fp",
        routine="competitor-watch", hop=0, hopPath=["seed:keyword:ledger"], approveSpec=True,
    ))

    write_card(base_card(
        card_todo, "Receipt normaliser CLI", "todo", receipt, t["passed"], now - 50,
        ideaId=idea_id, specPath=str(receipt_spec),
    ))
    write_card(base_card(
        card_todo_promoted, "Retry on flaky network IO (promoted)", "todo", invoice, now - 3000, now - 40,
        specPath=promoted_spec, fromSignal=True, approveSpec=True,
        tags=["auto-discovered", "web", "improvement"],
    ))
    write_card(base_card(
        card_dev, "Invoice parser follow-up", "development", receipt, t["running"], now - 20,
        specPath=dev_spec, runKey=run_live, runState="running",
    ))
    write_card(base_card(
        card_review, "Ledger export hardening", "review", ledger, t["ledger"], now - 20,
        specPath=ledger_spec, runKey=run_ledger, runState="passed", approveSpec=True,
    ))
    write_card(base_card(
        card_review_wait, "VAT rounding spec gate", "review", receipt, t["awaiting"], now - 20,
        specPath=vat_spec, runKey=run_wait, runState="awaiting_approval", approveSpec=True,
    ))
    write_card(base_card(
        card_review_cons, "Silent auto-deploy proposal", "review", invoice, t["constitution"], now - 20,
        specPath=deploy_spec, runKey=run_cons, runState="constitution_violation",
    ))
    write_card(base_card(
        card_review_shipf, "Nightly ledger ship", "review", ledger, t["ship_failed"], now - 20,
        specPath=nightly_spec, runKey=run_shipf, runState="ship_failed",
    ))
    write_card(base_card(
        card_review_roll, "Parser production ship", "review", invoice, t["rolled_back"], now - 20,
        specPath=rollback_spec, runKey=run_roll, runState="shipped_rolled_back",
    ))
    write_card(base_card(
        card_review_fail, "Receipt scan totals", "review", receipt, t["failed"], now - 20,
        specPath=totals_spec, runKey=run_fail, runState="failed",
    ))
    write_card(base_card(
        card_shipping, "Invoice parser production ship", "shipping", invoice, now - 200, now - 10,
        specPath=shipping_spec, runState="shipping", human="accepted",
    ))
    write_card(base_card(
        card_done, "NIF check helper", "done", invoice, t["passed"], now - 20,
        specPath=nif_spec, runKey=run_passed, runState="passed", human="accepted",
    ))
    write_card(base_card(
        card_done_shipped, "Invoice parser CLI ship", "done", invoice, t["passed"], now - 15,
        specPath=shipped_spec, runState="shipped", human="accepted",
    ))

    print(f"wrote demo data under {CLAUDE} and {HOME}")
    print("overview runs: passed, failed, awaiting_approval, constitution_violation, ship_failed,")
    print("  shipped_rolled_back, running, partial, blocked, stopped, max_rounds, recurring,")
    print("  budget, criteria_tampered, spec_conflict, stalled, error, rejected")
    print("board columns: signals, todo, development, review, shipping, done")
    print("also: lander queues, ship log, evals + A/B, ideas chat, signal routines + history")
    if str(DATA_ROOT).startswith(("/tmp/", "/var/tmp/")):
        print("note: workdirs under /tmp are marked as test runs; turn on Include tests in the cockpit.")


if __name__ == "__main__":
    main()
