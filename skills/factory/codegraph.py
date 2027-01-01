#!/usr/bin/env python3
"""Small code graph, computed from the files each time so that it is never stale.

  codegraph.py ROOT overview             files, what they define, the most depended-on first
  codegraph.py ROOT focus FILE [FILE..]  one or more files: definitions, imports, dependents
  codegraph.py ROOT find NAME            where a function, class or type is defined

Python is parsed; JavaScript, TypeScript, Go, Rust, Java, C#, PHP and Ruby are matched by
pattern, so treat those as a guide. Imports are resolved for Python and JS/TS only.
"""
import ast, os, pathlib, re, subprocess, sys

SKIP = {"node_modules", "vendor", "dist", "build", "target", "venv", "__pycache__", "coverage", "out"}
JS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"}
OTHER = {".go", ".rs", ".java", ".cs", ".php", ".rb"}
DEF_JS = re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function\*?|class|interface|type|enum|const|let)\s+([A-Za-z_$][\w$]*)", re.M)
DEF_TOP_JS = re.compile(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function\*?|class|interface|type|enum|const|let)\s+([A-Za-z_$][\w$]*)", re.M)
IMP_JS = re.compile(r"""(?:from\s*|import\s*\(?\s*|require\s*\(\s*)['"]([^'"]+)['"]""")
DEF_OTHER = re.compile(r"^\s*(?:(?:pub(?:\([^)]*\))?|public|private|protected|internal|static|final|abstract|async|export)\s+)*(?:func(?:\s*\([^)]*\))?|fn|function|def|class|struct|enum|trait|interface|type|module|record)\s+([A-Za-z_]\w*)", re.M)


def files(root):
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-co", "--exclude-standard", "-z"],
                             capture_output=True, check=True).stdout.decode(errors="replace")
        names = [n for n in out.split("\0") if n]
    except (OSError, subprocess.CalledProcessError):
        names = []
        for d, dirs, fs in os.walk(root):
            dirs[:] = [x for x in dirs if x not in SKIP and not x.startswith(".")]
            names += [os.path.relpath(os.path.join(d, f), root) for f in fs]
    for n in sorted(set(names)):
        p = pathlib.PurePosixPath(n.replace(os.sep, "/"))
        full = root / n
        if p.suffix in JS | OTHER | {".py"} and not SKIP & set(p.parts) and full.is_file() and full.stat().st_size < 1_000_000:
            yield str(p), full


def python_node(name, text, known):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return ["(does not parse)"], set()
    defs = []
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defs.append(f"{n.name}({', '.join(a.arg for a in n.args.args)})")
        elif isinstance(n, ast.ClassDef):
            ms = [m.name for m in n.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
            defs.append(f"class {n.name}")
            defs += [f"{n.name}.{m}" for m in ms]
    here = pathlib.PurePosixPath(name).parent
    deps = set()

    def add(module, level=0):
        if level:
            base = here
            for _ in range(level - 1):
                base = base.parent
            bases = [base]
        else:
            bases = [here, pathlib.PurePosixPath("."), pathlib.PurePosixPath("src")]
        rel = module.replace(".", "/")
        for b in bases:
            for c in (b / f"{rel}.py", b / rel / "__init__.py") if rel else (b / "__init__.py",):
                if str(c) in known:
                    deps.add(str(c))
                    return True
        return False

    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                add(a.name)
        elif isinstance(n, ast.ImportFrom):
            hit = [add(f"{n.module}.{a.name}" if n.module else a.name, n.level) for a in n.names]
            if not all(hit):
                add(n.module or "", n.level)
    return defs, deps - {name}


def js_node(name, text, known):
    defs = list(dict.fromkeys(DEF_TOP_JS.findall(text) or (DEF_JS.findall(text) if name.endswith((".vue", ".svelte")) else [])))
    here = os.path.dirname(name)
    deps = set()
    for spec in IMP_JS.findall(text):
        if spec.startswith("."):
            base = os.path.normpath(os.path.join(here, spec))
        elif spec.startswith(("@/", "~/")):
            base = "src/" + spec[2:]
        else:
            continue
        stem = re.sub(r"\.(js|jsx|mjs)$", "", base)
        options = [base] + [s + e for s in (base, stem) for e in JS] + [f"{base}/index{e}" for e in JS]
        hit = next((o for o in options if o in known), None)
        if hit:
            deps.add(hit)
    return defs, deps - {name}


def graph(root):
    found = dict(files(root))
    nodes = {}
    for name, full in found.items():
        text = full.read_text(encoding="utf-8", errors="replace")
        if name.endswith(".py"):
            defs, deps = python_node(name, text, found)
        elif pathlib.PurePosixPath(name).suffix in JS:
            defs, deps = js_node(name, text, found)
        else:
            defs, deps = list(dict.fromkeys(DEF_OTHER.findall(text))), set()
        nodes[name] = {"defs": defs, "deps": deps, "lines": text.count("\n") + 1, "users": set()}
    for n, v in nodes.items():
        for d in v["deps"]:
            nodes[d]["users"].add(n)
    return nodes


def clip(xs, n):
    xs = list(xs)
    return ", ".join(xs[:n]) + (f", +{len(xs) - n} more" if len(xs) > n else "") if xs else "none"


def main(argv):
    if len(argv) < 2 or argv[1] not in ("overview", "focus", "find") or (argv[1] != "overview" and len(argv) < 3):
        raise SystemExit(__doc__)
    root = pathlib.Path(argv[0]).resolve()
    if not root.is_dir():
        raise SystemExit(f"not a directory: {root}")
    g = graph(root)
    if not g:
        print("no source files found")
    elif argv[1] == "overview":
        order = sorted(g, key=lambda n: (-len(g[n]["users"]), n))
        print(f"{len(g)} source files, {sum(len(v['deps']) for v in g.values())} internal dependencies")
        for n in order[:80]:
            print(f"{n} ({g[n]['lines']} lines, used by {len(g[n]['users'])}): {clip([d for d in g[n]['defs'] if '.' not in d.split('(')[0]], 8)}")
        if len(order) > 80:
            print(f"... {len(order) - 80} more files not shown; use focus or find")
    elif argv[1] == "focus":
        for raw in argv[2:]:
            p = pathlib.Path(raw)
            n = str(p.resolve().relative_to(root)) if p.is_absolute() and root in p.resolve().parents else os.path.normpath(raw)
            if n not in g:
                print(f"{raw}: not in the graph (new file, or not source code)\n")
                continue
            v = g[n]
            print(f"{n} ({v['lines']} lines)\n  defines: {clip(v['defs'], 40)}\n  imports: {clip(sorted(v['deps']), 30)}\n  used by: {clip(sorted(v['users']), 30)}")
            second = sorted({u for d in v["users"] for u in g[d]["users"]} - v["users"] - {n})
            print(f"  indirectly used by: {clip(second, 20)}\n")
    else:
        want = argv[2].lower()
        hits = [(n, d) for n, v in g.items() for d in v["defs"] if want in d.split('(')[0].lower()]
        print("\n".join(f"{n}: {d}" for n, d in hits[:50]) or "not found")


if __name__ == "__main__":
    main(sys.argv[1:])
