#!/usr/bin/env python3
"""Mutation testing for the factory's output validator.

  mutate.py WORKDIR [--budget SECONDS] [--max-mutants N] [--report PATH]

Plants small bugs in the project's own code and checks whether its tests notice.
Stryker is used for JavaScript/TypeScript, mutmut for Python. Nothing is installed:
if the tool is not already available, the result says "skipped" and why.

Prints one JSON object: {"status": "ok"|"skipped", "tool", "language", "score",
"killed", "survived", "total", "survivors": [...], "reason"}.
With --report, the same object is also written to that file (the factory uses
<spec folder>/quality.json under "mutation").
"""
import argparse, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "specs", ".factory", "dist", "build", ".stryker-tmp", "mutants", ".mutmut-cache"}


def files(root, suffixes):
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for n in names:
            if n.endswith(suffixes):
                yield pathlib.Path(base) / n


def detect(root):
    pkg = root / "package.json"
    if pkg.exists():
        try:
            p = json.loads(pkg.read_text(encoding="utf-8"))
        except ValueError:
            p = {}
        scripts = p.get("scripts") or {}
        deps = {**(p.get("dependencies") or {}), **(p.get("devDependencies") or {})}
        js_tests = ("test" in scripts and "no test specified" not in scripts.get("test", "")) or any(k in deps for k in ("jest", "vitest", "mocha", "@stryker-mutator/core"))
        if js_tests and any(True for _ in files(root, (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"))):
            return "js"
    py_tests = any(n.name.startswith("test_") or n.name.endswith("_test.py") for n in files(root, (".py",)))
    if py_tests:
        return "python"
    return None


def run(cmd, cwd, timeout, env=None):
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        return subprocess.CompletedProcess(cmd, 124, (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or ""), "timeout")
    except OSError as e:
        return subprocess.CompletedProcess(cmd, 127, "", str(e))


def copy_project(root, dest):
    def ignore(base, names):
        return [n for n in names if n in {".git", "node_modules", ".venv", "venv", "__pycache__", ".stryker-tmp"} and not (n == "node_modules" and False)]
    shutil.copytree(root, dest, ignore=ignore, symlinks=True)
    if (root / "node_modules").exists():
        os.symlink(root / "node_modules", dest / "node_modules")


def stryker_cmd(root):
    local = root / "node_modules" / ".bin" / "stryker"
    if local.exists():
        return [str(local), "run"]
    if shutil.which("stryker"):
        return ["stryker", "run"]
    return None


def js(root, budget, max_mutants):
    cmd = stryker_cmd(root)
    if not cmd:
        return {"status": "skipped", "tool": "stryker", "reason": "o Stryker não está instalado no projeto (node_modules/.bin/stryker) nem no sistema; nada foi instalado"}
    with tempfile.TemporaryDirectory(prefix="factory-mut-") as t:
        d = pathlib.Path(t) / "p"
        copy_project(root, d)
        report = d / "reports" / "mutation" / "mutation.json"
        args = cmd + ["--reporters", "json", "--concurrency", "2"]
        r = run(args, d, budget)
        if not report.exists():
            return {"status": "skipped", "tool": "stryker", "reason": f"o Stryker não produziu relatório (código {r.returncode}): {(r.stderr or r.stdout)[-300:]}"}
        data = json.loads(report.read_text(encoding="utf-8"))
    killed = survived = total = 0
    survivors = []
    for name, f in (data.get("files") or {}).items():
        for m in f.get("mutants", []):
            st = m.get("status")
            if st in ("Ignored", "CompileError", "RuntimeError"):
                continue
            total += 1
            if st in ("Killed", "Timeout"):
                killed += 1
            else:
                survived += 1
                if len(survivors) < 15:
                    loc = (m.get("location") or {}).get("start") or {}
                    survivors.append(f"{name}:{loc.get('line', '?')} {m.get('mutatorName', '')} ({st})")
    return score_result("stryker", "js", killed, survived, total, survivors)


def python(root, budget, max_mutants):
    mutmut = shutil.which("mutmut")
    if not mutmut:
        return {"status": "skipped", "tool": "mutmut", "reason": "o mutmut não está instalado (comando mutmut não encontrado); nada foi instalado"}
    with tempfile.TemporaryDirectory(prefix="factory-mut-") as t:
        d = pathlib.Path(t) / "p"
        copy_project(root, d)
        configured = any((d / f).exists() and "[mutmut]" in (d / f).read_text(encoding="utf-8", errors="replace") for f in ("setup.cfg", "pyproject.toml"))
        if not configured:
            # Point mutmut at the project's own modules, never at its tests.
            sources = sorted(str(f.relative_to(d)) for f in files(d, (".py",))
                             if not (f.name.startswith("test_") or f.name.endswith("_test.py") or f.name in ("conftest.py", "setup.py")))
            if not sources:
                return {"status": "skipped", "tool": "mutmut", "reason": "não há módulos Python para mutar além dos testes"}
            with open(d / "setup.cfg", "a", encoding="utf-8") as f:
                f.write("\n[mutmut]\nsource_paths=" + ", ".join(sources) + "\n")
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        r = run([mutmut, "run", "--max-children", "2"], d, budget, env=env)
        res = run([mutmut, "results", "--all", "true"], d, 120, env=env)
        text = (res.stdout or "") + "\n" + (res.stderr or "")
        if "no such option" in text.lower() or not text.strip():
            res = run([mutmut, "results"], d, 120, env=env)
            text = (res.stdout or "") + "\n" + (res.stderr or "")
    counts, survivors = {}, []
    for line in text.splitlines():
        m = re.match(r"\s*(\S+): (killed|survived|timeout|suspicious|no tests|skipped|not checked|segfault|caught by type check)\s*$", line)
        if not m:
            continue
        st = m.group(2)
        counts[st] = counts.get(st, 0) + 1
        if st in ("survived", "no tests", "suspicious") and len(survivors) < 15:
            survivors.append(f"{m.group(1)} ({st})")
    killed = counts.get("killed", 0) + counts.get("timeout", 0) + counts.get("caught by type check", 0)
    survived = counts.get("survived", 0) + counts.get("no tests", 0) + counts.get("suspicious", 0)
    total = killed + survived
    if not total:
        # mutmut 2 printed sections instead of one line per mutant
        return python2_sections(text, r)
    return score_result("mutmut", "python", killed, survived, total, survivors)


def python2_sections(text, r):
    counts, survivors, current = {}, [], None
    names = ("Survived", "Killed", "Timeout", "Suspicious", "Skipped", "Untested")
    for line in text.splitlines():
        head = line.strip().rstrip(":")
        if line.rstrip().endswith(":") and head in names:
            current = head
            continue
        if current and line.strip():
            counts[current] = counts.get(current, 0) + 1
            if current in ("Survived", "Suspicious") and len(survivors) < 15:
                survivors.append(line.strip())
    killed = counts.get("Killed", 0) + counts.get("Timeout", 0)
    survived = counts.get("Survived", 0) + counts.get("Suspicious", 0)
    if not (killed + survived):
        return {"status": "skipped", "tool": "mutmut", "reason": f"o mutmut não deu resultados (código {r.returncode}): {((r.stderr or '') + text)[-300:]}"}
    return score_result("mutmut", "python", killed, survived, killed + survived, survivors)


def score_result(tool, language, killed, survived, total, survivors):
    return {"status": "ok", "tool": tool, "language": language, "killed": killed, "survived": survived, "total": total,
            "score": round(100 * killed / total, 1) if total else None, "survivors": survivors,
            "reason": "" if total else "nenhum mutante foi gerado"}


def merge_report(path, result):
    path = pathlib.Path(path)
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    data["mutation"] = {**result, "at": int(time.time())}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workdir")
    ap.add_argument("--budget", type=int, default=600, help="seconds at most")
    ap.add_argument("--max-mutants", type=int, default=60)
    ap.add_argument("--report")
    a = ap.parse_args()
    root = pathlib.Path(a.workdir).resolve()
    lang = detect(root) if root.is_dir() else None
    if not lang:
        result = {"status": "skipped", "tool": None, "reason": "o projeto não tem testes próprios detetáveis (package.json com script de teste, ou ficheiros test_*.py)"}
    else:
        result = (js if lang == "js" else python)(root, a.budget, a.max_mutants)
    if a.report:
        merge_report(a.report, result)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
