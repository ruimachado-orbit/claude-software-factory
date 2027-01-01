#!/usr/bin/env python3
"""Blind review by a model that is not Claude: OpenCode, then Codex, then Gemini.

  crossreview.py request WORKDIR SPEC REQUEST_JSON OUT_FILE
      write the review request from {"goal": ..., "criteria": [...]}
  crossreview.py run WORKDIR REQUEST_FILE [--timeout SECONDS]
      print one JSON object: status ok or unavailable, harness, model, results, issues
  crossreview.py models
      list the non-Claude models OpenCode offers, in the order they would be tried

FACTORY_OPENCODE_MODEL chooses a specific non-Claude OpenCode model (provider/model).
Nothing is installed and no account or credential is created. If every external harness
fails, the status is "unavailable" and the Claude validator reviews instead.
"""
import argparse, json, os, pathlib, re, shutil, signal, subprocess, sys

HOME = pathlib.Path.home()
CATEGORIES = ["none", "missing requirement", "logic error", "edge case", "does not work", "unsupported fact", "inconsistency", "form"]
CATEGORY_ALIAS = {
    "nenhuma": "none", "requisito em falta": "missing requirement", "erro de lógica": "logic error",
    "caso limite": "edge case", "não funciona": "does not work", "facto sem suporte": "unsupported fact",
    "incoerência": "inconsistency", "forma": "form",
}
PREFERRED = [
    "opencode/deepseek-v4.1-flash-free", "opencode/nemotron-3.5-super-vl-free", "opencode/hy4-flash-free",
    "opencode/mimo-v2.6-flash-free", "opencode/glm-5.3", 
    "opencode-go/glm-5.4", "opencode-go/gpt-6-luna", "opencode-go/kimi-k3.2-flash", "opencode-go/deepseek-v4-pro",
]


def search_path():
    extra = [str(HOME / ".opencode" / "bin"), str(HOME / ".local" / "bin"), str(HOME / ".npm-global" / "bin"), "/opt/homebrew/bin", "/usr/local/bin"]
    parts = os.environ.get("PATH", "").split(os.pathsep)
    return os.pathsep.join(parts + [p for p in extra if p not in parts])


def base_env():
    return {**os.environ, "PATH": search_path(), "NO_COLOR": "1"}


def run(cmd, cwd=None, timeout=60, env=None, stdin=None):
    try:
        p = subprocess.Popen(cmd, cwd=cwd, env=env or base_env(), stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    except OSError as e:
        return subprocess.CompletedProcess(cmd, 127, "", str(e))
    try:
        out, err = p.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            p.kill()
        out, err = p.communicate()
        return subprocess.CompletedProcess(cmd, 124, out or "", (err or "") + "\ntimeout")
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def non_claude(model):
    m = model.lower()
    return "claude" not in m and "anthropic" not in m


def order_models(lines):
    models = []
    for line in lines:
        line = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", line).strip()
        if re.fullmatch(r"[\w.-]+/[^\s]+", line) and non_claude(line) and "contributor" not in line.lower() and line not in models:
            models.append(line)
    chosen = os.environ.get("FACTORY_OPENCODE_MODEL", "").strip()
    if chosen and non_claude(chosen):
        return [chosen] + [m for m in models if m != chosen]
    pref = [m for m in PREFERRED if m in models]
    free = [m for m in models if m.startswith("opencode/") and m.endswith("-free") and m not in pref]
    return pref + free + [m for m in models if m not in pref and m not in free]


def opencode_models(exe, cwd=None):
    r = run([exe, "models"], cwd=cwd, timeout=60)
    return order_models(r.stdout.splitlines()) if r.returncode == 0 else order_models([])


def readonly_config(version):
    if version >= 2:
        perms = [{"action": "*", "resource": "*", "effect": "deny"},
                 {"action": "read", "resource": "*", "effect": "allow"},
                 {"action": "glob", "resource": "*", "effect": "allow"},
                 {"action": "grep", "resource": "*", "effect": "allow"},
                 {"action": "read", "resource": "*.env", "effect": "deny"},
                 {"action": "read", "resource": "*.env.*", "effect": "deny"},
                 {"action": "read", "resource": "**/.env", "effect": "deny"},
                 {"action": "read", "resource": "**/.env.*", "effect": "deny"}]
        return {"permissions": perms,
                "agents": {"plan": {"permissions": perms}},
                "policies": [{"action": "tool.use", "resource": "*", "effect": "deny"},
                             {"action": "tool.use", "resource": "read:*", "effect": "allow"},
                             {"action": "tool.use", "resource": "glob:*", "effect": "allow"},
                             {"action": "tool.use", "resource": "grep:*", "effect": "allow"},
                             {"action": "tool.use", "resource": "read:*.env", "effect": "deny"},
                             {"action": "tool.use", "resource": "read:*.env.*", "effect": "deny"}],
                "update": "disable"}
    perms = {"*": "deny", "read": {"*": "allow", "*.env": "deny", "*.env.*": "deny"}, "glob": "allow", "grep": "allow", "list": "allow",
             "edit": "deny", "bash": "deny", "task": "deny", "external_directory": "deny"}
    return {"permission": perms, "agent": {"plan": {"permission": perms}}, "autoupdate": False}


def extract(text):
    """The last JSON object in the answer that holds a results list."""
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text or "")
    dec, found, i = json.JSONDecoder(), None, 0
    while True:
        i = text.find("{", i)
        if i < 0:
            break
        try:
            obj, end = dec.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        if isinstance(obj, dict) and isinstance(obj.get("results"), list):
            found = obj
            i = end
        else:
            i += 1
    return found


def normalize(obj, expected):
    if not obj:
        return None
    results = {}
    for r in obj.get("results", []):
        if not isinstance(r, dict) or not isinstance(r.get("id"), str):
            continue
        v = r.get("verdict")
        if v not in ("pass", "fail", "unverified"):
            v = "unverified"
        c = CATEGORY_ALIAS.get(r.get("category"), r.get("category"))
        if c not in CATEGORIES:
            c = "logic error" if v == "fail" else "none"
        results[r["id"]] = {"id": r["id"], "verdict": v, "evidence": str(r.get("evidence") or "no evidence given"), "category": c}
    if not results:
        return None
    if expected:
        if not any(k in results for k in expected):
            return None
        ordered = [results.get(k) or {"id": k, "verdict": "unverified", "evidence": "the external reviewer returned no verdict", "category": "none"} for k in expected]
    else:
        ordered = list(results.values())
    issues = []
    for x in obj.get("issues") or []:
        if not isinstance(x, dict):
            continue
        sev = x.get("severity") if x.get("severity") in ("blocker", "major", "minor") else "minor"
        c = CATEGORY_ALIAS.get(x.get("category"), x.get("category"))
        if c not in CATEGORIES:
            c = "logic error"
        issues.append({"severity": sev, "category": c, "where": str(x.get("where") or "deliverable"),
                       "problem": str(x.get("problem") or ""), "fix": str(x.get("fix") or "")})
    return {"results": ordered, "issues": issues}


def make_request(a):
    data = json.loads(pathlib.Path(a.data).read_text(encoding="utf-8"))
    criteria = data.get("criteria") or []
    lines = []
    for c in criteria:
        if isinstance(c, dict):
            lines.append(f"{c.get('id')} {c.get('text', '')} (check: {c.get('how', '')})")
        else:
            lines.append(str(c))
    spec = pathlib.Path(a.spec)
    spec_text = spec.read_text(encoding="utf-8", errors="replace")[:20000] if spec.is_file() else "(no spec file)"
    text = f"""You are an independent reviewer. Read the deliverable in the working directory and judge it against the criteria.
Do not modify anything. Read-only review: do not edit files or run commands.
Report only defects you can demonstrate with evidence from the files.

GOAL
{data.get('goal', '')}

WORKING DIRECTORY
{pathlib.Path(a.workdir).resolve()}

SPEC
{spec_text}

CRITERIA TO JUDGE
""" + "\n".join(lines) + """

Answer only with one JSON object, with one result for every criterion id:
{"results":[{"id":"C1","verdict":"pass|fail|unverified","evidence":"file and passage","category":"none"}],"issues":[{"severity":"blocker|major|minor","category":"logic error","where":"file","problem":"...","fix":"..."}]}
Allowed categories: """ + ", ".join(CATEGORIES) + """. Use unverified when you could not check a criterion.
"""
    ids = [c.get("id") for c in criteria if isinstance(c, dict) and c.get("id")]
    pathlib.Path(a.out).write_text(json.dumps({"prompt": text, "ids": ids}, ensure_ascii=False), encoding="utf-8")
    print(a.out)


def review(a):
    workdir = str(pathlib.Path(a.workdir).resolve())
    raw = pathlib.Path(a.request).read_text(encoding="utf-8")
    try:
        d = json.loads(raw)
        prompt, ids = d["prompt"], d.get("ids") or []
    except (ValueError, KeyError, TypeError):
        prompt, ids = raw, []
    attempts = []

    def attempt(harness, model, cmd, env=None):
        r = run(cmd, cwd=workdir, timeout=a.timeout, env=env)
        got = normalize(extract(r.stdout), ids) if r.returncode == 0 else None
        attempts.append({"harness": harness, "model": model, "ok": bool(got),
                         "detail": "" if got else f"exit {r.returncode}: {((r.stderr or '') + (r.stdout or ''))[-300:]}"})
        if got:
            return {"status": "ok", "harness": harness, "model": model, "fallback": False, **got, "attempts": attempts}
        return None

    exe = shutil.which("opencode", path=search_path())
    if exe:
        v = run([exe, "--version"], cwd=workdir, timeout=30)
        m = re.search(r"(\d+)\.\d+", v.stdout or "")
        version = int(m.group(1)) if m else 2
        env = base_env()
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(readonly_config(version))
        for model in opencode_models(exe, workdir)[:2]:
            cmd = [exe, "run"]
            if version >= 2:
                cmd += ["--standalone", "--archived"]
            cmd += ["--model", model, "--agent", "plan", "--title", "Factory blind review", prompt]
            got = attempt("opencode", model, cmd, env)
            if got:
                return got
        else:
            if not any(x["harness"] == "opencode" for x in attempts):
                attempts.append({"harness": "opencode", "model": "", "ok": False, "detail": "OpenCode listed no model that is not Claude"})
    else:
        attempts.append({"harness": "opencode", "model": "", "ok": False, "detail": "OpenCode is not installed"})

    env = base_env()
    codex = shutil.which("codex", path=search_path())
    if codex:
        got = attempt("codex", "", [codex, "exec", "--sandbox", "read-only", "--skip-git-repo-check", prompt], env)
        if got:
            return got
    gemini = shutil.which("gemini", path=search_path())
    if gemini:
        got = attempt("gemini", "", [gemini, "--approval-mode", "default", "-p", prompt], env)
        if got:
            return got
    return {"status": "unavailable", "harness": "", "model": "", "fallback": True, "results": [], "issues": [], "attempts": attempts}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("request")
    p.add_argument("workdir"); p.add_argument("spec"); p.add_argument("data"); p.add_argument("out")
    p = sub.add_parser("run")
    p.add_argument("workdir"); p.add_argument("request"); p.add_argument("--timeout", type=int, default=300)
    sub.add_parser("models")
    a = ap.parse_args()
    if a.cmd == "request":
        return make_request(a)
    if a.cmd == "models":
        exe = shutil.which("opencode", path=search_path())
        print(json.dumps(opencode_models(exe) if exe else [], ensure_ascii=False))
        return
    print(json.dumps(review(a), ensure_ascii=False))


if __name__ == "__main__":
    main()
