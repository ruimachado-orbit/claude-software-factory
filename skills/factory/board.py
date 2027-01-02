#!/usr/bin/env python3
"""Local planning board for the factory cockpit.

Ideas (chat + history), confirmed specs as kanban cards, and run starts when a
card moves to Development. Everything lives under FACTORY_HOME/board. No
external services.
"""
import json, os, pathlib, re, secrets, shutil, subprocess, threading, time, urllib.error, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
CLAUDE = pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude")
HOME = pathlib.Path(os.environ.get("FACTORY_HOME") or CLAUDE / "factory")
BOARD = HOME / "board"
IDEAS = BOARD / "ideas"
CARDS = BOARD / "cards"
LOCK = threading.Lock()

COLUMNS = ("signals", "todo", "development", "review", "shipping", "done")
COLUMN_LABELS = {
    "signals": "Signals",
    "todo": "To do",
    "development": "Development",
    "review": "Review",
    "shipping": "Shipping",
    "done": "Done",
}
# Run states that mean a person must look: approval gate, escalation, delivery wait, failures.
REVIEW_STATES = frozenset({
    "spec_approval", "awaiting_approval", "recurring", "blocked", "spec_conflict",
    "passed", "partial", "failed", "error", "stalled", "max_rounds", "budget", "stopped",
    "criteria_tampered", "constitution_violation",
    "ship_failed", "ship_blocked", "ship_forbidden", "shipped_rolled_back",
})
SHIPPING_STATES = frozenset({"shipping", "ship_pending"})
SHIPPED_STATES = frozenset({"shipped"})
START_COOLDOWN = 90  # seconds; refuse a second start while the first is still spinning up


def now():
    return int(time.time())


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def read_json(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def slugify(text, fallback="item"):
    plain = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40].strip("-")
    return plain or fallback


def new_id(prefix):
    return f"{prefix}-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}"


def idea_path(idea_id):
    if not re.fullmatch(r"idea-[\w-]{1,80}", idea_id or ""):
        raise ValueError("invalid idea id")
    return IDEAS / f"{idea_id}.json"


def card_path(card_id):
    if not re.fullmatch(r"card-[\w-]{1,80}", card_id or ""):
        raise ValueError("invalid card id")
    return CARDS / f"{card_id}.json"


def list_ideas():
    IDEAS.mkdir(parents=True, exist_ok=True)
    out = []
    for f in sorted(IDEAS.glob("idea-*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        d = read_json(f)
        if not isinstance(d, dict):
            continue
        out.append({
            "id": d["id"], "title": d.get("title") or "Untitled idea",
            "updatedAt": d.get("updatedAt"), "createdAt": d.get("createdAt"),
            "messages": len(d.get("messages") or []),
        })
    return out


def get_idea(idea_id):
    d = read_json(idea_path(idea_id))
    if not isinstance(d, dict):
        raise KeyError("idea not found")
    return d


def create_idea(title=""):
    title = str(title or "").strip()[:120] or "New idea"
    idea = {
        "id": new_id("idea"),
        "title": title,
        "createdAt": now(),
        "updatedAt": now(),
        "messages": [],
    }
    write_json(idea_path(idea["id"]), idea)
    return idea


def save_idea(idea):
    idea["updatedAt"] = now()
    write_json(idea_path(idea["id"]), idea)
    return idea


def list_cards():
    CARDS.mkdir(parents=True, exist_ok=True)
    out = []
    for f in sorted(CARDS.glob("card-*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        d = read_json(f)
        if isinstance(d, dict) and d.get("id"):
            out.append(d)
    return out


def get_card(card_id):
    d = read_json(card_path(card_id))
    if not isinstance(d, dict):
        raise KeyError("card not found")
    return d


def save_card(card):
    card["updatedAt"] = now()
    write_json(card_path(card["id"]), card)
    return card


def find_claude():
    """Prefer an installed Claude Code binary; do not invent a path."""
    named = (os.environ.get("FACTORY_CLAUDE_BIN") or "").strip()
    if named and pathlib.Path(named).is_file() and os.access(named, os.X_OK):
        return named
    which = shutil.which("claude")
    if which:
        return which
    return None


def _int_usage(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def usage_breakdown(usage):
    """Split Anthropic/Claude Code usage into input, output, and cache buckets.

    ``spend`` excludes ``cache_read`` so token budgets are not inflated by cache hits.
    ``total`` includes cache reads for transparency only.
    """
    empty = {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0, "spend": 0, "total": 0}
    if not isinstance(usage, dict):
        return dict(empty)
    inp = _int_usage(usage.get("input_tokens"))
    out = _int_usage(usage.get("output_tokens"))
    cache_read = _int_usage(usage.get("cache_read_input_tokens"))
    # Prefer the flat field; otherwise sum nested/ephemeral creation counts once.
    cache_creation = _int_usage(usage.get("cache_creation_input_tokens"))
    if not cache_creation:
        cache_creation += _int_usage(usage.get("cache_creation_ephemeral_5m_input_tokens"))
        cache_creation += _int_usage(usage.get("cache_creation_ephemeral_1h_input_tokens"))
        nested = usage.get("cache_creation")
        if isinstance(nested, dict):
            for k, v in nested.items():
                if "token" in str(k):
                    cache_creation += _int_usage(v)
    spend = inp + out + cache_creation
    total = spend + cache_read
    return {
        "input": inp,
        "output": out,
        "cache_read": cache_read,
        "cache_creation": cache_creation,
        "spend": spend,
        "total": total,
    }


def _sum_usage_tokens(usage):
    """Billable-ish token count for budgets: input + output + cache writes (not cache reads)."""
    return usage_breakdown(usage)["spend"]


def parse_claude_json_result(raw):
    """Extract text + usage + cost from `claude -p --output-format json` stdout.

    Accepts a single result object or the last JSON object in a stream-json dump.
    Returns dict: text, tokens, cost (float|None), usage (dict|None), usage_breakdown, raw_result.
    """
    text_out, tokens, cost, usage, raw_result = "", 0, None, None, None
    breakdown = usage_breakdown(None)
    blob = (raw or "").strip()
    if not blob:
        return {"text": "", "tokens": 0, "cost": None, "usage": None,
                "usage_breakdown": breakdown, "raw_result": None}

    candidates = []
    try:
        candidates.append(json.loads(blob))
    except ValueError:
        # stream-json / multiple objects: take the last parseable object with usage or result.
        for line in blob.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                candidates.append(json.loads(line))
            except ValueError:
                continue
        if not candidates:
            m = re.search(r"\{[\s\S]*\}", blob)
            if m:
                try:
                    candidates.append(json.loads(m.group(0)))
                except ValueError:
                    pass

    for obj in reversed(candidates):
        if not isinstance(obj, dict):
            continue
        raw_result = obj
        if obj.get("type") in (None, "result") or "result" in obj or "usage" in obj or "total_cost_usd" in obj:
            if isinstance(obj.get("result"), str):
                text_out = obj["result"]
            elif isinstance(obj.get("result"), dict) and isinstance(obj["result"].get("content"), str):
                text_out = obj["result"]["content"]
            elif isinstance(obj.get("content"), str):
                text_out = obj["content"]
            usage = obj.get("usage") if isinstance(obj.get("usage"), dict) else usage
            if obj.get("total_cost_usd") is not None:
                try:
                    cost = float(obj["total_cost_usd"])
                except (TypeError, ValueError):
                    pass
            if usage:
                breakdown = usage_breakdown(usage)
                tokens = breakdown["spend"]
            if text_out or tokens or cost is not None:
                break

    if not text_out and not tokens and cost is None:
        # Not JSON usage output — treat whole stdout as plain text (compat).
        text_out = blob
    return {"text": (text_out or "").strip(), "tokens": int(tokens or 0), "cost": cost,
            "usage": usage, "usage_breakdown": breakdown, "raw_result": raw_result}


def call_claude_print(prompt, cwd=None, system=None, timeout=180, with_usage=False, allowed_tools=None):
    """Talk to the local Claude Code CLI (`claude -p`). Raises RuntimeError on failure.

    When with_usage is True, uses `--output-format json` and returns
    {"text", "tokens", "cost", "usage", "usage_breakdown"} so callers can enforce budgets.
    Otherwise returns the reply text string (backward compatible).

    ``allowed_tools`` is an optional comma-separated string or list passed as
    ``--allowedTools`` (needed for non-interactive ``claude -p`` web fetches).
    """
    binary = find_claude()
    if not binary:
        raise RuntimeError(
            "Claude Code is not on PATH. Install it, or set FACTORY_CLAUDE_BIN, "
            "or set ANTHROPIC_API_KEY for the optional HTTP fallback (ideas/spec only)."
        )
    fmt = "json" if with_usage else "text"
    cmd = [binary, "-p", "--output-format", fmt]
    if allowed_tools:
        tools = allowed_tools if isinstance(allowed_tools, str) else ",".join(str(t) for t in allowed_tools)
        if tools.strip():
            cmd.extend(["--allowedTools", tools.strip()])
    if system:
        cmd.extend(["--append-system-prompt", system])
    # Ideas and draft specs are conversational; tools are not required for chat.
    # Run start uses a separate path that needs tools and the /factory skill.
    cmd.append(prompt)
    try:
        proc = subprocess.run(
            cmd, cwd=cwd or os.getcwd(), capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"},
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("Claude Code timed out") from e
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "claude failed").strip()[:800]
        raise RuntimeError(err or f"claude exited {proc.returncode}")
    raw = (proc.stdout or "").strip()
    if not raw:
        raise RuntimeError("Claude Code returned an empty reply")
    if not with_usage:
        return raw
    parsed = parse_claude_json_result(raw)
    if not parsed["text"]:
        raise RuntimeError("Claude Code returned an empty reply")
    return parsed


def call_anthropic_http(prompt, system=None, history=None, timeout=120):
    """Optional fallback when Claude Code is missing but ANTHROPIC_API_KEY is set."""
    key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is not set")
    messages = []
    for m in history or []:
        role = m.get("role")
        if role in ("user", "assistant") and m.get("text"):
            messages.append({"role": role, "content": m["text"]})
    messages.append({"role": "user", "content": prompt})
    body = {
        "model": os.environ.get("FACTORY_BOARD_MODEL") or "claude-sonnet-4-20250514",
        "max_tokens": 4096,
        "messages": messages,
    }
    if system:
        body["system"] = system
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body).encode(),
        headers={
            "content-type": "application/json",
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Anthropic API error {e.code}: {(e.read() or b'')[:400].decode('utf-8', 'replace')}") from e
    except OSError as e:
        raise RuntimeError(f"Anthropic API unreachable: {e}") from e
    parts = [b.get("text", "") for b in data.get("content") or [] if isinstance(b, dict) and b.get("type") == "text"]
    text = "\n".join(p for p in parts if p).strip()
    if not text:
        raise RuntimeError("Anthropic API returned an empty reply")
    return text


def chat_reply(prompt, history=None, system=None):
    """Prefer Claude Code; fall back to ANTHROPIC_API_KEY only if the CLI is missing."""
    if find_claude():
        # Fold short history into the prompt so -p stays stateless and local.
        if history:
            lines = []
            for m in history[-20:]:
                who = "User" if m.get("role") == "user" else "Claude"
                lines.append(f"{who}: {m.get('text', '')}")
            prompt = "Conversation so far:\n\n" + "\n\n".join(lines) + "\n\nUser: " + prompt + "\n\nClaude:"
        return call_claude_print(prompt, system=system)
    return call_anthropic_http(prompt, system=system, history=history)


IDEA_SYSTEM = (
    "You help the user turn rough product ideas into clear factory work. "
    "Ask short clarifying questions when needed. Stay practical. "
    "Do not invent private facts about people or companies. Reply in English."
)

SPEC_SYSTEM = (
    "You write a Factory specification in the same format the /factory Spec phase uses. "
    "Output markdown only, with these sections:\n"
    "1. Problem and user\n2. Scenarios (given / when / then)\n"
    "3. Requirements R1, R2, ...\n"
    "4. Acceptance criteria C1, C2, ... — each names the requirement, its kind "
    "(content or output), and how to check it. Include at least one of each kind.\n"
    "5. Out of scope\n6. Assumptions\n7. Changelog\n"
    "Do not add requirements nobody asked for. Reply in English."
)


def append_chat(idea_id, text):
    text = str(text or "").strip()
    if not text or len(text) > 20_000:
        raise ValueError("message must be 1..20000 characters")
    with LOCK:
        idea = get_idea(idea_id)
        idea.setdefault("messages", []).append({"role": "user", "text": text, "at": now()})
        hist = idea["messages"][:-1]
        try:
            reply = chat_reply(text, history=hist, system=IDEA_SYSTEM)
        except RuntimeError as e:
            idea["messages"].append({"role": "assistant", "text": f"(Could not reach Claude: {e})", "at": now(), "error": True})
            save_idea(idea)
            raise
        idea["messages"].append({"role": "assistant", "text": reply, "at": now()})
        if idea.get("title") in ("New idea", "Untitled idea") and len(text) > 8:
            idea["title"] = text.split("\n", 1)[0][:80]
        save_idea(idea)
        return idea


def draft_spec_from_idea(idea_id):
    with LOCK:
        idea = get_idea(idea_id)
    if not idea.get("messages"):
        raise ValueError("idea has no chat yet")
    transcript = "\n\n".join(
        f"{'User' if m.get('role') == 'user' else 'Claude'}: {m.get('text', '')}"
        for m in idea["messages"] if not m.get("error")
    )
    prompt = (
        f"Idea title: {idea.get('title')}\n\n"
        f"Conversation:\n{transcript}\n\n"
        "Write the Factory spec markdown for this idea now."
    )
    text = chat_reply(prompt, system=SPEC_SYSTEM)
    return {"ideaId": idea_id, "title": idea.get("title") or "Spec", "spec": text, "at": now()}


def create_card_from_spec(body):
    """Confirm an edited spec and place a card in To do."""
    title = str(body.get("title") or "").strip()[:120] or "Untitled card"
    spec = str(body.get("spec") or "").strip()
    if len(spec) < 40 or len(spec) > 200_000:
        raise ValueError("spec must be between 40 and 200000 characters")
    idea_id = body.get("ideaId")
    if idea_id:
        get_idea(idea_id)  # validate
    workdir = str(body.get("workdir") or "").strip()
    if workdir and not pathlib.Path(workdir).is_dir():
        raise ValueError("workdir must be an existing directory")
    if not workdir:
        workdir = str(HOME / "board" / "workspaces" / slugify(title))
        pathlib.Path(workdir).mkdir(parents=True, exist_ok=True)
    slug = slugify(title, "spec")
    spec_dir = pathlib.Path(workdir) / "specs" / slug
    spec_dir.mkdir(parents=True, exist_ok=True)
    spec_path = spec_dir / "spec.md"
    spec_path.write_text(spec if spec.endswith("\n") else spec + "\n", encoding="utf-8")
    rounds = body.get("rounds", 4)
    try:
        rounds = int(rounds)
    except (TypeError, ValueError):
        rounds = 4
    rounds = max(1, min(20, rounds))
    from_signal = bool(body.get("fromSignal") or body.get("signalId") or (body.get("tags") and "auto-discovered" in (body.get("tags") or [])))
    card = {
        "id": new_id("card"),
        "title": title,
        "column": "todo",
        "ideaId": idea_id,
        "specPath": str(spec_path),
        "workdir": workdir,
        "goal": str(body.get("goal") or title)[:2000],
        "rounds": rounds,
        # Auto-discovered work always pauses for human spec approval.
        "approveSpec": True if from_signal else bool(body.get("approveSpec")),
        "stopOnRecurring": body.get("stopOnRecurring", True) is not False,
        "budget": (str(body.get("budget")).strip() if body.get("budget") not in (None, "") else None),
        "runKey": None,
        "runPid": None,
        "startingAt": None,
        "startError": None,
        "createdAt": now(),
        "updatedAt": now(),
    }
    if from_signal:
        card["fromSignal"] = True
        card["tags"] = list(body.get("tags") or ["auto-discovered"])
        if "auto-discovered" not in card["tags"]:
            card["tags"].insert(0, "auto-discovered")
        for key in ("signalSource", "signalType", "evidence", "summary", "confidence",
                    "constitutionArticles", "fingerprint"):
            if body.get(key) is not None:
                card[key] = body[key]
    save_card(card)
    return card


def update_card(card_id, body):
    with LOCK:
        card = get_card(card_id)
        if "title" in body:
            card["title"] = str(body["title"] or card["title"])[:120]
        if "spec" in body and body["spec"] is not None:
            spec = str(body["spec"]).strip()
            if len(spec) < 40:
                raise ValueError("spec too short")
            pathlib.Path(card["specPath"]).write_text(spec if spec.endswith("\n") else spec + "\n", encoding="utf-8")
        if "rounds" in body:
            card["rounds"] = max(1, min(20, int(body["rounds"])))
        if "approveSpec" in body:
            # Signal-originated cards cannot turn off the approval gate.
            if card.get("fromSignal") or "auto-discovered" in (card.get("tags") or []):
                card["approveSpec"] = True
            else:
                card["approveSpec"] = bool(body["approveSpec"])
        if "stopOnRecurring" in body:
            card["stopOnRecurring"] = bool(body["stopOnRecurring"])
        if "budget" in body:
            card["budget"] = str(body.get("budget") or "").strip() or None
        if "workdir" in body and body["workdir"]:
            w = str(body["workdir"]).strip()
            if not pathlib.Path(w).is_dir():
                raise ValueError("workdir must exist")
            card["workdir"] = w
        return save_card(card)


def pid_alive(pid):
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (PermissionError, ValueError, TypeError, OSError):
        return True
    return True


def column_from_run(run):
    """Map a cockpit run record to a board column, or None if unknown."""
    if not run:
        return None
    human = (run.get("human") or {}).get("verdict") if isinstance(run.get("human"), dict) else run.get("human")
    state = run.get("state") or ""
    if state in SHIPPED_STATES:
        return "done"
    if state in SHIPPING_STATES:
        return "shipping"
    if human == "accepted" and state not in REVIEW_STATES and not state.startswith("ship"):
        # Accepted locally but not yet shipping → stay ready for Done unless ship is in flight.
        return "done"
    if human == "accepted" and state in ("passed", "partial"):
        return "done"
    if human == "accepted":
        return "done"
    if state == "running":
        return "development"
    if state in REVIEW_STATES or human == "rejected":
        return "review"
    return None


def sync_card_with_runs(card, runs_by_key):
    """Update column from linked run status. Does not start or stop agents."""
    key = card.get("runKey")
    if not key:
        # Clear stale starting lock if the process died without a run key.
        if card.get("startingAt") and now() - int(card["startingAt"]) > START_COOLDOWN and not pid_alive(card.get("runPid")):
            card["startingAt"] = None
            card["runPid"] = None
        return card
    run = runs_by_key.get(key)
    if not run:
        return card
    mapped = column_from_run(run)
    if mapped and mapped != card.get("column"):
        # Do not yank a card back to development if the user parked it in done manually
        # after accepting; column_from_run already prefers accepted → done.
        card["column"] = mapped
        card["runState"] = run.get("state")
        card["human"] = (run.get("human") or {}).get("verdict") if isinstance(run.get("human"), dict) else None
    elif run:
        card["runState"] = run.get("state")
        card["human"] = (run.get("human") or {}).get("verdict") if isinstance(run.get("human"), dict) else None
    if card.get("startingAt") and run.get("state") == "running":
        card["startingAt"] = None
    return card


def can_start_run(card):
    """Double-start guard. Returns (ok, reason)."""
    if card.get("runKey") and card.get("column") == "development" and card.get("runState") == "running":
        return False, "A factory run is already linked and running for this card."
    if pid_alive(card.get("runPid")):
        return False, "A start process is still running for this card."
    started = card.get("startingAt")
    if started and now() - int(started) < START_COOLDOWN and pid_alive(card.get("runPid")):
        return False, "A start was already triggered; wait for it to register."
    if started and now() - int(started) < START_COOLDOWN and not card.get("runKey"):
        # Even if pid tracking failed, cool down to avoid duplicate /factory launches.
        return False, "A start was already triggered recently; wait a moment."
    return True, ""


def factory_prompt(card):
    flags = [f"--rounds {int(card.get('rounds') or 4)}"]
    # Signal-originated cards always force --approve-spec (human-in-the-loop).
    if card.get("approveSpec") or card.get("fromSignal") or "auto-discovered" in (card.get("tags") or []):
        flags.append("--approve-spec")
    if card.get("stopOnRecurring") is False:
        flags.append("--no-recurrence-stop")
    if card.get("budget"):
        flags.append(f"--budget {card['budget']}")
    goal = (card.get("goal") or card.get("title") or "the card").strip()
    spec = card["specPath"]
    return (
        f"/factory {goal} using the existing specification at {spec} "
        f"{' '.join(flags)}\n\n"
        "The specification file already exists: use it as specPath. "
        "Refine and freeze it in the Spec phase; do not replace the user's decisions. "
        "Register the run with metrics.py start, start the cockpit with --no-open if needed, "
        "and launch factory.js as usual."
        + (
            " This card originated from an auto-discovered signal: cite constitution articles "
            "in the spec and keep --approve-spec on."
            if card.get("fromSignal") or "auto-discovered" in (card.get("tags") or [])
            else ""
        )
    )


def start_factory_run(card):
    """Spawn Claude Code to run /factory for this card's spec. Local only."""
    if card.get("column") == "signals":
        raise RuntimeError(
            "Signals never start runs. Promote to To do or turn into a spec first."
        )
    ok, reason = can_start_run(card)
    if not ok:
        raise RuntimeError(reason)
    binary = find_claude()
    if not binary:
        raise RuntimeError(
            "Starting a factory run needs the Claude Code CLI on PATH "
            "(or FACTORY_CLAUDE_BIN). The optional API key path is for ideas/spec only."
        )
    workdir = card["workdir"]
    if not pathlib.Path(workdir).is_dir():
        raise RuntimeError("card workdir does not exist")
    if not card.get("specPath") or not pathlib.Path(card["specPath"]).is_file():
        raise RuntimeError("card spec file is missing")
    # Invariant: auto-discovered cards always carry --approve-spec.
    if card.get("fromSignal") or "auto-discovered" in (card.get("tags") or []):
        card["approveSpec"] = True
    log_dir = BOARD / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"{card['id']}.log"
    prompt = factory_prompt(card)
    cmd = [
        binary, "-p",
        "--output-format", "text",
        "--permission-mode", "acceptEdits",
        "--plugin-dir", str(HERE.parent.parent),  # repo root when running from checkout
        prompt,
    ]
    # If plugin-dir is wrong (installed skill copy), still pass the prompt; Claude Code
    # will use the installed /factory skill when present.
    if not (HERE.parent.parent / ".claude-plugin" / "plugin.json").exists():
        cmd = [binary, "-p", "--output-format", "text", "--permission-mode", "acceptEdits", prompt]
    with open(log_path, "ab") as log:
        log.write(f"\n--- start {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n".encode())
        log.flush()
        proc = subprocess.Popen(
            cmd, cwd=workdir, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True,
            env={**os.environ, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"},
        )
    card["startingAt"] = now()
    card["runPid"] = proc.pid
    card["startError"] = None
    card["column"] = "development"
    card["logPath"] = str(log_path)
    # A deliberate restart must not keep syncing to the previous run.
    card["runKey"] = None
    card["runState"] = None
    card["human"] = None
    save_card(card)
    return card


def link_run_key(card_id, run_key):
    """Attach a metrics/cockpit run key once the launch is visible."""
    if not re.fullmatch(r"[\w-]{1,120}", str(run_key or "")):
        raise ValueError("invalid run key")
    with LOCK:
        card = get_card(card_id)
        card["runKey"] = run_key
        card["startingAt"] = None
        return save_card(card)


def move_card(card_id, column, runs_by_key=None):
    """Move a card. Moving into Development starts a factory run (once).

    Signals never start runs: leave the Signals column via promote / turn-into-spec
    APIs, or by moving to To do (which forces --approve-spec for signal cards).
    """
    if column not in COLUMNS:
        raise ValueError("invalid column")
    with LOCK:
        card = get_card(card_id)
        runs_by_key = runs_by_key or {}
        sync_card_with_runs(card, runs_by_key)
        current = card.get("column") or "todo"
        if column == current and column != "development":
            return card
        if current == "signals" and column == "development":
            raise RuntimeError(
                "Signals never start runs. Promote to To do or turn into a spec first."
            )
        if current == "development" and column == "todo" and (
            pid_alive(card.get("runPid")) or card.get("runState") == "running"
        ):
            raise RuntimeError("Cannot move back to To do while a run is starting or running.")
        if column == "development":
            if current == "development" and (pid_alive(card.get("runPid")) or card.get("runState") == "running"):
                raise RuntimeError("Run already in progress for this card.")
            # Starting sets column to development.
            return start_factory_run(card)
        if current == "signals" and column == "todo":
            card["column"] = "todo"
            if card.get("fromSignal") or "auto-discovered" in (card.get("tags") or []):
                card["approveSpec"] = True
                card["fromSignal"] = True
            return save_card(card)
        card["column"] = column
        return save_card(card)


def board_state(runs=None):
    """Snapshot for the cockpit: ideas summary, cards synced to run status."""
    runs = runs or []
    by_key = {r["key"]: r for r in runs if r.get("key")}
    # Also index by metrics id when present as key.
    cards = []
    with LOCK:
        for card in list_cards():
            # Heuristic link: if starting, look for a recent run in the same workdir.
            if not card.get("runKey") and card.get("startingAt"):
                candidates = [
                    r for r in runs
                    if r.get("workdir") == card.get("workdir")
                    and (r.get("startedAt") or 0) >= int(card["startingAt"]) - 5
                ]
                candidates.sort(key=lambda r: r.get("startedAt") or 0, reverse=True)
                if candidates:
                    card["runKey"] = candidates[0]["key"]
                    card["startingAt"] = None
            sync_card_with_runs(card, by_key)
            save_card(card)
            cards.append({
                **card,
                "specPreview": _spec_preview(card.get("specPath")),
            })
    return {
        "columns": [{"id": c, "label": COLUMN_LABELS[c]} for c in COLUMNS],
        "ideas": list_ideas(),
        "cards": cards,
        "claude": bool(find_claude()),
        "apiKeyFallback": bool((os.environ.get("ANTHROPIC_API_KEY") or "").strip()),
    }


def _spec_preview(path, n=280):
    if not path:
        return ""
    try:
        text = pathlib.Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    problem = re.search(r"(?im)^##\s*Problem[^\n]*\n+(.+?)(?:\n##|\Z)", text, re.S)
    body = problem.group(1) if problem else text
    body = re.sub(r"[#*_`]+", "", body)
    body = re.sub(r"\s+", " ", body).strip()
    sentence = re.match(r"(.{12,}?[.!?])(?:\s|$)", body)
    body = sentence.group(1) if sentence else body
    return body[:n] + ("…" if len(body) > n else "")


def read_spec(card_id):
    card = get_card(card_id)
    try:
        text = pathlib.Path(card["specPath"]).read_text(encoding="utf-8")
    except OSError as e:
        raise RuntimeError(f"cannot read spec: {e}") from e
    return {"card": card, "spec": text}
