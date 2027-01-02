#!/usr/bin/env python3
"""Breaker: adversarial validator that must prove each finding with a failing test.

  breaker.py request WORKDIR SPEC REQUEST_JSON OUT_FILE
  breaker.py run WORKDIR REQUEST_FILE [--timeout SECONDS] [--rounds N] [--budget TOKENS]
  breaker.py prove WORKDIR FINDINGS_JSON [--scratch DIR]
  breaker.py models

Only job: break the change. A finding without a new FAILING test (or reproducible
command that exits non-zero) is discarded as an opinion. Proven findings go back
to the builder as defects; once the fix passes, the proving test joins the locked
acceptance suite.

Harness selection reuses crossreview order: OpenCode → Codex → Gemini → Claude fallback.
Disable with --no-breaker / breaker: false. Budgeted by rounds and tokens.
"""
from __future__ import annotations

import argparse, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time

HERE = pathlib.Path(__file__).resolve().parent

try:
    import crossreview
except ImportError:
    sys.path.insert(0, str(HERE))
    import crossreview


CATEGORIES = crossreview.CATEGORIES


def write_json(path, data):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def run_shell(cmd, cwd, timeout=120, env=None):
    try:
        r = subprocess.run(
            cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=timeout,
            env=env or crossreview.base_env(),
        )
        out = ((r.stdout or "") + (r.stderr or ""))[-2000:]
        return r.returncode, out
    except subprocess.TimeoutExpired:
        return 124, f"timeout after {timeout}s"
    except OSError as e:
        return 127, str(e)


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
    budget = data.get("budget") or {}
    rounds = int(data.get("rounds") or budget.get("rounds") or 1)
    tokens = budget.get("tokens")
    text = (
        "You are the BREAKER: an adversarial validator. Your only job is to break the change.\n"
        "You are not a polite reviewer. Prefer a different model/harness than the builder when available.\n\n"
        "RULES\n"
        "- Propose defects only when you can PROVE them with a new failing automated test or a reproducible shell command that exits non-zero on the current tree.\n"
        "- Write each proving test under a scratch path (do not edit locked acceptance tests).\n"
        "- Findings without a failing proof are opinions and will be discarded.\n"
        f"- Budget: at most {rounds} attempt round(s)"
        + (f", about {tokens} tokens" if tokens else "")
        + ".\n\n"
        f"GOAL\n{data.get('goal', '')}\n\n"
        f"WORKING DIRECTORY\n{pathlib.Path(a.workdir).resolve()}\n\n"
        f"SPEC\n{spec_text}\n\n"
        "CRITERIA\n" + "\n".join(lines) + "\n\n"
        "Answer only with one JSON object:\n"
        '{"findings":[{"id":"B1","problem":"...","where":"file","severity":"blocker|major|minor",'
        '"category":"logic error","proof":{"type":"test|command","path":"relative/or/abs",'
        '"command":"exact command that must FAIL (exit != 0)","test_body":"optional file contents to write before running"}}],'
        '"notes":"..."}\n'
        "Allowed categories: " + ", ".join(CATEGORIES) + ".\n"
        'If you cannot prove anything, return {"findings":[],"notes":"nothing proven"}.\n'
    )
    ids = [c.get("id") for c in criteria if isinstance(c, dict) and c.get("id")]
    pathlib.Path(a.out).write_text(
        json.dumps({"prompt": text, "ids": ids, "rounds": rounds, "budget": budget}, ensure_ascii=False),
        encoding="utf-8",
    )
    print(a.out)


def extract_findings(text):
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
        if isinstance(obj, dict) and isinstance(obj.get("findings"), list):
            found = obj
            i = end
        else:
            i += 1
    return found


def normalize_finding(raw, idx):
    if not isinstance(raw, dict):
        return None
    fid = str(raw.get("id") or f"B{idx}")
    proof = raw.get("proof") if isinstance(raw.get("proof"), dict) else {}
    sev = raw.get("severity") if raw.get("severity") in ("blocker", "major", "minor") else "major"
    cat = crossreview.CATEGORY_ALIAS.get(raw.get("category"), raw.get("category"))
    if cat not in CATEGORIES:
        cat = "logic error"
    return {
        "id": fid,
        "problem": str(raw.get("problem") or ""),
        "where": str(raw.get("where") or "deliverable"),
        "severity": sev,
        "category": cat,
        "proof": {
            "type": str(proof.get("type") or "command"),
            "path": str(proof.get("path") or ""),
            "command": str(proof.get("command") or ""),
            "test_body": proof.get("test_body"),
        },
        "fix": str(raw.get("fix") or "Fix the defect so the proving test passes, then add that test to the locked acceptance suite."),
    }


def prove_findings(workdir, findings, scratch=None, timeout=120):
    """Run each finding's proof. Keep only those whose command FAILS (exit != 0).

    Writes optional test_body into scratch (or workdir path) before running.
    Returns {proven, discarded, scratch}.
    """
    workdir = pathlib.Path(workdir).resolve()
    scratch = pathlib.Path(scratch) if scratch else pathlib.Path(tempfile.mkdtemp(prefix="factory-breaker-"))
    scratch.mkdir(parents=True, exist_ok=True)
    proven, discarded = [], []
    for i, raw in enumerate(findings or [], 1):
        f = normalize_finding(raw, i)
        if not f:
            discarded.append({"id": f"B{i}", "reason": "not an object", "status": "discarded"})
            continue
        proof = f["proof"]
        cmd = (proof.get("command") or "").strip()
        path = (proof.get("path") or "").strip()
        body = proof.get("test_body")
        if body is not None and path:
            target = pathlib.Path(path)
            if not target.is_absolute():
                target = scratch / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(str(body), encoding="utf-8")
            # If command empty, try a sensible default.
            if not cmd:
                if target.suffix == ".py":
                    cmd = f"python3 -m pytest -q {target} || python3 {target}"
                else:
                    cmd = f"sh {target}"
        if not cmd:
            discarded.append({**f, "status": "discarded", "reason": "no proving command", "exit": None, "output": ""})
            continue
        # Prefer running from scratch so proofs do not pollute the tree unless path is under workdir.
        cwd = scratch if str(scratch) in cmd or (path and not pathlib.Path(path).is_absolute()) else workdir
        # If command references workdir files, run from workdir but keep scratch for new tests.
        if "pytest" in cmd or path.startswith(str(workdir)):
            cwd = workdir
        code, out = run_shell(cmd, cwd=cwd, timeout=timeout)
        # Proof requires FAILURE of the current tree.
        if code != 0 and code != 124:
            proven.append({**f, "status": "proven", "exit": code, "output": out, "scratch_path": path or None})
        else:
            reason = "command passed (not a failing proof)" if code == 0 else f"proof inconclusive (exit {code})"
            discarded.append({**f, "status": "discarded", "reason": reason, "exit": code, "output": out})
    return {
        "proven": proven,
        "discarded": discarded,
        "scratch": str(scratch),
        "proven_count": len(proven),
        "discarded_count": len(discarded),
    }


def harness_attempt(prompt, workdir, timeout):
    """Try external harnesses in crossreview order; return text + meta."""
    attempts = []
    env = crossreview.base_env()
    exe = shutil.which("opencode", path=crossreview.search_path())
    if exe:
        v = crossreview.run([exe, "--version"], cwd=workdir, timeout=30)
        m = re.search(r"(\d+)\.\d+", v.stdout or "")
        version = int(m.group(1)) if m else 2
        env2 = {**env, "OPENCODE_CONFIG_CONTENT": json.dumps(crossreview.readonly_config(version))}
        # Breaker needs to write proofs: loosen bash deny by using a dedicated agent prompt;
        # proofs are applied locally in prove_findings, so read-only harness is fine for proposals.
        for model in crossreview.opencode_models(exe, workdir)[:2]:
            cmd = [exe, "run"]
            if version >= 2:
                cmd += ["--standalone", "--archived"]
            cmd += ["--model", model, "--agent", "plan", "--title", "Factory breaker", prompt]
            r = crossreview.run(cmd, cwd=workdir, timeout=timeout, env=env2)
            got = extract_findings(r.stdout) if r.returncode == 0 else None
            attempts.append({"harness": "opencode", "model": model, "ok": bool(got),
                             "detail": "" if got else f"exit {r.returncode}"})
            if got:
                return got, "opencode", model, False, attempts
        if not any(x["harness"] == "opencode" for x in attempts):
            attempts.append({"harness": "opencode", "model": "", "ok": False, "detail": "no non-Claude model"})
    else:
        attempts.append({"harness": "opencode", "model": "", "ok": False, "detail": "not installed"})

    codex = shutil.which("codex", path=crossreview.search_path())
    if codex:
        r = crossreview.run([codex, "exec", "--sandbox", "read-only", "--skip-git-repo-check", prompt],
                            cwd=workdir, timeout=timeout, env=env)
        got = extract_findings(r.stdout) if r.returncode == 0 else None
        attempts.append({"harness": "codex", "model": "", "ok": bool(got), "detail": "" if got else f"exit {r.returncode}"})
        if got:
            return got, "codex", "", False, attempts
    gemini = shutil.which("gemini", path=crossreview.search_path())
    if gemini:
        r = crossreview.run([gemini, "--approval-mode", "default", "-p", prompt],
                            cwd=workdir, timeout=timeout, env=env)
        got = extract_findings(r.stdout) if r.returncode == 0 else None
        attempts.append({"harness": "gemini", "model": "", "ok": bool(got), "detail": "" if got else f"exit {r.returncode}"})
        if got:
            return got, "gemini", "", False, attempts
    return None, "", "", True, attempts


def run_breaker(a):
    workdir = str(pathlib.Path(a.workdir).resolve())
    raw = pathlib.Path(a.request).read_text(encoding="utf-8")
    try:
        d = json.loads(raw)
        prompt = d["prompt"]
        rounds = int(d.get("rounds") or a.rounds or 1)
    except (ValueError, KeyError, TypeError):
        prompt, rounds = raw, int(a.rounds or 1)
    rounds = max(1, min(rounds, int(a.rounds or rounds or 1)))

    all_proven, all_discarded, attempts_all = [], [], []
    harness, model, fallback = "", "", True
    for r in range(1, rounds + 1):
        got, harness, model, fallback, attempts = harness_attempt(prompt, workdir, a.timeout)
        attempts_all.extend(attempts)
        findings = (got or {}).get("findings") if got else []
        if not got and fallback:
            # No external harness: leave findings empty; the Workflow agent should
            # have written FINDINGS_JSON for prove. Status records the fallback.
            findings = []
        proved = prove_findings(workdir, findings, timeout=min(120, a.timeout))
        all_proven.extend(proved["proven"])
        all_discarded.extend(proved["discarded"])
        if proved["proven"]:
            break
        # Ask again only if budgeted rounds remain and nothing proven.
        prompt = prompt + f"\n\nRound {r} proved nothing. Try a different attack; opinions without failing tests are discarded."

    issues = [
        {
            "severity": f["severity"],
            "category": f["category"],
            "where": f["where"],
            "problem": f["problem"],
            "fix": f["fix"],
            "breakerId": f["id"],
            "proofCommand": f["proof"].get("command"),
            "proofPath": f["proof"].get("path"),
        }
        for f in all_proven
    ]
    return {
        "status": "ok" if (harness or all_proven or all_discarded) else "unavailable",
        "harness": harness or ("claude (fallback)" if fallback else ""),
        "model": model or ("claude" if fallback else ""),
        "fallback": fallback,
        "proven": all_proven,
        "discarded": all_discarded,
        "issues": issues,
        "attempts": attempts_all,
        "proven_count": len(all_proven),
        "discarded_count": len(all_discarded),
    }


def cmd_prove(a):
    data = json.loads(pathlib.Path(a.findings).read_text(encoding="utf-8"))
    findings = data.get("findings") if isinstance(data, dict) else data
    result = prove_findings(a.workdir, findings, scratch=a.scratch, timeout=a.timeout)
    print(json.dumps(result, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("request")
    p.add_argument("workdir"); p.add_argument("spec"); p.add_argument("data"); p.add_argument("out")
    p = sub.add_parser("run")
    p.add_argument("workdir"); p.add_argument("request")
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--rounds", type=int, default=1)
    p.add_argument("--budget", type=int, default=0)
    p = sub.add_parser("prove")
    p.add_argument("workdir"); p.add_argument("findings")
    p.add_argument("--scratch", default="")
    p.add_argument("--timeout", type=int, default=120)
    sub.add_parser("models")
    a = ap.parse_args()
    if a.cmd == "request":
        return make_request(a)
    if a.cmd == "models":
        exe = shutil.which("opencode", path=crossreview.search_path())
        print(json.dumps(crossreview.opencode_models(exe) if exe else [], ensure_ascii=False))
        return
    if a.cmd == "prove":
        return cmd_prove(a)
    print(json.dumps(run_breaker(a), ensure_ascii=False))


if __name__ == "__main__":
    main()
