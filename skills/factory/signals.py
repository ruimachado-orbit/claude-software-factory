#!/usr/bin/env python3
"""Controlled improvement-signal discovery for Factory.

`/factory signals` (and this CLI) collect candidates from configured **routines**
(seeds → optional hops → comparison against our product), judge them against the
project constitution, and place accepted signals on the Planning board
**Signals** column. Signals never start runs. Cards that originate from signals
always force `--approve-spec`.

Factory 2.2: multiple named routines in `.factory/signals.yaml`. A 2.1 single
config is migrated in-memory to a routine named `default`.

Commands:
  signals.py validate-config [--workdir DIR]
  signals.py run [--workdir DIR] [--source web|test|all] [--routine NAME] [--dry-run]
  signals.py list [--workdir DIR]
  signals.py dismiss --id ID --reason TEXT [--workdir DIR]
  signals.py schedule-tick [--workdir DIR]
  signals.py routines list|validate|run <name> [--dry-run] [--workdir DIR]
"""
from __future__ import annotations

import argparse, copy, hashlib, json, os, pathlib, re, secrets, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board
import constitution as const

CLAUDE = pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude")
HOME = pathlib.Path(os.environ.get("FACTORY_HOME") or CLAUDE / "factory")
SIGNALS_HOME = HOME / "signals"
DISMISSED = SIGNALS_HOME / "dismissed.json"
RUN_LOGS = SIGNALS_HOME / "runs"
ROUTINES_STATE = SIGNALS_HOME / "routines-state.json"
LOCK = board.LOCK

# Autonomy: 0 observe, 1 improvements/fixes, 2 + features, 3 + modules
AUTONOMY_TYPES = {
    0: frozenset(),
    1: frozenset({"fix", "improvement", "regression", "security", "performance", "accessibility", "cost"}),
    2: frozenset({"fix", "improvement", "regression", "security", "performance", "accessibility", "cost", "feature"}),
    3: frozenset({"fix", "improvement", "regression", "security", "performance", "accessibility", "cost", "feature", "module"}),
}
SIGNAL_TYPES = frozenset().union(*AUTONOMY_TYPES.values()) | frozenset({"observation"})

DEFAULT_SEEDS = {
    "github_trending": {"languages": [], "topics": []},
    "github_top_repos": {"languages": [], "topics": [], "min_stars": 1000, "window": "month"},
    "watch_repos": [],
    "accounts": [],
    "competitors": [],
    "urls": [],
    "keywords": [],
}

DEFAULT_ROUTINE = {
    "enabled": True,
    "paused": False,
    "cadence": {"cron": "0 9 * * 1", "interval_seconds": 86400},
    "seeds": copy.deepcopy(DEFAULT_SEEDS),
    "comparison": {"target": "self"},
    "divergence": 0,
    "max_duration_seconds": 1200,
    "token_budget": 50000,
    "usd_budget": None,
    "max_rounds": 1,
    "max_queries_per_round": 8,
    "max_pages_per_round": 12,
    "max_autonomy": None,
    "domain_allowlist": [],
    "domain_denylist": [],
    "web_enabled": True,
    "test": {
        "enabled": True,
        "functional": [],
        "non_functional": [],
        "behavioural": [],
    },
}

# Legacy 2.1 top-level shape (kept for migration / example merge).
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
    "routines": {},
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


def _deep_merge(base, override):
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _routine_from_legacy(cfg):
    """Turn a 2.1 flat web/test/schedule config into a single `default` routine."""
    web = cfg.get("web") or {}
    test = cfg.get("test") or {}
    sched = cfg.get("schedule") or {}
    seeds = copy.deepcopy(DEFAULT_SEEDS)
    trending = web.get("github_trending") or {}
    seeds["github_trending"] = {
        "languages": list(trending.get("languages") or []),
        "topics": list(trending.get("topics") or []),
    }
    seeds["watch_repos"] = list(web.get("watch_repos") or [])
    seeds["accounts"] = list(web.get("accounts") or [])
    seeds["competitors"] = list(web.get("competitors") or [])
    seeds["keywords"] = list(web.get("keywords") or [])
    seeds["urls"] = list(web.get("urls") or [])
    top = web.get("github_top_repos") or {}
    if top:
        seeds["github_top_repos"] = _deep_merge(DEFAULT_SEEDS["github_top_repos"], top)
    routine = copy.deepcopy(DEFAULT_ROUTINE)
    routine.update({
        "enabled": bool(cfg.get("enabled", True)) and bool(web.get("enabled", True) or test.get("enabled", True)),
        "paused": False,
        "cadence": {
            "cron": sched.get("cron") or "0 9 * * 1",
            "interval_seconds": int(sched.get("cockpit_interval_seconds") or 86400),
        },
        "seeds": seeds,
        "comparison": {"target": "self"},
        "divergence": int(web.get("divergence") or 0),
        "max_duration_seconds": int(web.get("max_duration_seconds") or 1200),
        "token_budget": web.get("token_budget", 50000),
        "usd_budget": web.get("usd_budget"),
        "max_rounds": int(web.get("max_rounds") or 1),
        "max_queries_per_round": int(web.get("max_queries_per_round") or 8),
        "max_pages_per_round": int(web.get("max_pages_per_round") or 12),
        "max_autonomy": web.get("max_autonomy"),
        "domain_allowlist": list(web.get("domain_allowlist") or []),
        "domain_denylist": list(web.get("domain_denylist") or []),
        "web_enabled": bool(web.get("enabled", True)),
        "test": {
            "enabled": bool(test.get("enabled", True)),
            "functional": list(test.get("functional") or []),
            "non_functional": list(test.get("non_functional") or []),
            "behavioural": list(test.get("behavioural") or []),
        },
    })
    return routine


def normalize_routine(name, raw):
    raw = raw if isinstance(raw, dict) else {}
    r = _deep_merge(DEFAULT_ROUTINE, raw)
    # Accept legacy nested `web` / `schedule` inside a routine blob.
    if "web" in raw and isinstance(raw["web"], dict):
        web = raw["web"]
        for k in ("max_rounds", "max_queries_per_round", "max_pages_per_round",
                  "token_budget", "usd_budget", "domain_allowlist", "domain_denylist", "divergence",
                  "max_duration_seconds", "max_autonomy"):
            if k in web:
                r[k] = web[k]
        if "enabled" in web:
            r["web_enabled"] = bool(web["enabled"])
        seeds = r["seeds"]
        if web.get("github_trending"):
            seeds["github_trending"] = _deep_merge(seeds["github_trending"], web["github_trending"])
        if web.get("github_top_repos"):
            seeds["github_top_repos"] = _deep_merge(seeds["github_top_repos"], web["github_top_repos"])
        for k in ("watch_repos", "accounts", "competitors", "keywords", "urls"):
            if k in web:
                seeds[k] = list(web[k] or [])
    if "schedule" in raw and isinstance(raw["schedule"], dict):
        sch = raw["schedule"]
        r["cadence"] = {
            "cron": sch.get("cron") or r["cadence"].get("cron"),
            "interval_seconds": int(
                sch.get("interval_seconds")
                or sch.get("cockpit_interval_seconds")
                or r["cadence"].get("interval_seconds")
                or 86400
            ),
        }
    r["name"] = str(name)
    r["divergence"] = max(0, min(3, int(r.get("divergence") or 0)))
    r["max_duration_seconds"] = max(30, int(r.get("max_duration_seconds") or 1200))
    if r.get("max_autonomy") is not None:
        r["max_autonomy"] = max(0, min(3, int(r["max_autonomy"])))
    return r


def migrate_config(data):
    """Return normalised config with routines. Marks `_migratedFrom` when 2.1 shape was used."""
    data = data if isinstance(data, dict) else {}
    out = _deep_merge(DEFAULT_CONFIG, {k: v for k, v in data.items() if k != "routines"})
    routines_in = data.get("routines")
    migrated = False
    routines = {}
    if isinstance(routines_in, dict) and routines_in:
        for name, raw in routines_in.items():
            routines[str(name)] = normalize_routine(name, raw)
    else:
        # 2.1 single config → default routine (in-memory; file unchanged until save).
        routines["default"] = normalize_routine("default", _routine_from_legacy(out))
        migrated = True
    out["routines"] = routines
    out["_migratedFrom"] = "2.1-flat" if migrated else None
    return out


def load_config(workdir):
    path = config_path(workdir)
    if not path.is_file():
        cfg = migrate_config({})
        return {"path": str(path), "config": cfg, "exists": False, "errors": validate_config(cfg)}
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        data = json.loads(text)
    else:
        data = const.parse_simple_yaml(text)
    if not isinstance(data, dict):
        raise ValueError("signals config must be a mapping")
    cfg = migrate_config(data)
    errors = validate_config(cfg)
    return {"path": str(path), "config": cfg, "exists": True, "errors": errors, "raw": data}


def list_routines(workdir, include_yaml=False):
    loaded = load_config(workdir)
    cfg = loaded["config"]
    state = routines_state()
    out = []
    for name, r in (cfg.get("routines") or {}).items():
        st = (state.get("routines") or {}).get(name) or {}
        out.append({
            "name": name,
            "enabled": bool(r.get("enabled", True)),
            "paused": bool(r.get("paused")),
            "divergence": r.get("divergence"),
            "max_duration_seconds": r.get("max_duration_seconds"),
            "token_budget": r.get("token_budget"),
            "usd_budget": r.get("usd_budget"),
            "max_autonomy": r.get("max_autonomy"),
            "cadence": r.get("cadence"),
            "seeds": {
                "trending_langs": len(((r.get("seeds") or {}).get("github_trending") or {}).get("languages") or []),
                "top_repos_topics": len(((r.get("seeds") or {}).get("github_top_repos") or {}).get("topics") or []),
                "keywords": len((r.get("seeds") or {}).get("keywords") or []),
                "watch_repos": len((r.get("seeds") or {}).get("watch_repos") or []),
                "urls": len((r.get("seeds") or {}).get("urls") or []),
            },
            "lastRunAt": st.get("lastRunAt"),
            "lastRunId": st.get("lastRunId"),
            "migratedDefault": loaded["config"].get("_migratedFrom") == "2.1-flat" and name == "default",
        })
    result = {"path": loaded["path"], "exists": loaded["exists"], "errors": loaded.get("errors") or [],
              "migratedFrom": cfg.get("_migratedFrom"), "routines": out}
    if include_yaml:
        try:
            result["yaml"] = dump_routines_yaml(cfg) if (cfg.get("routines") or loaded.get("exists")) else example_config_text()
        except Exception:  # noqa: BLE001
            result["yaml"] = example_config_text()
    return result


def get_routine(workdir, name):
    loaded = load_config(workdir)
    routines = loaded["config"].get("routines") or {}
    if name not in routines:
        raise KeyError(f"routine not found: {name}")
    return routines[name], loaded


def validate_routine(name, routine):
    errors = []
    if not isinstance(routine, dict):
        return [f"routine {name}: must be a mapping"]
    for key in ("max_rounds", "max_queries_per_round", "max_pages_per_round", "divergence",
                "max_duration_seconds"):
        val = routine.get(key, 0)
        if not isinstance(val, int) or val < 0:
            errors.append(f"routine {name}: {key} must be a non-negative integer")
    if int(routine.get("max_rounds") or 0) > 5:
        errors.append(f"routine {name}: max_rounds hard cap is 5")
    if int(routine.get("max_queries_per_round") or 0) > 20:
        errors.append(f"routine {name}: max_queries_per_round hard cap is 20")
    if int(routine.get("max_pages_per_round") or 0) > 40:
        errors.append(f"routine {name}: max_pages_per_round hard cap is 40")
    if int(routine.get("divergence") or 0) > 3:
        errors.append(f"routine {name}: divergence must be 0-3")
    if int(routine.get("max_duration_seconds") or 0) < 30:
        errors.append(f"routine {name}: max_duration_seconds must be >= 30")
    if routine.get("max_autonomy") is not None:
        try:
            lvl = int(routine["max_autonomy"])
            if lvl < 0 or lvl > 3:
                errors.append(f"routine {name}: max_autonomy must be 0-3")
        except (TypeError, ValueError):
            errors.append(f"routine {name}: max_autonomy must be an integer 0-3")
    seeds = routine.get("seeds") or {}
    if not isinstance(seeds, dict):
        errors.append(f"routine {name}: seeds must be a mapping")
    else:
        for key in ("watch_repos", "accounts", "competitors", "keywords", "urls"):
            if key in seeds and not isinstance(seeds[key], list):
                errors.append(f"routine {name}: seeds.{key} must be a list")
        for block in ("github_trending", "github_top_repos"):
            if block in seeds and seeds[block] is not None and not isinstance(seeds[block], dict):
                errors.append(f"routine {name}: seeds.{block} must be a mapping")
        top = seeds.get("github_top_repos") or {}
        if isinstance(top, dict) and "min_stars" in top:
            try:
                if int(top["min_stars"]) < 0:
                    errors.append(f"routine {name}: seeds.github_top_repos.min_stars must be >= 0")
            except (TypeError, ValueError):
                errors.append(f"routine {name}: seeds.github_top_repos.min_stars must be an integer")
        if isinstance(top, dict) and top.get("window") not in (None, "day", "week", "month", "year"):
            errors.append(f"routine {name}: seeds.github_top_repos.window must be day|week|month|year")
    cadence = routine.get("cadence") or {}
    if "interval_seconds" in cadence:
        n = cadence["interval_seconds"]
        if not isinstance(n, int) or n < 60:
            errors.append(f"routine {name}: cadence.interval_seconds must be an integer >= 60")
    comparison = routine.get("comparison") or {}
    if not isinstance(comparison, dict):
        errors.append(f"routine {name}: comparison must be a mapping")
    else:
        target = comparison.get("target", "self")
        if target not in ("self", "repo", "product") and not isinstance(target, str):
            errors.append(f"routine {name}: comparison.target invalid")
    test = routine.get("test") or {}
    for key in ("functional", "non_functional", "behavioural"):
        if key in test and not isinstance(test[key], list):
            errors.append(f"routine {name}: test.{key} must be a list")
        for i, item in enumerate(test.get(key) or []):
            if isinstance(item, str):
                continue
            if not isinstance(item, dict) or not item.get("command"):
                errors.append(f"routine {name}: test.{key}[{i}] needs a command")
    for key in ("domain_allowlist", "domain_denylist"):
        if key in routine and not isinstance(routine[key], list):
            errors.append(f"routine {name}: {key} must be a list")
    return errors


def validate_config(cfg):
    errors = []
    if not isinstance(cfg, dict):
        return ["config must be a mapping"]
    routines = cfg.get("routines")
    if not isinstance(routines, dict) or not routines:
        # Allow validating pre-migration shapes by migrating first.
        if any(k in cfg for k in ("web", "test", "schedule")):
            return validate_config(migrate_config(cfg))
        return ["config needs at least one routine (or a legacy 2.1 web/test block)"]
    for name, routine in routines.items():
        errors.extend(validate_routine(name, routine))
    return errors


def example_config_text():
    return """# Factory signals config — copy to .factory/signals.yaml and edit.
# Factory 2.3: named routines. A 2.1 flat web/test/schedule file still loads as
# routine "default" automatically (read-compatible; save writes the routines form).

enabled: true

routines:
  # Feature inspiration: GitHub top repos vs our product.
  github-top-vs-us:
    enabled: true
    paused: false
    cadence:
      cron: "0 9 * * 1"
      interval_seconds: 86400
    seeds:
      github_trending:
        languages: [python, javascript]
        topics: [developer-tools, agents]
      github_top_repos:
        languages: [python]
        topics: [developer-tools]
        min_stars: 5000
        window: month
      watch_repos: []
      accounts: []
      competitors:
        - cursor.com
      urls: []
      keywords:
        - "acceptance tests agent"
        - "spec driven development"
    # comparison.target self → frame signals as what they have that we lack.
    # Optionally: target: product, description: "…", repo: "owner/other"
    comparison:
      target: self
    # divergence: 0 seeds only; 1 follow seed links; 2 related; 3 open (allowlist)
    divergence: 1
    max_duration_seconds: 1200
    token_budget: 50000
    usd_budget: null
    max_rounds: 1
    max_queries_per_round: 8
    max_pages_per_round: 12
    # max_autonomy is capped further by constitution autonomy_level
    max_autonomy: 2
    domain_allowlist:
      - github.com
      - docs.anthropic.com
    domain_denylist: []
    web_enabled: true
    test:
      enabled: false
      functional: []
      non_functional: []
      behavioural: []

  product-tests:
    enabled: true
    paused: false
    cadence:
      cron: "0 */6 * * *"
      interval_seconds: 21600
    seeds:
      github_trending:
        languages: []
        topics: []
      github_top_repos:
        languages: []
        topics: []
        min_stars: 1000
        window: month
      watch_repos: []
      accounts: []
      competitors: []
      urls: []
      keywords: []
    comparison:
      target: self
    divergence: 0
    max_duration_seconds: 600
    token_budget: 10000
    web_enabled: false
    max_autonomy: 1
    test:
      enabled: true
      functional:
        - command: "python3 -m unittest discover -s skills/factory/tests -q"
          name: unit
      non_functional:
        - command: "python3 skills/factory/evals/evals.py gate --min-pass-rate 1.0"
          name: grader-integrity
          kind: cost
      behavioural: []
"""


def dump_routines_yaml(cfg):
    """Serialize routines-oriented config to a simple YAML string (stdlib only)."""
    lines = ["# Written by Factory cockpit / signals.py — routines form (2.2).", "enabled: true", "", "routines:"]

    def emit_list(key, items, indent):
        pad = " " * indent
        if not items:
            lines.append(f"{pad}{key}: []")
            return
        lines.append(f"{pad}{key}:")
        for it in items:
            if isinstance(it, dict):
                first = True
                for ik, iv in it.items():
                    prefix = "- " if first else "  "
                    first = False
                    if isinstance(iv, list):
                        lines.append(f"{pad}  {prefix}{ik}: [{', '.join(json.dumps(x) if isinstance(x, str) else str(x) for x in iv)}]")
                    elif isinstance(iv, str):
                        lines.append(f"{pad}  {prefix}{ik}: {json.dumps(iv)}")
                    else:
                        lines.append(f"{pad}  {prefix}{ik}: {json.dumps(iv) if iv is None or isinstance(iv, bool) else iv}")
            else:
                lines.append(f"{pad}  - {json.dumps(it) if isinstance(it, str) else it}")

    for name, r in (cfg.get("routines") or {}).items():
        lines.append(f"  {name}:")
        lines.append(f"    enabled: {'true' if r.get('enabled', True) else 'false'}")
        lines.append(f"    paused: {'true' if r.get('paused') else 'false'}")
        cad = r.get("cadence") or {}
        lines.append("    cadence:")
        lines.append(f"      cron: {json.dumps(cad.get('cron') or '0 9 * * 1')}")
        lines.append(f"      interval_seconds: {int(cad.get('interval_seconds') or 86400)}")
        seeds = r.get("seeds") or {}
        lines.append("    seeds:")
        for block in ("github_trending", "github_top_repos"):
            b = seeds.get(block) or {}
            lines.append(f"      {block}:")
            for k, v in b.items():
                if isinstance(v, list):
                    lines.append(f"        {k}: [{', '.join(str(x) for x in v)}]")
                elif isinstance(v, str):
                    lines.append(f"        {k}: {v}")
                else:
                    lines.append(f"        {k}: {v}")
        for key in ("watch_repos", "accounts", "competitors", "urls", "keywords"):
            emit_list(key, seeds.get(key) or [], 6)
        comp = r.get("comparison") or {"target": "self"}
        lines.append("    comparison:")
        for k, v in comp.items():
            if isinstance(v, str):
                lines.append(f"      {k}: {json.dumps(v) if (' ' in v or ':' in v) else v}")
            else:
                lines.append(f"      {k}: {json.dumps(v)}")
        for k in ("divergence", "max_duration_seconds", "token_budget", "max_rounds",
                  "max_queries_per_round", "max_pages_per_round"):
            if r.get(k) is not None:
                lines.append(f"    {k}: {r[k]}")
        if r.get("usd_budget") is None:
            lines.append("    usd_budget: null")
        else:
            lines.append(f"    usd_budget: {r['usd_budget']}")
        if r.get("max_autonomy") is not None:
            lines.append(f"    max_autonomy: {r['max_autonomy']}")
        else:
            lines.append("    max_autonomy: null")
        emit_list("domain_allowlist", r.get("domain_allowlist") or [], 4)
        emit_list("domain_denylist", r.get("domain_denylist") or [], 4)
        lines.append(f"    web_enabled: {'true' if r.get('web_enabled', True) else 'false'}")
        test = r.get("test") or {}
        lines.append("    test:")
        lines.append(f"      enabled: {'true' if test.get('enabled', True) else 'false'}")
        for key in ("functional", "non_functional", "behavioural"):
            emit_list(key, test.get(key) or [], 6)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def save_config(workdir, cfg):
    """Write routines-form YAML. Validates first."""
    normalised = migrate_config({"routines": cfg.get("routines") or {}, "enabled": cfg.get("enabled", True)})
    errors = validate_config(normalised)
    if errors:
        raise ValueError("; ".join(errors))
    path = config_path(workdir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_routines_yaml(normalised), encoding="utf-8")
    return {"path": str(path), "errors": [], "routines": list((normalised.get("routines") or {}).keys())}


def set_routine_paused(workdir, name, paused):
    loaded = load_config(workdir)
    if name not in (loaded["config"].get("routines") or {}):
        raise KeyError(f"routine not found: {name}")
    # Prefer editing raw routines if present; else materialise migrated default.
    raw = loaded.get("raw") or {}
    if not isinstance(raw.get("routines"), dict):
        cfg = loaded["config"]
    else:
        cfg = migrate_config(raw)
    cfg["routines"][name]["paused"] = bool(paused)
    return save_config(workdir, cfg)


def upsert_routine(workdir, name, routine_body):
    loaded = load_config(workdir)
    raw = loaded.get("raw") or {}
    cfg = migrate_config(raw if isinstance(raw.get("routines"), dict) else loaded["config"])
    cfg["routines"][str(name)] = normalize_routine(name, routine_body)
    return save_config(workdir, cfg)


def routines_state():
    ROUTINES_STATE.parent.mkdir(parents=True, exist_ok=True)
    data = read_json(ROUTINES_STATE, {"routines": {}})
    if not isinstance(data, dict):
        data = {"routines": {}}
    data.setdefault("routines", {})
    return data


def remember_routine_run(name, run_id, started_at):
    st = routines_state()
    st["routines"][name] = {"lastRunAt": started_at, "lastRunId": run_id}
    write_json(ROUTINES_STATE, st)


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
    store["items"] = store["items"][-500:]
    save_dismissed(store)
    return store["items"][-1]


def existing_fingerprints(workdir=None):
    fps = set()
    for card in board.list_cards():
        if card.get("column") == "signals" or card.get("fromSignal"):
            fp = card.get("fingerprint") or fingerprint(card.get("title"), card.get("summary") or card.get("specPreview"), card.get("evidence"))
            fps.add(fp)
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


def _same_workdir(a, b):
    if not a or not b:
        return False
    try:
        return str(pathlib.Path(a).resolve()) == str(pathlib.Path(b).resolve())
    except (OSError, RuntimeError, ValueError):
        return str(a) == str(b)


def signals_this_week(cards=None, workdir=None):
    """Count auto-discovered signals created in the last 7 days.

    When ``workdir`` is set, only cards for that project/workdir count — the
    weekly cap is per project, not across the whole board.
    """
    week_ago = now() - 7 * 86400
    cards = cards if cards is not None else board.list_cards()
    n = 0
    for c in cards:
        tags = c.get("tags") or []
        if "auto-discovered" not in tags:
            continue
        if int(c.get("createdAt") or 0) < week_ago:
            continue
        if workdir is not None and not _same_workdir(c.get("workdir"), workdir):
            continue
        n += 1
    return n


def apply_weekly_cap(candidates, cap, already=None, workdir=None):
    already = signals_this_week(workdir=workdir) if already is None else already
    room = max(0, int(cap) - int(already))
    if room <= 0:
        return [], [{**c, "dropReason": "weekly_cap"} for c in candidates]
    return candidates[:room], [{**c, "dropReason": "weekly_cap"} for c in candidates[room:]]


def effective_autonomy(constitution_level, routine):
    """Routine max_autonomy capped by constitution autonomy_level."""
    level = max(0, min(3, int(constitution_level)))
    cap = routine.get("max_autonomy")
    if cap is None:
        return level
    return max(0, min(level, int(cap)))


# --- Domain policy / hops ----------------------------------------------------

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


_GH_REPO_RE = re.compile(
    r"^https?://(?:www\.)?github\.com/[^/]+/[^/#?]+/?(?:[?#].*)?$",
    re.IGNORECASE,
)
_GH_SEARCHISH_RE = re.compile(
    r"github\.com/(?:topics|search|trending)(?:/|$|\?)",
    re.IGNORECASE,
)
_SEARCH_SEED_KINDS = frozenset({"github_trending", "github_topic", "github_top", "keyword"})


def is_github_repo_url(url):
    u = str(url or "").strip()
    if not u or _GH_SEARCHISH_RE.search(u):
        return False
    if "/topics/" in u or "/search" in u or "/trending" in u:
        return False
    return bool(_GH_REPO_RE.match(u.split("#")[0].rstrip("/")))


def is_seed_result_url(url):
    """True for topic/search/trending listing pages (hop 0 seeds)."""
    u = str(url or "").strip()
    return bool(_GH_SEARCHISH_RE.search(u))


def normalize_page(page, default_hop=0, default_path=None):
    if not isinstance(page, dict):
        return None
    url = str(page.get("url") or "").strip()
    if not url:
        return None
    try:
        hop = int(page.get("hop") if page.get("hop") is not None else default_hop)
    except (TypeError, ValueError):
        hop = default_hop
    hop = max(0, hop)
    path = page.get("hopPath") or default_path or [f"seed:{url}"]
    if isinstance(path, str):
        path = [path]
    path = [str(p) for p in path][:12]
    return {
        "url": url,
        "title": str(page.get("title") or "")[:200],
        "snippet": str(page.get("snippet") or "")[:1000],
        "hop": hop,
        "hopPath": path,
    }


def _urls_match(a, b):
    def norm(u):
        u = str(u or "").strip().rstrip("/")
        return re.sub(r"^https?://(www\.)?", "", u, flags=re.I).lower()
    return bool(a and b and norm(a) == norm(b))


def recompute_hops(pages, queries=None):
    """Correct hop / hopPath for pages reached from topic/search seeds.

    Prefer hopPath length when multi-step. Linked github.com/owner/repo pages
    from topic/trending/top seeds are at least hop 1 (models often claim 0).
    Keyword seeds may list repos directly as hop 0.
    """
    queries = queries or []
    kinds = {q.get("kind") for q in queries}
    listing_seeds = bool(kinds & {"github_trending", "github_topic", "github_top"})
    seed_label = None
    for q in queries:
        if q.get("seed"):
            seed_label = f"seed:{q['seed']}"
            break
    if not seed_label and queries:
        seed_label = f"seed:{(queries[0].get('kind') or 'search')}"
    out = []
    for raw in pages or []:
        p = normalize_page(raw)
        if not p:
            continue
        path = list(p.get("hopPath") or [])
        url = p["url"]
        if len(path) >= 2:
            hop = min(3, len(path) - 1)
        elif listing_seeds and is_github_repo_url(url) and not is_seed_result_url(url):
            # Topic/trending/top seeds are listing pages; a repo URL is a link.
            base = seed_label or (path[0] if path else "seed:search")
            if path and path[0].startswith("seed:") and not is_github_repo_url(path[0][5:]):
                base = path[0]
            path = [base, f"link:{url}"]
            hop = 1
        else:
            hop = min(3, max(0, int(p.get("hop") or 0)))
            if not path:
                path = [f"seed:{url}"]
            # Keyword (or other) seed: if hopPath points at a different URL than
            # this page, treat as a follow link.
            if (
                len(path) == 1
                and path[0].startswith("seed:")
                and is_github_repo_url(url)
                and not _urls_match(path[0][5:], url)
                and not is_seed_result_url(path[0][5:])
            ):
                # seed:keyword:demo vs repo URL → still hop 0 (seed label, not a URL)
                seed_body = path[0][5:]
                if "://" in seed_body and is_github_repo_url(seed_body):
                    path = [seed_label or path[0], f"link:{url}"]
                    hop = 1
            if len(path) >= 2:
                hop = min(3, len(path) - 1)
        p["hop"] = hop
        p["hopPath"] = path[:12]
        out.append(p)
    return out


def enforce_divergence(pages, divergence, allowlist, denylist):
    """Drop pages beyond divergence hop or outside domain policy. Record reasons."""
    kept, dropped = [], []
    limit = max(0, min(3, int(divergence)))
    for raw in pages or []:
        p = normalize_page(raw)
        if not p:
            dropped.append({"page": raw, "reason": "missing_url"})
            continue
        if p["hop"] > limit:
            dropped.append({**p, "reason": f"hop_{p['hop']}_above_divergence_{limit}"})
            continue
        if limit < 3 and p["hop"] >= 3:
            dropped.append({**p, "reason": "hop3_requires_divergence_3"})
            continue
        if not url_allowed(p["url"], allowlist, denylist):
            dropped.append({**p, "reason": "domain_blocked"})
            continue
        # Open exploration (hop 3) requires allowlist membership explicitly.
        if p["hop"] >= 3 and not allowlist:
            dropped.append({**p, "reason": "hop3_requires_domain_allowlist"})
            continue
        kept.append(p)
    return kept, dropped


class BudgetClock:
    """Wall-clock + token/$ budget tracker for a routine run."""

    def __init__(self, max_duration_seconds, token_budget, usd_budget):
        self.started = time.monotonic()
        self.deadline = self.started + max(30, int(max_duration_seconds or 1200))
        self.token_budget = int(token_budget) if token_budget not in (None, "") else None
        self.usd_budget = float(usd_budget) if usd_budget not in (None, "") else None
        self.tokens = 0
        self.usage = {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0, "spend": 0, "total": 0}
        self.cost = 0.0
        self.cost_known = False
        self.stop_reason = None

    def remaining(self):
        return max(0.0, self.deadline - time.monotonic())

    def timed_out(self):
        return time.monotonic() >= self.deadline

    def budget_exhausted(self):
        # Cost is the primary budget metric when known; tokens are secondary.
        if self.usd_budget is not None and self.cost_known and self.cost >= self.usd_budget:
            return "usd_budget"
        if self.token_budget is not None and self.tokens >= self.token_budget:
            return "token_budget"
        return None

    def add_usage(self, tokens=0, cost=None, breakdown=None):
        self.tokens += int(tokens or 0)
        if breakdown and isinstance(breakdown, dict):
            for k in ("input", "output", "cache_read", "cache_creation", "spend", "total"):
                if k in breakdown:
                    self.usage.setdefault(k, 0)
                    try:
                        self.usage[k] += int(breakdown.get(k) or 0)
                    except (TypeError, ValueError):
                        pass
        if cost is not None:
            try:
                self.cost += float(cost)
                self.cost_known = True
            except (TypeError, ValueError):
                pass

    def check(self):
        if self.timed_out():
            self.stop_reason = self.stop_reason or "max_duration"
            return self.stop_reason
        why = self.budget_exhausted()
        if why:
            self.stop_reason = self.stop_reason or why
            return self.stop_reason
        return None


# --- Collectors --------------------------------------------------------------

def build_web_queries(routine):
    """Deterministic query plan from routine seeds (no network)."""
    seeds = routine.get("seeds") or {}
    queries = []
    trending = seeds.get("github_trending") or {}
    for lang in trending.get("languages") or []:
        queries.append({"kind": "github_trending", "q": f"GitHub trending {lang} repositories", "lang": lang, "hop": 0,
                        "seed": f"github_trending:{lang}"})
    for topic in trending.get("topics") or []:
        queries.append({"kind": "github_topic", "q": f"GitHub topic {topic} recent projects", "topic": topic, "hop": 0,
                        "seed": f"github_trending_topic:{topic}"})
    top = seeds.get("github_top_repos") or {}
    window = top.get("window") or "month"
    min_stars = int(top.get("min_stars") or 1000)
    for lang in top.get("languages") or []:
        queries.append({
            "kind": "github_top", "hop": 0, "seed": f"github_top:{lang}:{window}",
            "q": f"GitHub top starred {lang} repositories last {window} min stars {min_stars}",
            "lang": lang, "window": window, "min_stars": min_stars,
        })
    for topic in top.get("topics") or []:
        queries.append({
            "kind": "github_top_topic", "hop": 0, "seed": f"github_top_topic:{topic}:{window}",
            "q": f"GitHub top repositories topic:{topic} stars:>{min_stars} updated {window}",
            "topic": topic, "window": window, "min_stars": min_stars,
        })
    for repo in seeds.get("watch_repos") or []:
        queries.append({"kind": "watch_repo", "q": f"GitHub {repo} releases issues README changes", "repo": repo,
                        "hop": 0, "seed": f"watch_repo:{repo}"})
    for acct in seeds.get("accounts") or []:
        queries.append({"kind": "account", "q": f"recent posts or releases from {acct}", "account": acct,
                        "hop": 0, "seed": f"account:{acct}"})
    for site in seeds.get("competitors") or []:
        queries.append({"kind": "competitor", "q": f"product updates site:{site}", "site": site,
                        "hop": 0, "seed": f"competitor:{site}"})
    for url in seeds.get("urls") or []:
        queries.append({"kind": "url", "q": f"Fetch and summarise {url}", "url": url,
                        "hop": 0, "seed": f"url:{url}"})
    for kw in seeds.get("keywords") or []:
        queries.append({"kind": "keyword", "q": str(kw), "hop": 0, "seed": f"keyword:{kw}"})
    max_q = int(routine.get("max_queries_per_round") or 8)
    return queries[:max_q]


def comparison_brief(routine, workdir):
    comp = routine.get("comparison") or {"target": "self"}
    target = comp.get("target") or "self"
    parts = [
        "Frame every signal as a gap: what the seed/evidence has that WE lack "
        "(feature inspiration), not a generic news item."
    ]
    if target == "self" or target is True:
        readme = pathlib.Path(workdir) / "README.md"
        excerpt = ""
        if readme.is_file():
            excerpt = readme.read_text(encoding="utf-8", errors="replace")[:2500]
        parts.append("Comparison target: this project (README / constitution / code).")
        if excerpt:
            parts.append("README excerpt:\n" + excerpt)
        if comp.get("description"):
            parts.append("Product description: " + str(comp["description"])[:1500])
    else:
        if comp.get("repo"):
            parts.append(f"Comparison target repo: {comp['repo']}")
        if comp.get("description"):
            parts.append("Comparison product description: " + str(comp["description"])[:1500])
        else:
            parts.append("Comparison target: configured product/repo (see fields above).")
    return "\n".join(parts)


WEB_ALLOWED_TOOLS = "WebSearch,WebFetch"

# Phrases that mean non-interactive Claude denied or could not use web tools.
_WEB_TOOL_DENIAL_RE = re.compile(
    r"(?i)("
    r"permission.{0,40}den(?:y|ied|ial)"
    r"|den(?:y|ied|ial).{0,40}permission"
    r"|tool[s]?\s+(were\s+)?(not\s+)?(allowed|denied|blocked|unavailable|disabled)"
    r"|\b(websearch|webfetch|web_search|web_fetch|web\s*search|web\s*fetch)\b.{0,80}"
    r"(den(?:y|ied|ial)|not\s+allowed|blocked|requires?\s+approval|permission)"
    r"|(den(?:y|ied|ial)|not\s+allowed|blocked).{0,80}"
    r"\b(websearch|webfetch|web\s*search|web\s*fetch|web\s*tools?)\b"
    r"|i\s+(can'?t|cannot|am\s+unable\s+to)\s+(use\s+)?(web\s*)?(search|fetch)"
    r"|no\s+(web\s*)?(search|fetch)\s+tool"
    r")"
)
_WEB_UNAVAILABLE_RE = re.compile(
    r"(?i)\b(unable|could not|cannot|can'?t)\b.{0,80}\b(search|fetch|browse|access)\b"
)


def detect_web_tool_denial(text, pages, raw_result=None, stderr=None):
    """Return a clear error when web tools were denied or unused with 0 pages."""
    blob = "\n".join(x for x in [(text or ""), (stderr or "")] if x)
    if isinstance(raw_result, dict):
        # Claude Code JSON sometimes lists permission denials explicitly.
        for key in ("permission_denials", "denied_tools", "errors"):
            val = raw_result.get(key)
            if val:
                blob += "\n" + json.dumps(val, ensure_ascii=False)
        for key in ("is_error", "error"):
            if raw_result.get(key):
                blob += "\n" + str(raw_result.get(key))
    if pages:
        return None
    if _WEB_TOOL_DENIAL_RE.search(blob):
        return (
            "Web tools denied in non-interactive mode. "
            "Pass --allowedTools WebSearch,WebFetch (read-only). "
            "Signal run failed with 0 pages."
        )
    if _WEB_UNAVAILABLE_RE.search(blob):
        return (
            "Web search/fetch produced 0 pages (tools appear unavailable). "
            "Signal run failed."
        )
    return None


def default_fetcher(queries, routine, workdir, clock=None):
    """Ask local Claude Code to use web tools within hard limits. Pluggable for tests."""
    allow = routine.get("domain_allowlist") or []
    deny = routine.get("domain_denylist") or []
    max_pages = int(routine.get("max_pages_per_round") or 12)
    divergence = int(routine.get("divergence") or 0)
    binary = board.find_claude()
    if not binary:
        return {"pages": [], "error": "Claude Code CLI not found; web source skipped",
                "tokens": 0, "cost": None}
    if clock and clock.check():
        return {"pages": [], "error": None, "tokens": 0, "cost": None, "stopped": clock.stop_reason}
    system = (
        "You gather evidence for product improvement signals. "
        "Use WebSearch and WebFetch only (read-only). Stay inside the query list and domain policy. "
        "Tag every page with hop (0=seed result, 1=link from seed, 2=related repo/person/product, "
        "3=open exploration) and hopPath (list of seed/link steps). "
        f"Do not exceed divergence={divergence}. "
        "Return JSON only: {\"pages\":[{\"url\",\"title\",\"snippet\",\"hop\",\"hopPath\":[…]}]}."
    )
    timeout = 300
    if clock:
        timeout = max(30, min(300, int(clock.remaining())))
    prompt = (
        f"Working directory: {workdir}\n"
        f"Max pages: {max_pages}\n"
        f"Divergence level: {divergence}\n"
        f"Domain allowlist: {allow or 'any (except denylist)'}\n"
        f"Domain denylist: {deny or 'none'}\n"
        f"Queries (all hop 0 seeds):\n"
        + "\n".join(f"- [{q.get('seed')}] {q['q']}" for q in queries)
        + "\n\nCollect up to the page limit. Prefer primary sources. No speculation without a URL."
    )
    try:
        result = board.call_claude_print(
            prompt, cwd=str(workdir), system=system, timeout=timeout,
            with_usage=True, allowed_tools=WEB_ALLOWED_TOOLS,
        )
    except RuntimeError as e:
        err = str(e)
        denial = detect_web_tool_denial(err, [], stderr=err)
        return {
            "pages": [], "error": denial or err, "tokens": 0, "cost": None,
            "failed": bool(denial) or "allowedTools" in err or "permission" in err.lower(),
        }
    text = result["text"] if isinstance(result, dict) else str(result)
    tokens = int(result.get("tokens") or 0) if isinstance(result, dict) else 0
    cost = result.get("cost") if isinstance(result, dict) else None
    breakdown = result.get("usage_breakdown") if isinstance(result, dict) else None
    raw_result = result.get("raw_result") if isinstance(result, dict) else None
    # Also honour tokens claimed inside the model JSON if CLI usage missing.
    pages = _extract_json_pages(text)
    if tokens <= 0:
        try:
            data = json.loads(text) if text.strip().startswith("{") else None
            if isinstance(data, dict) and data.get("tokens"):
                tokens = int(data["tokens"])
        except (ValueError, TypeError):
            pass
    filtered = []
    for p in pages:
        np = normalize_page(p, default_hop=0, default_path=[p.get("seed") or "seed"] if isinstance(p, dict) else None)
        if not np:
            continue
        if not np.get("hopPath"):
            # Attach originating query seed when model omitted hopPath.
            np["hopPath"] = [f"seed:{np['url']}"]
        filtered.append(np)
    filtered = recompute_hops(filtered, queries)[: max_pages * 2]
    denial = detect_web_tool_denial(text, filtered, raw_result=raw_result)
    if denial:
        return {
            "pages": [], "error": denial, "tokens": tokens, "cost": cost,
            "usage_breakdown": breakdown, "failed": True, "raw": (text or "")[:2000],
        }
    return {
        "pages": filtered, "error": None, "tokens": tokens, "cost": cost,
        "usage_breakdown": breakdown, "raw": (text or "")[:2000],
    }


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


def collect_test_candidates(routine, workdir):
    """Run configured checks; failures become signal candidates with log evidence."""
    test = routine.get("test") or {}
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
                    "hop": 0,
                    "hopPath": [f"test:{name}"],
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
                    "hop": 0,
                    "hopPath": [f"test:{name}"],
                })
    return out


def judge_web_pages(pages, constitution, workdir, routine=None, judge_fn=None, clock=None):
    """Turn fetched pages into signal candidates. Requires evidence URLs."""
    if not pages:
        return [], {"tokens": 0, "cost": None}
    if judge_fn:
        judged = judge_fn(pages, constitution, workdir)
        return judged, {"tokens": 0, "cost": None}
    if clock and clock.check():
        return [], {"tokens": 0, "cost": None, "stopped": clock.stop_reason}
    binary = board.find_claude()
    articles = ", ".join(a["id"] for a in (constitution or {}).get("articles") or [])
    mission = ""
    if constitution and constitution.get("body"):
        mission = constitution["body"][:1500]
    brief = comparison_brief(routine or DEFAULT_ROUTINE, workdir)
    prompt = (
        "Propose improvement signals for this product from the evidence pages.\n"
        f"Workdir: {workdir}\nConstitution articles: {articles}\n"
        f"Constitution excerpt:\n{mission}\n\n{brief}\n\nPages:\n"
        + json.dumps(pages[:40], ensure_ascii=False, indent=1)
        + "\n\nReturn JSON only: {\"signals\":[{\"title\",\"summary\",\"evidence\":[urls],"
        "\"confidence\":0-1,\"type\":\"fix|improvement|feature|module|security|performance|"
        "accessibility|cost|regression\",\"constitutionArticles\":[\"2.4\"],"
        "\"hop\":N,\"hopPath\":[…]}]}. "
        "Every signal MUST include at least one evidence URL from the pages and preserve hop/hopPath. "
        "Cite constitution articles. Drop irrelevant items. Prefer gaps vs our product."
    )
    if not binary:
        return [{
            "title": (p.get("title") or "Web finding")[:120],
            "summary": (p.get("snippet") or "Evidence page captured during a signals round.")[:500],
            "evidence": [p["url"]],
            "confidence": 0.4,
            "type": "improvement",
            "source": "web",
            "constitutionArticles": ["2.4", "1.1"],
            "hop": p.get("hop", 0),
            "hopPath": p.get("hopPath") or [f"seed:{p['url']}"],
        } for p in pages if p.get("url")][:5], {"tokens": 0, "cost": None}
    timeout = 300
    if clock:
        timeout = max(30, min(300, int(clock.remaining())))
    try:
        result = board.call_claude_print(prompt, cwd=str(workdir), timeout=timeout, with_usage=True)
        text = result["text"] if isinstance(result, dict) else str(result)
        usage = {"tokens": int(result.get("tokens") or 0) if isinstance(result, dict) else 0,
                 "cost": result.get("cost") if isinstance(result, dict) else None}
        data = json.loads(text) if text.strip().startswith("{") else None
        if not data:
            m = re.search(r"\{[\s\S]*\"signals\"[\s\S]*\}", text)
            data = json.loads(m.group(0)) if m else {"signals": []}
    except (RuntimeError, ValueError):
        return [], {"tokens": 0, "cost": None}
    # Map URL → page meta for hop inheritance.
    by_url = {p["url"]: p for p in pages if p.get("url")}
    out = []
    for s in data.get("signals") or []:
        if not isinstance(s, dict):
            continue
        ev = [u for u in (s.get("evidence") or []) if isinstance(u, str) and u.strip()]
        if not ev:
            continue
        src = by_url.get(ev[0]) or {}
        hop = s.get("hop") if s.get("hop") is not None else src.get("hop", 0)
        hop_path = s.get("hopPath") or src.get("hopPath") or [f"seed:{ev[0]}"]
        out.append({
            "title": str(s.get("title") or "Signal")[:120],
            "summary": str(s.get("summary") or "")[:2000],
            "evidence": ev,
            "confidence": float(s.get("confidence") or 0.5),
            "type": s.get("type") if s.get("type") in SIGNAL_TYPES else "improvement",
            "source": "web",
            "constitutionArticles": [str(a) for a in (s.get("constitutionArticles") or [])],
            "hop": int(hop or 0),
            "hopPath": [str(p) for p in hop_path][:12],
        })
    return out, usage


# --- Board integration -------------------------------------------------------

def normalize_candidate(c, routine_name=None):
    title = str(c.get("title") or "").strip()[:120]
    summary = str(c.get("summary") or "").strip()[:2000]
    evidence = [str(e).strip() for e in (c.get("evidence") or []) if str(e).strip()]
    if not title or not evidence:
        return None
    hop_path = c.get("hopPath") or []
    if isinstance(hop_path, str):
        hop_path = [hop_path]
    try:
        hop = int(c.get("hop") or 0)
    except (TypeError, ValueError):
        hop = 0
    return {
        "title": title,
        "summary": summary,
        "evidence": evidence,
        "confidence": max(0.0, min(1.0, float(c.get("confidence") or 0.5))),
        "type": c.get("type") if c.get("type") in SIGNAL_TYPES else "improvement",
        "source": c.get("source") if c.get("source") in ("web", "test") else "web",
        "constitutionArticles": [str(a) for a in (c.get("constitutionArticles") or [])],
        "fingerprint": fingerprint(title, summary, evidence),
        "hop": hop,
        "hopPath": [str(p) for p in hop_path][:12],
        "routine": routine_name or c.get("routine"),
    }


def propose_signal_card(candidate, workdir, routine_name=None):
    """Create a Signals-column card. Never starts a run."""
    c = normalize_candidate(candidate, routine_name=routine_name)
    if not c:
        raise ValueError("signal needs title and evidence")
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
        "approveSpec": True,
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
        "routine": c.get("routine") or routine_name,
        "hop": c.get("hop", 0),
        "hopPath": c.get("hopPath") or [],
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
            hops = " → ".join(card.get("hopPath") or []) or f"hop {card.get('hop', 0)}"
            prompt = (
                f"Write a Factory spec for this auto-discovered signal.\n"
                f"Title: {card.get('title')}\nSummary: {card.get('summary')}\n"
                f"Routine: {card.get('routine') or 'default'}\nHop path: {hops}\n"
                f"Evidence:\n{evidence}\n"
                f"Cite constitution articles {articles} in Assumptions or Requirements.\n"
                "Use the standard Factory sections."
            )
            try:
                spec_text = board.chat_reply(prompt, system=board.SPEC_SYSTEM)
            except RuntimeError as e:
                raise RuntimeError(f"could not draft spec: {e}") from e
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
            "routine": card.get("routine"),
            "hop": card.get("hop"),
            "hopPath": card.get("hopPath"),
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
        "routine": body.get("routine"),
        "hop": body.get("hop"),
        "hopPath": body.get("hopPath") or [],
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

def run_signals(workdir, source="all", dry_run=False, fetcher=None, judge_fn=None, routine_name=None):
    """One signals round for one routine (or all enabled routines when name is None).

    Never starts a factory run. Partial results are kept on duration/budget stop.
    """
    workdir = pathlib.Path(workdir).resolve()
    loaded = load_config(workdir)
    cfg = loaded["config"]
    errors = loaded.get("errors") or validate_config(cfg)
    if errors:
        return {"ok": False, "errors": errors, "proposed": [], "dropped": [], "log": None}
    if not cfg.get("enabled", True):
        return {"ok": True, "skipped": "disabled", "proposed": [], "dropped": [], "log": None}

    routines = cfg.get("routines") or {}
    if routine_name:
        if routine_name not in routines:
            return {"ok": False, "errors": [f"routine not found: {routine_name}"], "proposed": [], "dropped": []}
        names = [routine_name]
    else:
        # Legacy `run` without a name: run every enabled, non-paused routine once.
        names = [n for n, r in routines.items() if r.get("enabled", True) and not r.get("paused")]
        if not names:
            return {"ok": True, "skipped": "no_enabled_routines", "proposed": [], "dropped": [], "log": None}

    results = []
    for name in names:
        results.append(_run_one_routine(
            workdir, routines[name], source=source, dry_run=dry_run,
            fetcher=fetcher, judge_fn=judge_fn,
        ))
    if len(results) == 1:
        return results[0]
    return {
        "ok": all(r.get("ok") for r in results),
        "results": results,
        "proposed": [p for r in results for p in (r.get("proposed") or [])],
        "dropped": [d for r in results for d in (r.get("dropped") or [])],
    }


def _run_one_routine(workdir, routine, source="all", dry_run=False, fetcher=None, judge_fn=None):
    name = routine.get("name") or "default"
    if not routine.get("enabled", True):
        return {"ok": True, "skipped": "routine_disabled", "routine": name, "proposed": [], "dropped": []}
    if routine.get("paused"):
        return {"ok": True, "skipped": "routine_paused", "routine": name, "proposed": [], "dropped": []}

    doc = const.load_constitution(workdir)
    constitution_level = const.autonomy_level(doc)
    level = effective_autonomy(constitution_level, routine)
    cap = const.signals_per_week(doc)
    allowed_src = set(const.allowed_sources(doc))
    # Constitution web limits overlay routine hard caps (stricter wins).
    web_fm = (doc or {}).get("frontmatter", {}).get("web") or {}
    routine = copy.deepcopy(routine)
    if web_fm:
        for k in ("max_rounds", "max_queries_per_round", "max_pages_per_round"):
            if k in web_fm and isinstance(web_fm[k], int):
                routine[k] = min(int(routine.get(k) or web_fm[k]), int(web_fm[k]))
        for k in ("domain_allowlist", "domain_denylist"):
            if web_fm.get(k):
                routine[k] = list(web_fm[k])

    clock = BudgetClock(
        routine.get("max_duration_seconds") or 1200,
        routine.get("token_budget"),
        routine.get("usd_budget"),
    )
    run = {
        "id": f"sigrun-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}",
        "workdir": str(workdir),
        "routine": name,
        "startedAt": now(),
        "source": source,
        "autonomyLevel": level,
        "constitutionAutonomy": constitution_level,
        "routineMaxAutonomy": routine.get("max_autonomy"),
        "weeklyCap": cap,
        "divergence": int(routine.get("divergence") or 0),
        "tokens": 0,
        "usage": {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0, "spend": 0, "total": 0},
        "cost": None,
        "pagesFetched": 0,
        "hopsReached": 0,
        "maxDurationSeconds": routine.get("max_duration_seconds"),
        "stopReason": None,
        "proposed": [],
        "dropped": [],
        "errors": [],
        "durationSeconds": 0,
    }

    candidates = []
    want_web = (
        source in ("all", "web")
        and routine.get("web_enabled", True)
        and "web" in allowed_src
    )
    want_test = (
        source in ("all", "test")
        and (routine.get("test") or {}).get("enabled", True)
        and "test" in allowed_src
    )

    run["mode"] = "observe" if level == 0 else "propose"
    pages_kept = []
    hop_drops = []
    web_failed = False

    if want_web and not clock.check():
        queries = build_web_queries(routine)
        rounds = max(0, min(5, int(routine.get("max_rounds") or 1)))
        fetch = fetcher or default_fetcher
        pages = []
        for _ in range(max(1, rounds) if queries else 0):
            if clock.check():
                break
            result = fetch(queries, routine, workdir, clock=clock) if _fetcher_accepts_clock(fetch) else _call_fetcher(fetch, queries, routine, workdir)
            clock.add_usage(
                result.get("tokens") or 0,
                result.get("cost"),
                breakdown=result.get("usage_breakdown"),
            )
            run["tokens"] = clock.tokens
            run["usage"] = dict(clock.usage)
            run["cost"] = clock.cost if clock.cost_known else result.get("cost")
            if result.get("error"):
                run["errors"].append(result["error"])
            if result.get("failed"):
                web_failed = True
                run["stopReason"] = run.get("stopReason") or "web_tools_denied"
                break
            if result.get("stopped"):
                run["stopReason"] = result["stopped"]
                break
            pages.extend(result.get("pages") or [])
            if clock.check():
                break
        pages = recompute_hops(pages, queries)
        allow = routine.get("domain_allowlist") or []
        deny = routine.get("domain_denylist") or []
        pages_kept, hop_drops = enforce_divergence(pages, routine.get("divergence") or 0, allow, deny)
        pages_kept = pages_kept[: int(routine.get("max_pages_per_round") or 12)]
        run["pagesFetched"] = len(pages_kept)
        run["hopsReached"] = max([0] + [int(p.get("hop") or 0) for p in pages_kept])
        for d in hop_drops:
            run["dropped"].append({
                "fingerprint": None,
                "title": (d.get("title") if isinstance(d, dict) else None) or d.get("url"),
                "reason": d.get("reason") or "hop_or_domain",
            })
        # Always judge pages already fetched (partial results) even after a duration/budget stop.
        # Pass clock=None to the judge when already stopped so the judge is not refused up-front.
        # Skip judge when web tools failed — nothing trustworthy to score.
        if not web_failed:
            judge_clock = None if clock.stop_reason else clock
            judged, usage = judge_web_pages(
                pages_kept, doc, workdir, routine=routine, judge_fn=judge_fn, clock=judge_clock,
            )
            clock.add_usage(
                usage.get("tokens") or 0,
                usage.get("cost"),
                breakdown=usage.get("usage_breakdown"),
            )
            run["tokens"] = clock.tokens
            run["usage"] = dict(clock.usage)
            if clock.cost_known:
                run["cost"] = clock.cost
            elif usage.get("cost") is not None:
                run["cost"] = usage["cost"]
            for c in judged:
                c["routine"] = name
            candidates.extend(judged)
            clock.check()  # refresh stop_reason after judge usage

    if want_test and not clock.check() and not web_failed:
        for c in collect_test_candidates(routine, workdir):
            c["routine"] = name
            candidates.append(c)

    if clock.stop_reason:
        run["stopReason"] = clock.stop_reason

    normalized, dropped = [], []
    seen = existing_fingerprints()
    for raw in candidates:
        c = normalize_candidate(raw, routine_name=name)
        if not c:
            dropped.append({**(raw if isinstance(raw, dict) else {}), "dropReason": "missing_title_or_evidence"})
            continue
        if int(c.get("hop") or 0) > int(routine.get("divergence") or 0):
            dropped.append({**c, "dropReason": f"hop_{c.get('hop')}_above_divergence_{routine.get('divergence')}"})
            continue
        if c["fingerprint"] in seen:
            dropped.append({**c, "dropReason": "duplicate"})
            continue
        seen.add(c["fingerprint"])
        normalized.append(c)

    kept, dropped_a = filter_by_autonomy(normalized, level)
    dropped.extend(dropped_a)
    kept, dropped_c = apply_weekly_cap(kept, cap, workdir=workdir)
    dropped.extend(dropped_c)

    proposed = []
    if not dry_run and level > 0 and not web_failed:
        for c in kept:
            try:
                card = propose_signal_card(c, workdir, routine_name=name)
                proposed.append(card["id"])
                assert card.get("column") == "signals"
                assert card.get("approveSpec") is True
                assert card.get("runKey") in (None, "")
            except (ValueError, AssertionError) as e:
                dropped.append({**c, "dropReason": str(e)})
    else:
        proposed = [c["fingerprint"] for c in kept] if dry_run and not web_failed else []
        if level == 0 and not web_failed:
            dropped.extend([{**c, "dropReason": "autonomy_level_0_observe_only"} for c in kept])
            kept = []

    run["finishedAt"] = now()
    run["durationSeconds"] = max(0, run["finishedAt"] - run["startedAt"])
    run["tokens"] = clock.tokens
    run["usage"] = dict(clock.usage)
    if clock.cost_known:
        run["cost"] = round(clock.cost, 6)
    run["ok"] = not web_failed
    if web_failed:
        run["errors"] = run["errors"] or [
            "Web tools denied or unavailable; signal run failed with 0 pages."
        ]
    run["proposed"] = proposed
    run["dropped"] = [
        {"fingerprint": d.get("fingerprint"), "title": d.get("title"), "reason": d.get("dropReason") or d.get("reason")}
        for d in dropped
    ] + [x for x in run["dropped"] if x.get("reason")]
    run["candidateCount"] = len(candidates)
    run["keptCount"] = len(kept) if not web_failed else 0
    run["pagesFetched"] = run.get("pagesFetched") or len(pages_kept)
    log_path = RUN_LOGS / f"{run['id']}.json"
    write_json(log_path, run)
    if not dry_run:
        remember_routine_run(name, run["id"], run["startedAt"])
    return {
        "ok": not web_failed,
        "run": run,
        "log": str(log_path),
        "proposed": proposed,
        "dropped": run["dropped"],
        "dryRun": dry_run,
        "autonomyLevel": level,
        "routine": name,
        "stopReason": run.get("stopReason"),
        "errors": run.get("errors") or [],
    }


def _fetcher_accepts_clock(fetch):
    try:
        import inspect
        return "clock" in inspect.signature(fetch).parameters
    except (TypeError, ValueError):
        return False


def _call_fetcher(fetch, queries, routine, workdir):
    """Call legacy fetchers that still expect (queries, cfg, workdir) with a web-shaped cfg."""
    # Adapter: present routine fields also under cfg["web"] for 2.1-style test fetchers.
    cfg = {
        "web": {
            "enabled": routine.get("web_enabled", True),
            "max_rounds": routine.get("max_rounds"),
            "max_queries_per_round": routine.get("max_queries_per_round"),
            "max_pages_per_round": routine.get("max_pages_per_round"),
            "token_budget": routine.get("token_budget"),
            "usd_budget": routine.get("usd_budget"),
            "domain_allowlist": routine.get("domain_allowlist"),
            "domain_denylist": routine.get("domain_denylist"),
            "github_trending": (routine.get("seeds") or {}).get("github_trending"),
            "watch_repos": (routine.get("seeds") or {}).get("watch_repos"),
            "accounts": (routine.get("seeds") or {}).get("accounts"),
            "competitors": (routine.get("seeds") or {}).get("competitors"),
            "keywords": (routine.get("seeds") or {}).get("keywords"),
        },
        "test": routine.get("test"),
    }
    try:
        return fetch(queries, cfg, workdir)
    except TypeError:
        return fetch(queries, routine, workdir)


def list_signal_runs(limit=20, routine=None):
    RUN_LOGS.mkdir(parents=True, exist_ok=True)
    files = sorted(RUN_LOGS.glob("sigrun-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    out = []
    for f in files:
        d = read_json(f)
        if not isinstance(d, dict):
            continue
        if routine and (d.get("routine") or "default") != routine:
            continue
        out.append({
            "id": d.get("id"),
            "startedAt": d.get("startedAt"),
            "finishedAt": d.get("finishedAt"),
            "durationSeconds": d.get("durationSeconds") or (
                (d.get("finishedAt") or 0) - (d.get("startedAt") or 0)
                if d.get("finishedAt") and d.get("startedAt") else None
            ),
            "workdir": d.get("workdir"),
            "routine": d.get("routine") or "default",
            "proposed": len(d.get("proposed") or []),
            "dropped": len(d.get("dropped") or []),
            "droppedReasons": [
                {"title": x.get("title"), "reason": x.get("reason")}
                for x in (d.get("dropped") or [])[:12]
            ],
            "tokens": d.get("tokens"),
            "usage": d.get("usage"),
            "cost": d.get("cost"),
            "pagesFetched": d.get("pagesFetched"),
            "hopsReached": d.get("hopsReached"),
            "stopReason": d.get("stopReason"),
            "ok": d.get("ok", True),
            "errors": d.get("errors") or [],
            "source": d.get("source"),
            "mode": d.get("mode"),
            "path": str(f),
        })
        if len(out) >= limit:
            break
    return out


def schedule_due(workdir, routine=None, last_run_at=None):
    """Whether a cockpit-side tick should run this routine (or any, if routine is None)."""
    if routine is None:
        loaded = load_config(workdir)
        return any(
            schedule_due(workdir, r)
            for r in (loaded["config"].get("routines") or {}).values()
            if r.get("enabled", True) and not r.get("paused")
        )
    interval = int((routine.get("cadence") or {}).get("interval_seconds") or 86400)
    name = routine.get("name") or "default"
    if last_run_at is None:
        st = (routines_state().get("routines") or {}).get(name) or {}
        last_run_at = st.get("lastRunAt")
        if last_run_at is None:
            runs = [
                r for r in list_signal_runs(10)
                if r.get("workdir") == str(pathlib.Path(workdir).resolve())
                and (r.get("routine") or "default") == name
            ]
            last_run_at = runs[0]["startedAt"] if runs else 0
    return (now() - int(last_run_at or 0)) >= interval


def cockpit_scheduler_tick(workdirs):
    """Run due signal routines for configured projects. Called from the cockpit.

    Routines never start factory runs — only propose Signals cards (or observe).
    """
    results = []
    for wd in workdirs or []:
        try:
            loaded = load_config(wd)
            if not loaded.get("exists") or not loaded["config"].get("enabled", True):
                continue
            for name, routine in (loaded["config"].get("routines") or {}).items():
                if not routine.get("enabled", True) or routine.get("paused"):
                    continue
                if not schedule_due(wd, routine):
                    continue
                results.append(run_signals(wd, source="all", routine_name=name))
        except Exception as e:  # noqa: BLE001
            results.append({"ok": False, "workdir": wd, "error": str(e)})
    return results


# --- CLI ---------------------------------------------------------------------

def _workdir_parent():
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument("--workdir", default=argparse.SUPPRESS, help="project root")
    return parent


def main(argv=None):
    wd = _workdir_parent()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--workdir", default=".", help="project root")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("validate-config", parents=[wd], help="validate .factory/signals.yaml (incl. routines)")
    sub.add_parser("example-config", parents=[wd], help="print an example signals.yaml with routines")
    run = sub.add_parser("run", parents=[wd], help="collect and propose signals")
    run.add_argument("--source", choices=["web", "test", "all"], default="all")
    run.add_argument("--routine", default=None, help="run a single routine by name")
    run.add_argument("--dry-run", action="store_true")
    # Positional routine name: `/factory signals <routine>` → signals.py run <routine>
    run.add_argument("routine_pos", nargs="?", default=None, help="routine name (positional)")
    sub.add_parser("list", parents=[wd], help="list recent signal runs")
    dis = sub.add_parser("dismiss", parents=[wd], help="dismiss a signal card")
    dis.add_argument("--id", required=True)
    dis.add_argument("--reason", required=True)
    sub.add_parser("schedule-tick", parents=[wd], help="run due routines if cockpit interval elapsed")

    routines = sub.add_parser("routines", parents=[wd], help="list / validate / run named routines")
    rsub = routines.add_subparsers(dest="routines_cmd", required=True)
    rsub.add_parser("list", parents=[wd], help="list routines")
    rval = rsub.add_parser("validate", parents=[wd], help="validate one or all routines")
    rval.add_argument("name", nargs="?", default=None)
    rrun = rsub.add_parser("run", parents=[wd], help="run one routine")
    rrun.add_argument("name")
    rrun.add_argument("--dry-run", action="store_true")
    rrun.add_argument("--source", choices=["web", "test", "all"], default="all")

    args = p.parse_args(argv)
    workdir = pathlib.Path(args.workdir).resolve()

    if args.cmd == "example-config":
        print(example_config_text())
        return 0
    if args.cmd == "validate-config":
        loaded = load_config(workdir)
        err = loaded.get("errors") or validate_config(loaded["config"])
        print(json.dumps({
            "path": loaded["path"], "exists": loaded["exists"], "errors": err,
            "migratedFrom": loaded["config"].get("_migratedFrom"),
            "routines": list((loaded["config"].get("routines") or {}).keys()),
        }, indent=1))
        return 0 if not err else 2
    if args.cmd == "run":
        rname = args.routine or args.routine_pos
        out = run_signals(workdir, source=args.source, dry_run=args.dry_run, routine_name=rname)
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
    if args.cmd == "routines":
        if args.routines_cmd == "list":
            print(json.dumps(list_routines(workdir), ensure_ascii=False, indent=1))
            return 0
        if args.routines_cmd == "validate":
            loaded = load_config(workdir)
            if args.name:
                if args.name not in (loaded["config"].get("routines") or {}):
                    print(json.dumps({"errors": [f"routine not found: {args.name}"]}, indent=1))
                    return 2
                err = validate_routine(args.name, loaded["config"]["routines"][args.name])
            else:
                err = loaded.get("errors") or validate_config(loaded["config"])
            print(json.dumps({"errors": err, "migratedFrom": loaded["config"].get("_migratedFrom")}, indent=1))
            return 0 if not err else 2
        if args.routines_cmd == "run":
            out = run_signals(workdir, source=args.source, dry_run=args.dry_run, routine_name=args.name)
            print(json.dumps(out, ensure_ascii=False, indent=1))
            return 0 if out.get("ok") else 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
