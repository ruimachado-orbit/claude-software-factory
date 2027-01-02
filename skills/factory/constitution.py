#!/usr/bin/env python3
"""Project constitution for Factory.

Per-project `.factory/constitution.md`: Markdown with YAML frontmatter and
numbered articles. Humans amend it; the factory never writes the file. Specs
and signals must cite articles they respect. Spec/review phases can flag
`constitution_violation`.

Commands:
  constitution.py init [--workdir DIR] [--draft] [--force]
  constitution.py show [--workdir DIR]
  constitution.py check --text FILE|--stdin [--workdir DIR]
  constitution.py path [--workdir DIR]
"""
from __future__ import annotations

import argparse, json, pathlib, re, sys, textwrap

HERE = pathlib.Path(__file__).resolve().parent
TEMPLATE = HERE / "templates" / "constitution.md"
REQUIRED_SECTIONS = (
    "Mission and non-goals",
    "Inviolable rules",
    "Definition of ready",
    "Evolution policy",
    "Technical, data, privacy and security constraints",
)
ARTICLE_RE = re.compile(
    r"^\s*(?:#{2,4}\s*)?(?:Article\s+)?(?P<id>\d+(?:\.\d+)*)(?:\s*[):\-–—]\s*|\s+)(?P<title>.+?)\s*$",
    re.IGNORECASE,
)
CITE_RE = re.compile(r"\b(?:Article|Art\.?)\s*(\d+(?:\.\d+)*)\b", re.IGNORECASE)
FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n(.*)\Z", re.DOTALL)


# --- Minimal YAML subset (stdlib only) ---------------------------------------

def _strip_inline_comment(raw):
    """Drop an unquoted trailing ` # comment` from a YAML scalar fragment.

    YAML comments must be preceded by whitespace (or start the fragment).
    Hashes inside quotes, and hashes with no leading space (URL fragments),
    are kept.
    """
    s = raw if isinstance(raw, str) else str(raw or "")
    quote = None
    i = 0
    while i < len(s):
        ch = s[i]
        if quote:
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            i += 1
            continue
        if ch == "#" and (i == 0 or s[i - 1].isspace()):
            return s[:i].rstrip()
        i += 1
    return s


def _parse_scalar(raw):
    s = _strip_inline_comment(raw).strip()
    if not s:
        return ""
    if (s[0] == s[-1]) and s[0] in "\"'":
        return s[1:-1]
    low = s.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "~", "none"):
        return None
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(p) for p in _split_flow(inner)]
    return s


def _split_flow(inner):
    parts, buf, depth, quote = [], [], 0, None
    for ch in inner:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
            buf.append(ch)
            continue
        if ch in "[{":
            depth += 1
            buf.append(ch)
            continue
        if ch in "]}":
            depth = max(0, depth - 1)
            buf.append(ch)
            continue
        if ch == "," and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
            continue
        buf.append(ch)
    if buf or parts:
        parts.append("".join(buf).strip())
    return [p for p in parts if p != ""]


_BLOCK_SCALAR_RE = re.compile(r"^[>|][+-]?$")


def _is_block_scalar_indicator(rest):
    return bool(_BLOCK_SCALAR_RE.match((rest or "").strip()))


def _read_block_scalar(lines, start_i, parent_indent, folded=False):
    """Read a literal (|) or folded (>) block. Returns (value, next_index)."""
    i = start_i
    content_indent = None
    body = []
    while i < len(lines):
        raw = lines[i]
        if not raw.strip():
            if content_indent is None:
                i += 1
                continue
            body.append("")
            i += 1
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if indent <= parent_indent:
            break
        if content_indent is None:
            content_indent = indent
        if indent < content_indent:
            break
        body.append(raw[content_indent:])
        i += 1
    while body and body[-1] == "":
        body.pop()
    if not folded:
        return "\n".join(body), i
    parts, para = [], []
    for line in body + [""]:
        if line == "":
            if para:
                parts.append(" ".join(para))
                para = []
            elif parts:
                parts.append("")
        else:
            para.append(line)
    while parts and parts[-1] == "":
        parts.pop()
    return "\n".join(parts), i


def parse_simple_yaml(text):
    """Parse a small YAML subset: maps, lists, scalars, and | / > block scalars.

    Enough for constitution frontmatter and signals/ship config. Supports
    ``|``, ``|-``, ``|+``, ``>``, ``>-``, ``>+``. A bare indicator with no
    indented body becomes an empty string (not the literal ``>-``).
    Unquoted trailing `` # comments`` on scalar values are stripped.
    """
    lines = text.replace("\t", "  ").splitlines()
    root = {}
    # stack entries: (indent, container, list_item_map_or_None)
    stack = [(-1, root, None)]

    def current():
        return stack[-1][1]

    i = 0
    while i < len(lines):
        raw = lines[i]
        i += 1
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        line = raw.strip()
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        container = current()
        list_item = stack[-1][2]

        if line.startswith("- "):
            item_raw = _strip_inline_comment(line[2:]).strip()
            if not isinstance(container, list):
                raise ValueError("list item without a list parent")
            if ":" in item_raw and not item_raw.startswith("["):
                key, _, rest = item_raw.partition(":")
                key = key.strip()
                rest = rest.strip()
                if rest == "":
                    nested = {}
                    obj = {key: nested}
                    container.append(obj)
                    stack.append((indent, nested, None))
                elif _is_block_scalar_indicator(rest):
                    value, i = _read_block_scalar(lines, i, indent, folded=rest.startswith(">"))
                    obj = {key: value}
                    container.append(obj)
                    stack.append((indent, obj, obj))
                else:
                    obj = {key: _parse_scalar(rest)}
                    container.append(obj)
                    # Further keys at greater indent belong to this map.
                    stack.append((indent, obj, obj))
                continue
            container.append(_parse_scalar(item_raw))
            stack[-1] = (stack[-1][0], container, None)
            continue

        if ":" not in line:
            raise ValueError(f"expected key: value, got {line!r}")
        key, _, rest = line.partition(":")
        key = key.strip()
        rest = _strip_inline_comment(rest).strip()

        # Continuation keys of a list-item mapping (indent > list marker indent).
        target = list_item if isinstance(list_item, dict) and indent > stack[-1][0] else container
        if not isinstance(target, dict):
            # Orphan continuation: if parent is a list, attach to last dict item.
            if isinstance(container, list) and container and isinstance(container[-1], dict):
                target = container[-1]
            else:
                raise ValueError(f"cannot set key {key!r} on a list")

        if rest == "":
            j = i
            while j < len(lines) and (not lines[j].strip() or lines[j].lstrip().startswith("#")):
                j += 1
            child = {}
            if j < len(lines):
                nxt = lines[j]
                nindent = len(nxt) - len(nxt.lstrip(" "))
                if nindent > indent and nxt.strip().startswith("- "):
                    child = []
            target[key] = child
            stack.append((indent, child, None))
            continue
        if _is_block_scalar_indicator(rest):
            value, i = _read_block_scalar(lines, i, indent, folded=rest.startswith(">"))
            target[key] = value
            continue
        target[key] = _parse_scalar(rest)
    return root


def dump_simple_yaml(data, indent=0):
    """Serialize a limited subset back to YAML text."""
    pad = "  " * indent
    if isinstance(data, dict):
        if not data:
            return "{}\n" if indent == 0 else ""
        lines = []
        for k, v in data.items():
            if isinstance(v, (dict, list)):
                if not v:
                    lines.append(f"{pad}{k}: {'[]' if isinstance(v, list) else '{}'}")
                else:
                    lines.append(f"{pad}{k}:")
                    lines.append(dump_simple_yaml(v, indent + 1).rstrip("\n"))
            elif isinstance(v, bool):
                lines.append(f"{pad}{k}: {'true' if v else 'false'}")
            elif v is None:
                lines.append(f"{pad}{k}: null")
            elif isinstance(v, str) and ("\n" in v or v == ""):
                lines.append(f'{pad}{k}: "{v}"')
            else:
                lines.append(f"{pad}{k}: {v}")
        return "\n".join(lines) + "\n"
    if isinstance(data, list):
        lines = []
        for item in data:
            if isinstance(item, dict):
                first = True
                for k, v in item.items():
                    prefix = "- " if first else "  "
                    first = False
                    if isinstance(v, (dict, list)):
                        lines.append(f"{pad}{prefix}{k}:")
                        lines.append(dump_simple_yaml(v, indent + 2).rstrip("\n"))
                    else:
                        lines.append(f"{pad}{prefix}{k}: {v}")
            else:
                lines.append(f"{pad}- {item}")
        return "\n".join(lines) + ("\n" if lines else "")
    return f"{pad}{data}\n"


# --- Constitution paths ------------------------------------------------------

def factory_dir(workdir):
    return pathlib.Path(workdir) / ".factory"


def constitution_path(workdir):
    return factory_dir(workdir) / "constitution.md"


def specify_constitution_candidates(workdir):
    root = pathlib.Path(workdir) / ".specify"
    return [root / "constitution.md", root / "memory" / "constitution.md"]


def find_constitution(workdir, import_specify=True):
    """Return path to constitution, optionally importing from spec-kit once."""
    path = constitution_path(workdir)
    if path.is_file():
        return path
    if not import_specify:
        return None
    for cand in specify_constitution_candidates(workdir):
        if cand.is_file():
            factory_dir(workdir).mkdir(parents=True, exist_ok=True)
            # Copy once; factory never edits afterwards — human owns the copy.
            text = cand.read_text(encoding="utf-8")
            if not FRONTMATTER_RE.match(text):
                text = (
                    "---\nversion: 1\nautonomy_level: 1\nsignals_per_week: 10\n"
                    "allowed_sources: [web, test]\nimported_from: spec-kit\n---\n\n" + text
                )
            path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
            return path
    return None


# --- Parse / validate --------------------------------------------------------

DEFAULT_FRONTMATTER = {
    "version": 1,
    "autonomy_level": 1,
    "signals_per_week": 10,
    "budgets": {"tokens": 200000, "usd": None},
    "allowed_sources": ["web", "test"],
    "web": {
        "max_rounds": 1,
        "max_queries_per_round": 8,
        "max_pages_per_round": 12,
        "domain_allowlist": [],
        "domain_denylist": [],
    },
}


def parse_constitution(text):
    text = text.replace("\r\n", "\n")
    m = FRONTMATTER_RE.match(text)
    if not m:
        raise ValueError("constitution must start with YAML frontmatter between --- lines")
    front = parse_simple_yaml(m.group(1))
    body = m.group(2)
    if not isinstance(front, dict):
        raise ValueError("frontmatter must be a mapping")
    articles = []
    section = None
    for line in body.splitlines():
        heading = re.match(r"^##\s+(.+?)\s*$", line)
        if heading:
            section = heading.group(1).strip()
            continue
        am = ARTICLE_RE.match(line)
        if am:
            articles.append({
                "id": am.group("id"),
                "title": am.group("title").strip(),
                "section": section,
                "must": "MUST NOT" not in am.group("title").upper() and bool(re.search(r"\bMUST\b", am.group("title"), re.I)),
                "must_not": bool(re.search(r"\bMUST NOT\b", am.group("title"), re.I)),
            })
    return {"frontmatter": front, "body": body, "articles": articles, "sections": _sections_present(body)}


def _sections_present(body):
    found = []
    for line in body.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            found.append(m.group(1).strip())
    return found


def validate_constitution(parsed):
    errors = []
    fm = parsed.get("frontmatter") or {}
    if "version" not in fm:
        errors.append("frontmatter.version is required")
    level = fm.get("autonomy_level", 1)
    if level not in (0, 1, 2, 3):
        errors.append("frontmatter.autonomy_level must be 0, 1, 2 or 3")
    cap = fm.get("signals_per_week", 10)
    if not isinstance(cap, int) or cap < 0:
        errors.append("frontmatter.signals_per_week must be a non-negative integer")
    present = {s.lower(): s for s in parsed.get("sections") or []}
    for req in REQUIRED_SECTIONS:
        if req.lower() not in present:
            errors.append(f"missing required section: {req}")
    if not parsed.get("articles"):
        errors.append("constitution needs numbered articles (e.g. '1.1 Title')")
    return errors


def load_constitution(workdir, import_specify=True):
    path = find_constitution(workdir, import_specify=import_specify)
    if not path:
        return None
    parsed = parse_constitution(path.read_text(encoding="utf-8"))
    parsed["path"] = str(path)
    parsed["errors"] = validate_constitution(parsed)
    return parsed


def extract_citations(text):
    return sorted(set(CITE_RE.findall(text or "")))


def check_text_against_constitution(text, constitution, require_citations=True):
    """Return a check result. Violations use status constitution_violation."""
    if not constitution:
        return {
            "ok": True,
            "status": "no_constitution",
            "citations": [],
            "missing_citations": [],
            "unknown_citations": [],
            "violations": [],
            "message": "No constitution present; skipped.",
        }
    articles = {a["id"]: a for a in constitution.get("articles") or []}
    citations = extract_citations(text)
    unknown = [c for c in citations if c not in articles]
    missing = []
    if require_citations and not citations:
        missing = ["(none cited)"]
    violations = []
    # Lightweight MUST NOT scan: if text proposes something the article titles forbid by keyword overlap.
    lower = (text or "").lower()
    for a in constitution.get("articles") or []:
        if not a.get("must_not"):
            continue
        # Title after MUST NOT — treat distinctive words as flags when cited incorrectly or when proposing forbidden work.
        title = a["title"]
        m = re.search(r"MUST NOT\s+(.+)", title, re.I)
        if not m:
            continue
        phrase = m.group(1).strip().rstrip(".")
        # Only flag when the forbidden phrase appears as a positive proposal without citing the article.
        if len(phrase) >= 12 and phrase.lower() in lower and a["id"] not in citations:
            violations.append({
                "article": a["id"],
                "rule": title,
                "reason": f"Text appears to conflict with Article {a['id']} and does not cite it.",
            })
    ok = not unknown and not missing and not violations and not (constitution.get("errors") or [])
    status = "ok" if ok else "constitution_violation"
    message = "Constitution check passed." if ok else "Constitution check failed."
    if constitution.get("errors"):
        message = "Constitution file itself is invalid: " + "; ".join(constitution["errors"])
        status = "constitution_violation"
        ok = False
    return {
        "ok": ok,
        "status": status,
        "citations": citations,
        "missing_citations": missing,
        "unknown_citations": unknown,
        "violations": violations,
        "message": message,
        "version": (constitution.get("frontmatter") or {}).get("version"),
    }


def autonomy_level(constitution):
    if not constitution:
        return 1
    level = (constitution.get("frontmatter") or {}).get("autonomy_level", 1)
    try:
        return int(level)
    except (TypeError, ValueError):
        return 1


def signals_per_week(constitution):
    if not constitution:
        return 10
    cap = (constitution.get("frontmatter") or {}).get("signals_per_week", 10)
    try:
        return max(0, int(cap))
    except (TypeError, ValueError):
        return 10


def allowed_sources(constitution):
    if not constitution:
        return ["web", "test"]
    src = (constitution.get("frontmatter") or {}).get("allowed_sources") or ["web", "test"]
    if isinstance(src, str):
        return [src]
    return [str(s) for s in src]


# --- Init / draft ------------------------------------------------------------

def scaffold_text(workdir, draft_notes=None):
    if TEMPLATE.is_file():
        text = TEMPLATE.read_text(encoding="utf-8")
    else:
        text = _builtin_template()
    name = pathlib.Path(workdir).name or "project"
    text = text.replace("{{PROJECT}}", name)
    if draft_notes:
        text = text.replace(
            "<!-- DRAFT_NOTES -->",
            "<!-- Draft notes from README (edit before relying on them):\n"
            + textwrap.shorten(draft_notes, width=2000, placeholder="…")
            + "\n-->",
        )
    else:
        text = text.replace("<!-- DRAFT_NOTES -->", "")
    return text


def _builtin_template():
    return textwrap.dedent("""\
    ---
    version: 1
    autonomy_level: 1
    signals_per_week: 10
    budgets:
      tokens: 200000
      usd: null
    allowed_sources: [web, test]
    web:
      max_rounds: 1
      max_queries_per_round: 8
      max_pages_per_round: 12
      domain_allowlist: []
      domain_denylist: []
    amendments: []
    ---

    # Constitution for {{PROJECT}}

    <!-- DRAFT_NOTES -->

    Human-owned standing rules. The factory never edits this file.

    ## Mission and non-goals

    1.1 Mission: deliver reliable software for {{PROJECT}} users.
    1.2 Non-goal: chase every trend; prefer durable improvements.

    ## Inviolable rules

    2.1 MUST keep personal data local unless the human opts into sharing.
    2.2 MUST NOT commit secrets, tokens, or private hostnames.
    2.3 MUST NOT start factory runs without a human moving a card to Development.
    2.4 MUST require evidence links for every improvement signal.

    ## Definition of ready

    3.1 Ready work has a written problem, acceptance criteria, and constitution citations.
    3.2 Auto-discovered work MUST go through --approve-spec before implementation.

    ## Evolution policy

    4.1 The agent may propose fixes and small improvements (autonomy level 1).
    4.2 MUST NOT rewrite off-limits modules listed by the human in amendments.
    4.3 New modules require autonomy level 3 and human approval of the spec.

    ## Technical, data, privacy and security constraints

    5.1 Prefer standard-library tooling and local-only services.
    5.2 MUST NOT add telemetry that leaves the machine.
    5.3 Dependency changes need a clear security rationale in the spec.
    """)


def init_constitution(workdir, force=False, draft=False, draft_fn=None):
    """Create `.factory/constitution.md`. Never overwrites unless force=True."""
    workdir = pathlib.Path(workdir)
    path = constitution_path(workdir)
    if path.exists() and not force:
        raise FileExistsError(f"constitution already exists at {path} (pass --force to replace)")
    # Prefer importing spec-kit when present and we are not forcing a fresh template.
    if not force:
        existing = find_constitution(workdir, import_specify=True)
        if existing and existing.is_file() and existing.stat().st_size > 0:
            return {"path": str(existing), "created": False, "imported": True}
    notes = None
    if draft:
        readme = workdir / "README.md"
        notes = readme.read_text(encoding="utf-8")[:8000] if readme.is_file() else None
        if draft_fn and notes:
            try:
                notes = draft_fn(notes)
            except Exception as e:  # noqa: BLE001 — draft is best-effort
                notes = f"(draft helper failed: {e})\n\n{notes}"
    text = scaffold_text(workdir, draft_notes=notes)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    return {"path": str(path), "created": True, "imported": False}


def amendments_log_entry(version, summary, by="human"):
    return {"version": version, "summary": summary, "by": by}


# --- CLI ---------------------------------------------------------------------

def _workdir_parent():
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument("--workdir", default=argparse.SUPPRESS, help="project root (default: .)")
    return parent


def main(argv=None):
    wd = _workdir_parent()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--workdir", default=".", help="project root (default: .)")
    sub = p.add_subparsers(dest="cmd", required=True)

    init = sub.add_parser("init", parents=[wd], help="scaffold .factory/constitution.md")
    init.add_argument("--force", action="store_true")
    init.add_argument("--draft", action="store_true", help="seed draft notes from README.md")

    sub.add_parser("show", parents=[wd], help="print parsed constitution as JSON")
    sub.add_parser("path", parents=[wd], help="print the constitution path if present")
    chk = sub.add_parser("check", parents=[wd], help="check a text file (or stdin) for citations/violations")
    chk.add_argument("--text", help="path to text to check")
    chk.add_argument("--stdin", action="store_true")
    chk.add_argument("--allow-empty-citations", action="store_true")

    args = p.parse_args(argv)
    workdir = pathlib.Path(args.workdir).resolve()

    if args.cmd == "init":
        out = init_constitution(workdir, force=args.force, draft=args.draft)
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "path":
        path = find_constitution(workdir, import_specify=True)
        if not path:
            print("", end="")
            return 1
        print(path)
        return 0
    if args.cmd == "show":
        doc = load_constitution(workdir)
        if not doc:
            print(json.dumps({"error": "no constitution"}, ensure_ascii=False))
            return 1
        print(json.dumps({
            "path": doc.get("path"),
            "frontmatter": doc.get("frontmatter"),
            "articles": doc.get("articles"),
            "sections": doc.get("sections"),
            "errors": doc.get("errors"),
        }, ensure_ascii=False, indent=1))
        return 0 if not doc.get("errors") else 2
    if args.cmd == "check":
        if args.stdin:
            text = sys.stdin.read()
        elif args.text:
            text = pathlib.Path(args.text).read_text(encoding="utf-8")
        else:
            p.error("pass --text or --stdin")
        doc = load_constitution(workdir)
        result = check_text_against_constitution(
            text, doc, require_citations=not args.allow_empty_citations,
        )
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0 if result.get("ok") else 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
