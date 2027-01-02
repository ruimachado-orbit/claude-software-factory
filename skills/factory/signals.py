#!/usr/bin/env python3
"""Controlled improvement-signal discovery for Factory.

`/factory signals` (and this CLI) collect candidates from configured web sources
and recurring product tests, judge them against the project constitution, and
place accepted signals on the Planning board **Signals** column. Signals never
start runs. Cards that originate from signals always force `--approve-spec`.

Commands:
  signals.py validate-config [--workdir DIR]
  signals.py run [--workdir DIR] [--source web|test|all] [--dry-run]
  signals.py list [--workdir DIR]
  signals.py dismiss --id ID --reason TEXT [--workdir DIR]
  signals.py schedule-tick [--workdir DIR]   # used by the cockpit scheduler
"""
from __future__ import annotations

import argparse, hashlib, json, os, pathlib, re, secrets, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board
import constitution as const

HOME = pathlib.Path(os.environ.get("FACTORY_HOME") or pathlib.Path.home() / ".claude" / "factory")
SIGNALS_HOME = HOME / "signals"
DISMISSED = SIGNALS_HOME / "dismissed.json"
RUN_LOGS = SIGNALS_HOME / "runs"
LOCK = board.LOCK

# Autonomy: 0 observe, 1 improvements/fixes, 2 + features, 3 + modules
AUTONOMY_TYPES = {
    0: frozenset(),
    1: frozenset({"fix", "improvement", "regression", "security", "performance", "accessibility", "cost"}),
    2: frozenset({"fix", "improvement", "regression", "security", "performance", "accessibility", "cost", "feature"}),
    3: frozenset({"fix", "improvement", "regression", "security", "performance", "accessibility", "cost", "feature", "module"}),
}
SIGNAL_TYPES = frozenset().union(*AUTONOMY_TYPES.values()) | frozenset({"observation"})

DEFAULT_CONFIG = {
    "enabled": True,
    "schedule": {"cron": "0 9 * * 1", "cockpit_interval_seconds": 86400},
    "web": {
        "enabled": True,
        "max_rounds": 1,
        "max_queries_per_round": 8,
        "max_pages_per_round": 12,
        "token_budget": 50000,
        "usd_budget": None,
        "domain_allowlist": [],
        "domain_denylist": [],
        "github_trending": {"languages": [], "topics": []},
        "watch_repos": [],
        "accounts": [],
        "competitors": [],
        "keywords": [],
    },
    "test": {
        "enabled": True,
        "functional": [],
        "non_functional": [],
        "behavioural": [],
    },
}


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


def config_path(workdir):
    root = pathlib.Path(workdir) / ".factory"
    for name in ("signals.yaml", "signals.yml", "signals.json"):
        p = root / name
        if p.is_file():
            return p
    return root / "signals.yaml"


def load_config(workdir):
    path = config_path(workdir)
    if not path.is_file():
        return {"path": str(path), "config": _deep_merge(DEFAULT_CONFIG, {}), "exists": False}
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        data = json.loads(text)
    else:
        data = const.parse_simple_yaml(text)
    if not isinstance(data, dict):
        raise ValueError("signals config must be a mapping")
    cfg = _deep_merge(DEFAULT_CONFIG, data)
    errors = validate_config(cfg)
    return {"path": str(path), "config": cfg, "exists": True, "errors": errors}


def _deep_merge(base, override):
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def validate_config(cfg):
    errors = []
    if not isinstance(cfg, dict):
        return ["config must be a mapping"]
    web = cfg.get("web") or {}
    for key in ("max_rounds", "max_queries_per_round", "max_pages_per_round"):
        val = web.get(key, 0)
        if not isinstance(val, int) or val < 0:
            errors.append(f"web.{key} must be a non-negative integer")
    if web.get("max_rounds", 0) > 5:
        errors.append("web.max_rounds hard cap is 5")
    if web.get("max_queries_per_round", 0) > 20:
        errors.append("web.max_queries_per_round hard cap is 20")
    if web.get("max_pages_per_round", 0) > 40:
        errors.append("web.max_pages_per_round hard cap is 40")
    for key in ("domain_allowlist", "domain_denylist", "accounts", "competitors", "keywords", "watch_repos"):
        if key in web and not isinstance(web[key], list):
            errors.append(f"web.{key} must be a list")
    test = cfg.get("test") or {}
    for key in ("functional", "non_functional", "behavioural"):
        if key in test and not isinstance(test[key], list):
            errors.append(f"test.{key} must be a list")
        for i, item in enumerate(test.get(key) or []):
            if isinstance(item, str):
                continue
            if not isinstance(item, dict) or not item.get("command"):
                errors.append(f"test.{key}[{i}] needs a command")
    sched = cfg.get("schedule") or {}
    if "cockpit_interval_seconds" in sched:
        n = sched["cockpit_interval_seconds"]
        if not isinstance(n, int) or n < 60:
            errors.append("schedule.cockpit_interval_seconds must be an integer >= 60")
    return errors


def example_config_text():
    return """# Factory signals config — copy to .factory/signals.yaml and edit.
# Hard limits below are enforced. No new API keys are required: web rounds use
# the local Claude Code web search/fetch tools (or a pluggable fetcher in tests).

enabled: true
schedule:
  # Documented for launchd/cron; cockpit also honours cockpit_interval_seconds while running.
  cron: "0 9 * * 1"
  cockpit_interval_seconds: 86400

web:
  enabled: true
  max_rounds: 1
  max_queries_per_round: 8
  max_pages_per_round: 12
  token_budget: 50000
  usd_budget: null
  domain_allowlist:
    - github.com
    - docs.anthropic.com
  domain_denylist: []
  github_trending:
    languages: [python, javascript]
    topics: [developer-tools]
  watch_repos:
    - owner/repo   # releases, issues, README changes
  accounts: []
  competitors: []
  keywords:
    - "acceptance tests"
    - "agent loop"

test:
  enabled: true
  functional:
    - command: "python3 -m unittest discover -s skills/factory/tests -q"
      name: unit
  non_functional:
    - command: "python3 skills/factory/evals/evals.py check"
      name: grader-integrity
      kind: cost
  behavioural: []
"""


# --- Dismiss / dedupe --------------------------------------------------------

def dismissed_store():
    DISMISSED.parent.mkdir(parents=True, exist_ok=True)
    data = read_json(DISMISSED, {"items": []})
    if not isinstance(data, dict):
        data = {"items": []}
    data.setdefault("items", [])
    return data


def save_dismissed(data):
    write_json(DISMISSED, data)


def fingerprint(title, summary, evidence=None):
    blob = (title or "").strip().lower() + "\n" + (summary or "").strip().lower()
    if evidence:
        blob += "\n" + "\n".join(sorted(str(e).strip().lower() for e in evidence))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]


def is_dismissed(fp, store=None):
    store = store or dismissed_store()
    return any(item.get("fingerprint") == fp for item in store.get("items") or [])


def remember_dismissal(fp, reason, signal_id=None, title=None):
    store = dismissed_store()
    store["items"].append({
        "fingerprint": fp,
        "reason": str(reason or "")[:500],
        "signalId": signal_id,
        "title": title,
        "at": now(),
    })
    # Keep the list bounded.
    store["items"] = store["items"][-500:]
    save_dismissed(store)
    return store["items"][-1]


def existing_fingerprints(workdir=None):
    """Fingerprints of live signals on the board and recent dismissed ones."""
    fps = set()
    for card in board.list_cards():
        if card.get("column") == "signals" or card.get("fromSignal"):
            fp = card.get("fingerprint") or fingerprint(card.get("title"), card.get("summary") or card.get("specPreview"), card.get("evidence"))
            fps.add(fp)
        # Also consider todo/dev titles lightly
        if card.get("title"):
            fps.add(fingerprint(card.get("title"), card.get("summary") or ""))
    for item in dismissed_store().get("items") or []:
        if item.get("fingerprint"):
            fps.add(item["fingerprint"])
    return fps


# --- Autonomy / weekly cap ---------------------------------------------------

def type_allowed(signal_type, level):
    level = max(0, min(3, int(level)))
    if level == 0:
        return False
    allowed = AUTONOMY_TYPES.get(level, AUTONOMY_TYPES[1])
    return (signal_type or "improvement") in allowed


def filter_by_autonomy(candidates, level):
    """Drop or mark candidates above the allowed autonomy level."""
    kept, dropped = [], []
    for c in candidates:
        t = c.get("type") or "improvement"
        if level <= 0:
            dropped.append({**c, "dropReason": "autonomy_level_0_observe_only"})
        elif not type_allowed(t, level):
            dropped.append({**c, "dropReason": f"type_{t}_above_autonomy_{level}"})
        else:
            kept.append(c)
    return kept, dropped


def signals_this_week(cards=None):
    week_ago = now() - 7 * 86400
    cards = cards if cards is not None else board.list_cards()
    n = 0
    for c in cards:
        tags = c.get("tags") or []
        if "auto-discovered" in tags and int(c.get("createdAt") or 0) >= week_ago:
            n += 1
    return n


def apply_weekly_cap(candidates, cap, already=None):
    already = signals_this_week() if already is None else already
    room = max(0, int(cap) - int(already))
    if room <= 0:
        return [], [{**c, "dropReason": "weekly_cap"} for c in candidates]
    return candidates[:room], [{**c, "dropReason": "weekly_cap"} for c in candidates[room:]]


# --- Domain policy -----------------------------------------------------------

def domain_of(url):
    try:
        host = urllib.parse.urlparse(url).hostname or ""
    except ValueError:
        return ""
    return host.lower().lstrip(".")


def url_allowed(url, allowlist, denylist):
    host = domain_of(url)
    if not host:
        return False
    for d in denylist or []:
        d = str(d).lower().lstrip(".")
        if host == d or host.endswith("." + d):
            return False
    if allowlist:
        return any(host == str(a).lower().lstrip(".") or host.endswith("." + str(a).lower().lstrip(".")) for a in allowlist)
    return True


# --- Collectors --------------------------------------------------------------

def build_web_queries(cfg):
    """Deterministic query plan from config (no network)."""
    web = cfg.get("web") or {}
    queries = []
    for lang in (web.get("github_trending") or {}).get("languages") or []:
        queries.append({"kind": "github_trending", "q": f"GitHub trending {lang} repositories", "lang": lang})
    for topic in (web.get("github_trending") or {}).get("topics") or []:
        queries.append({"kind": "github_topic", "q": f"GitHub topic {topic} recent projects", "topic": topic})
    for repo in web.get("watch_repos") or []:
        queries.append({"kind": "watch_repo", "q": f"GitHub {repo} releases issues README changes", "repo": repo})
    for acct in web.get("accounts") or []:
        queries.append({"kind": "account", "q": f"recent posts or releases from {acct}", "account": acct})
    for site in web.get("competitors") or []:
        queries.append({"kind": "competitor", "q": f"product updates site:{site}", "site": site})
    for kw in web.get("keywords") or []:
        queries.append({"kind": "keyword", "q": str(kw)})
    max_q = int((web.get("max_queries_per_round") or 8))
    return queries[:max_q]


def default_fetcher(queries, cfg, workdir):
    """Ask local Claude Code to use web tools within hard limits. Pluggable for tests."""
    web = cfg.get("web") or {}
    allow = web.get("domain_allowlist") or []
    deny = web.get("domain_denylist") or []
    max_pages = int(web.get("max_pages_per_round") or 12)
    binary = board.find_claude()
    if not binary:
        return {"pages": [], "error": "Claude Code CLI not found; web source skipped", "tokens": 0, "cost": None}
    system = (
        "You gather evidence for product improvement signals. "
        "Use web search/fetch tools only. Stay inside the query list and domain policy. "
        "Return JSON only: {\"pages\":[{\"url\",\"title\",\"snippet\"}], \"tokens\":N}."
    )
    prompt = (
        f"Working directory: {workdir}\n"
        f"Max pages: {max_pages}\n"
        f"Domain allowlist: {allow or 'any (except denylist)'}\n"
        f"Domain denylist: {deny or 'none'}\n"
        f"Queries:\n" + "\n".join(f"- {q['q']}" for q in queries) + "\n\n"
        "Collect up to the page limit. Prefer primary sources. No speculation without a URL."
    )
    try:
        text = board.call_claude_print(prompt, cwd=str(workdir), system=system, timeout=300)
    except RuntimeError as e:
        return {"pages": [], "error": str(e), "tokens": 0, "cost": None}
    pages = _extract_json_pages(text)
    filtered = [p for p in pages if url_allowed(p.get("url", ""), allow, deny)][:max_pages]
    return {"pages": filtered, "error": None, "tokens": 0, "cost": None, "raw": text[:2000]}


def _extract_json_pages(text):
    text = (text or "").strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict) and isinstance(data.get("pages"), list):
            return [p for p in data["pages"] if isinstance(p, dict)]
    except ValueError:
        pass
    m = re.search(r"\{[\s\S]*\"pages\"[\s\S]*\}", text)
    if m:
        try:
            data = json.loads(m.group(0))
            if isinstance(data, dict) and isinstance(data.get("pages"), list):
                return [p for p in data["pages"] if isinstance(p, dict)]
        except ValueError:
            pass
    return []


def collect_test_candidates(cfg, workdir):
    """Run configured checks; failures become signal candidates with log evidence."""
    test = cfg.get("test") or {}
    out = []
    for group, default_type in (
        ("functional", "regression"),
        ("non_functional", "improvement"),
        ("behavioural", "improvement"),
    ):
        for item in test.get(group) or []:
            if isinstance(item, str):
                item = {"command": item, "name": item[:40]}
            cmd = item.get("command")
            if not cmd:
                continue
            name = item.get("name") or cmd[:40]
            kind = item.get("kind") or default_type
            log_dir = RUN_LOGS / "tests"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / f"{board.slugify(name)}-{secrets.token_hex(3)}.log"
            try:
                proc = subprocess.run(
                    cmd, shell=True, cwd=str(workdir), capture_output=True, text=True, timeout=item.get("timeout", 600),
                )
            except subprocess.TimeoutExpired as e:
                log_path.write_text((e.stdout or "") + "\nTIMEOUT\n" + (e.stderr or ""), encoding="utf-8")
                out.append({
                    "title": f"Timeout: {name}",
                    "summary": f"The {group} check `{cmd}` timed out.",
                    "evidence": [f"file://{log_path}"],
                    "confidence": 0.9,
                    "type": kind if kind in SIGNAL_TYPES else "regression",
                    "source": "test",
                    "constitutionArticles": ["2.4", "3.1"],
                })
                continue
            log_path.write_text((proc.stdout or "") + "\n--- stderr ---\n" + (proc.stderr or ""), encoding="utf-8")
            if proc.returncode != 0:
                out.append({
                    "title": f"Failure: {name}",
                    "summary": f"The {group} check `{cmd}` exited {proc.returncode}.",
                    "evidence": [f"file://{log_path}"],
                    "confidence": 0.95,
                    "type": kind if kind in SIGNAL_TYPES else "regression",
                    "source": "test",
                    "constitutionArticles": ["2.4", "3.1"],
                })
    return out


def judge_web_pages(pages, constitution, workdir, judge_fn=None):
    """Turn fetched pages into signal candidates. Requires evidence URLs."""
    if not pages:
        return []
    if judge_fn:
        return judge_fn(pages, constitution, workdir)
    binary = board.find_claude()
    articles = ", ".join(a["id"] for a in (constitution or {}).get("articles") or [])
    mission = ""
    if constitution and constitution.get("body"):
        mission = constitution["body"][:1500]
    prompt = (
        "Propose improvement signals for this product from the evidence pages.\n"
        f"Workdir: {workdir}\nConstitution articles: {articles}\n"
        f"Constitution excerpt:\n{mission}\n\nPages:\n"
        + json.dumps(pages[:40], ensure_ascii=False, indent=1)
        + "\n\nReturn JSON only: {\"signals\":[{\"title\",\"summary\",\"evidence\":[urls],"
        "\"confidence\":0-1,\"type\":\"fix|improvement|feature|module|security|performance|"
        "accessibility|cost|regression\",\"constitutionArticles\":[\"2.4\"]}]}. "
        "Every signal MUST include at least one evidence URL from the pages. "
        "Cite constitution articles. Drop irrelevant items."
    )
    if not binary:
        # Offline fallback: one low-confidence observation per page title (still needs evidence).
        return [{
            "title": (p.get("title") or "Web finding")[:120],
            "summary": (p.get("snippet") or "Evidence page captured during a signals round.")[:500],
            "evidence": [p["url"]],
            "confidence": 0.4,
            "type": "improvement",
            "source": "web",
            "constitutionArticles": ["2.4", "1.1"],
        } for p in pages if p.get("url")][:5]
    try:
        text = board.call_claude_print(prompt, cwd=str(workdir), timeout=300)
        data = json.loads(text) if text.strip().startswith("{") else None
        if not data:
            m = re.search(r"\{[\s\S]*\"signals\"[\s\S]*\}", text)
            data = json.loads(m.group(0)) if m else {"signals": []}
    except (RuntimeError, ValueError):
        return []
    out = []
    for s in data.get("signals") or []:
        if not isinstance(s, dict):
            continue
        ev = [u for u in (s.get("evidence") or []) if isinstance(u, str) and u.strip()]
        if not ev:
            continue
        out.append({
            "title": str(s.get("title") or "Signal")[:120],
            "summary": str(s.get("summary") or "")[:2000],
            "evidence": ev,
            "confidence": float(s.get("confidence") or 0.5),
            "type": s.get("type") if s.get("type") in SIGNAL_TYPES else "improvement",
            "source": "web",
            "constitutionArticles": [str(a) for a in (s.get("constitutionArticles") or [])],
        })
    return out


# --- Board integration -------------------------------------------------------

def normalize_candidate(c):
    title = str(c.get("title") or "").strip()[:120]
    summary = str(c.get("summary") or "").strip()[:2000]
    evidence = [str(e).strip() for e in (c.get("evidence") or []) if str(e).strip()]
    if not title or not evidence:
        return None
    return {
        "title": title,
        "summary": summary,
        "evidence": evidence,
        "confidence": max(0.0, min(1.0, float(c.get("confidence") or 0.5))),
        "type": c.get("type") if c.get("type") in SIGNAL_TYPES else "improvement",
        "source": c.get("source") if c.get("source") in ("web", "test") else "web",
        "constitutionArticles": [str(a) for a in (c.get("constitutionArticles") or [])],
        "fingerprint": fingerprint(title, summary, evidence),
    }


def propose_signal_card(candidate, workdir):
    """Create a Signals-column card. Never starts a run."""
    c = normalize_candidate(candidate)
    if not c:
        raise ValueError("signal needs title and evidence")
    # Constitution citation check
    doc = const.load_constitution(workdir)
    cite_text = f"{c['title']}\n{c['summary']}\n" + " ".join(f"Article {a}" for a in c["constitutionArticles"])
    check = const.check_text_against_constitution(cite_text, doc, require_citations=True)
    if not check.get("ok"):
        raise ValueError(f"constitution_violation: {check.get('message')}")
    card = {
        "id": board.new_id("card"),
        "title": c["title"],
        "column": "signals",
        "ideaId": None,
        "specPath": None,
        "workdir": str(pathlib.Path(workdir).resolve()),
        "goal": c["title"],
        "rounds": 4,
        "approveSpec": True,  # forced for signal-originated work
        "stopOnRecurring": True,
        "budget": None,
        "runKey": None,
        "runPid": None,
        "startingAt": None,
        "startError": None,
        "createdAt": now(),
        "updatedAt": now(),
        "tags": ["auto-discovered", c["source"], c["type"]],
        "fromSignal": True,
        "signalSource": c["source"],
        "signalType": c["type"],
        "evidence": c["evidence"],
        "summary": c["summary"],
        "confidence": c["confidence"],
        "constitutionArticles": c["constitutionArticles"],
        "fingerprint": c["fingerprint"],
        "dismissed": False,
    }
    return board.save_card(card)


def dismiss_signal(card_id, reason):
    with LOCK:
        card = board.get_card(card_id)
        if card.get("column") != "signals" and not card.get("fromSignal"):
            raise ValueError("only signal cards can be dismissed this way")
        fp = card.get("fingerprint") or fingerprint(card.get("title"), card.get("summary"), card.get("evidence"))
        remember_dismissal(fp, reason, signal_id=card_id, title=card.get("title"))
        card["dismissed"] = True
        card["dismissReason"] = str(reason or "")[:500]
        card["column"] = "signals"
        # Remove from the board list by deleting the file after recording dismissal.
        path = board.card_path(card_id)
        board.save_card(card)
        try:
            path.unlink()
        except OSError:
            pass
        return {"dismissed": True, "fingerprint": fp, "reason": reason}


def promote_signal_to_todo(card_id):
    """Move Signals → To do. Forces approveSpec. Does not start a run."""
    with LOCK:
        card = board.get_card(card_id)
        if card.get("column") != "signals":
            raise ValueError("card is not in Signals")
        card["column"] = "todo"
        card["approveSpec"] = True
        card["fromSignal"] = True
        tags = list(card.get("tags") or [])
        if "auto-discovered" not in tags:
            tags.insert(0, "auto-discovered")
        card["tags"] = tags
        return board.save_card(card)


def turn_signal_into_spec(card_id, spec_text=None):
    """Draft/confirm a spec from a signal and place the card in To do with approveSpec forced."""
    with LOCK:
        card = board.get_card(card_id)
        if card.get("column") != "signals":
            raise ValueError("card is not in Signals")
        workdir = card.get("workdir") or str(HOME / "board" / "workspaces" / board.slugify(card.get("title")))
        pathlib.Path(workdir).mkdir(parents=True, exist_ok=True)
        if not spec_text:
            articles = ", ".join(card.get("constitutionArticles") or []) or "2.4, 3.1"
            evidence = "\n".join(f"- {e}" for e in (card.get("evidence") or []))
            prompt = (
                f"Write a Factory spec for this auto-discovered signal.\n"
                f"Title: {card.get('title')}\nSummary: {card.get('summary')}\n"
                f"Evidence:\n{evidence}\n"
                f"Cite constitution articles {articles} in Assumptions or Requirements.\n"
                "Use the standard Factory sections."
            )
            try:
                spec_text = board.chat_reply(prompt, system=board.SPEC_SYSTEM)
            except RuntimeError as e:
                raise RuntimeError(f"could not draft spec: {e}") from e
        # Ensure citations exist
        cite = " ".join(f"Article {a}" for a in (card.get("constitutionArticles") or ["2.4"]))
        if "Article" not in spec_text and "Art." not in spec_text:
            spec_text = spec_text.rstrip() + f"\n\n## Assumptions\n- Respects {cite}.\n"
        body = {
            "title": card.get("title"),
            "spec": spec_text,
            "workdir": workdir,
            "goal": card.get("goal") or card.get("title"),
            "rounds": card.get("rounds") or 4,
            "approveSpec": True,
            "stopOnRecurring": card.get("stopOnRecurring", True),
            "budget": card.get("budget"),
            "fromSignal": True,
            "signalSource": card.get("signalSource"),
            "signalType": card.get("signalType"),
            "evidence": card.get("evidence"),
            "tags": card.get("tags"),
            "fingerprint": card.get("fingerprint"),
            "constitutionArticles": card.get("constitutionArticles"),
            "summary": card.get("summary"),
            "confidence": card.get("confidence"),
            "replaceCardId": card_id,
        }
        return create_card_from_signal(body)


def create_card_from_signal(body):
    """Like board.create_card_from_spec but lands in todo with signal metadata and forced approveSpec."""
    title = str(body.get("title") or "").strip()[:120] or "Untitled signal"
    spec = str(body.get("spec") or "").strip()
    if len(spec) < 40:
        raise ValueError("spec too short")
    workdir = str(body.get("workdir") or "").strip()
    if workdir and not pathlib.Path(workdir).is_dir():
        pathlib.Path(workdir).mkdir(parents=True, exist_ok=True)
    if not workdir:
        workdir = str(HOME / "board" / "workspaces" / board.slugify(title))
        pathlib.Path(workdir).mkdir(parents=True, exist_ok=True)
    slug = board.slugify(title, "spec")
    spec_dir = pathlib.Path(workdir) / "specs" / slug
    spec_dir.mkdir(parents=True, exist_ok=True)
    spec_path = spec_dir / "spec.md"
    spec_path.write_text(spec if spec.endswith("\n") else spec + "\n", encoding="utf-8")
    tags = list(body.get("tags") or ["auto-discovered", body.get("signalSource") or "web", body.get("signalType") or "improvement"])
    if "auto-discovered" not in tags:
        tags.insert(0, "auto-discovered")
    card = {
        "id": board.new_id("card"),
        "title": title,
        "column": "todo",
        "ideaId": None,
        "specPath": str(spec_path),
        "workdir": workdir,
        "goal": str(body.get("goal") or title)[:2000],
        "rounds": max(1, min(20, int(body.get("rounds") or 4))),
        "approveSpec": True,
        "stopOnRecurring": body.get("stopOnRecurring", True) is not False,
        "budget": (str(body.get("budget")).strip() if body.get("budget") not in (None, "") else None),
        "runKey": None,
        "runPid": None,
        "startingAt": None,
        "startError": None,
        "createdAt": now(),
        "updatedAt": now(),
        "tags": tags,
        "fromSignal": True,
        "signalSource": body.get("signalSource"),
        "signalType": body.get("signalType"),
        "evidence": body.get("evidence") or [],
        "summary": body.get("summary"),
        "confidence": body.get("confidence"),
        "constitutionArticles": body.get("constitutionArticles") or [],
        "fingerprint": body.get("fingerprint"),
    }
    board.save_card(card)
    replace = body.get("replaceCardId")
    if replace:
        try:
            board.card_path(replace).unlink()
        except OSError:
            pass
    return card


# --- Run orchestration -------------------------------------------------------

def run_signals(workdir, source="all", dry_run=False, fetcher=None, judge_fn=None):
    """One signals round. Never starts a factory run."""
    workdir = pathlib.Path(workdir).resolve()
    loaded = load_config(workdir)
    cfg = loaded["config"]
    errors = loaded.get("errors") or validate_config(cfg)
    if errors:
        return {"ok": False, "errors": errors, "proposed": [], "dropped": [], "log": None}
    if not cfg.get("enabled", True):
        return {"ok": True, "skipped": "disabled", "proposed": [], "dropped": [], "log": None}

    doc = const.load_constitution(workdir)
    level = const.autonomy_level(doc)
    cap = const.signals_per_week(doc)
    allowed_src = set(const.allowed_sources(doc))
    # Constitution web limits overlay config hard caps (stricter wins).
    web_fm = (doc or {}).get("frontmatter", {}).get("web") or {}
    if web_fm:
        for k in ("max_rounds", "max_queries_per_round", "max_pages_per_round"):
            if k in web_fm and isinstance(web_fm[k], int):
                cfg["web"][k] = min(int(cfg["web"].get(k) or web_fm[k]), int(web_fm[k]))
        for k in ("domain_allowlist", "domain_denylist"):
            if web_fm.get(k):
                cfg["web"][k] = list(web_fm[k])

    run = {
        "id": f"sigrun-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}",
        "workdir": str(workdir),
        "startedAt": now(),
        "source": source,
        "autonomyLevel": level,
        "weeklyCap": cap,
        "tokens": 0,
        "cost": None,
        "proposed": [],
        "dropped": [],
        "errors": [],
    }

    candidates = []
    want_web = source in ("all", "web") and cfg.get("web", {}).get("enabled", True) and "web" in allowed_src
    want_test = source in ("all", "test") and cfg.get("test", {}).get("enabled", True) and "test" in allowed_src

    if level == 0:
        # Observe only: still collect into the run log, never propose to the board.
        run["mode"] = "observe"
    else:
        run["mode"] = "propose"

    if want_web:
        queries = build_web_queries(cfg)
        rounds = max(0, min(5, int(cfg["web"].get("max_rounds") or 1)))
        fetch = fetcher or default_fetcher
        pages = []
        for _ in range(max(1, rounds) if queries else 0):
            result = fetch(queries, cfg, workdir)
            run["tokens"] += int(result.get("tokens") or 0)
            if result.get("cost") is not None:
                run["cost"] = (run["cost"] or 0) + float(result["cost"])
            if result.get("error"):
                run["errors"].append(result["error"])
            pages.extend(result.get("pages") or [])
        pages = pages[: int(cfg["web"].get("max_pages_per_round") or 12)]
        candidates.extend(judge_web_pages(pages, doc, workdir, judge_fn=judge_fn))

    if want_test:
        candidates.extend(collect_test_candidates(cfg, workdir))

    # Normalize, require evidence, dedupe
    normalized, dropped = [], []
    seen = existing_fingerprints()
    for raw in candidates:
        c = normalize_candidate(raw)
        if not c:
            dropped.append({**(raw if isinstance(raw, dict) else {}), "dropReason": "missing_title_or_evidence"})
            continue
        if c["fingerprint"] in seen:
            dropped.append({**c, "dropReason": "duplicate"})
            continue
        seen.add(c["fingerprint"])
        normalized.append(c)

    kept, dropped_a = filter_by_autonomy(normalized, level)
    dropped.extend(dropped_a)
    kept, dropped_c = apply_weekly_cap(kept, cap)
    dropped.extend(dropped_c)

    proposed = []
    if not dry_run and level > 0:
        for c in kept:
            try:
                card = propose_signal_card(c, workdir)
                proposed.append(card["id"])
                # Never start a run here — invariant.
                assert card.get("column") == "signals"
                assert card.get("approveSpec") is True
            except (ValueError, AssertionError) as e:
                dropped.append({**c, "dropReason": str(e)})
    else:
        proposed = [c["fingerprint"] for c in kept] if dry_run else []
        if level == 0:
            dropped.extend([{**c, "dropReason": "autonomy_level_0_observe_only"} for c in kept])
            kept = []

    run["finishedAt"] = now()
    run["proposed"] = proposed
    run["dropped"] = [{"fingerprint": d.get("fingerprint"), "title": d.get("title"), "reason": d.get("dropReason")} for d in dropped]
    run["candidateCount"] = len(candidates)
    run["keptCount"] = len(kept)
    log_path = RUN_LOGS / f"{run['id']}.json"
    write_json(log_path, run)
    return {
        "ok": True,
        "run": run,
        "log": str(log_path),
        "proposed": proposed,
        "dropped": run["dropped"],
        "dryRun": dry_run,
        "autonomyLevel": level,
    }


def list_signal_runs(limit=20):
    RUN_LOGS.mkdir(parents=True, exist_ok=True)
    files = sorted(RUN_LOGS.glob("sigrun-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    out = []
    for f in files:
        d = read_json(f)
        if isinstance(d, dict):
            out.append({
                "id": d.get("id"), "startedAt": d.get("startedAt"), "finishedAt": d.get("finishedAt"),
                "workdir": d.get("workdir"), "proposed": len(d.get("proposed") or []),
                "dropped": len(d.get("dropped") or []), "tokens": d.get("tokens"), "cost": d.get("cost"),
                "source": d.get("source"), "mode": d.get("mode"), "path": str(f),
            })
    return out


def schedule_due(workdir, cfg=None, last_run_at=None):
    """Whether a cockpit-side tick should run for this workdir."""
    cfg = cfg or load_config(workdir)["config"]
    interval = int((cfg.get("schedule") or {}).get("cockpit_interval_seconds") or 86400)
    if last_run_at is None:
        runs = [r for r in list_signal_runs(5) if r.get("workdir") == str(pathlib.Path(workdir).resolve())]
        last_run_at = runs[0]["startedAt"] if runs else 0
    return (now() - int(last_run_at or 0)) >= interval


def cockpit_scheduler_tick(workdirs):
    """Run due signal rounds for configured projects. Called from the cockpit."""
    results = []
    for wd in workdirs or []:
        try:
            loaded = load_config(wd)
            if not loaded.get("exists") or not loaded["config"].get("enabled", True):
                continue
            if not schedule_due(wd, loaded["config"]):
                continue
            results.append(run_signals(wd, source="all"))
        except Exception as e:  # noqa: BLE001
            results.append({"ok": False, "workdir": wd, "error": str(e)})
    return results


# --- CLI ---------------------------------------------------------------------

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--workdir", default=".", help="project root")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("validate-config", help="validate .factory/signals.yaml")
    sub.add_parser("example-config", help="print an example signals.yaml")
    run = sub.add_parser("run", help="collect and propose signals")
    run.add_argument("--source", choices=["web", "test", "all"], default="all")
    run.add_argument("--dry-run", action="store_true")
    sub.add_parser("list", help="list recent signal runs")
    dis = sub.add_parser("dismiss", help="dismiss a signal card")
    dis.add_argument("--id", required=True)
    dis.add_argument("--reason", required=True)
    sub.add_parser("schedule-tick", help="run if cockpit interval elapsed")

    args = p.parse_args(argv)
    workdir = pathlib.Path(args.workdir).resolve()

    if args.cmd == "example-config":
        print(example_config_text())
        return 0
    if args.cmd == "validate-config":
        loaded = load_config(workdir)
        err = loaded.get("errors") or validate_config(loaded["config"])
        print(json.dumps({"path": loaded["path"], "exists": loaded["exists"], "errors": err}, indent=1))
        return 0 if not err else 2
    if args.cmd == "run":
        out = run_signals(workdir, source=args.source, dry_run=args.dry_run)
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0 if out.get("ok") else 2
    if args.cmd == "list":
        print(json.dumps(list_signal_runs(), ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "dismiss":
        print(json.dumps(dismiss_signal(args.id, args.reason), ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "schedule-tick":
        out = cockpit_scheduler_tick([str(workdir)])
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
