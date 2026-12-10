#!/usr/bin/env python3
"""Collect static facts about Vue single-file components.

Surfaces per-file performance smells and cross-file duplication (identical CSS rules,
identical function bodies) so the reviewer starts from evidence instead of reading
thousands of lines blind.

Regex based on purpose: stdlib only, no new dependencies. It finds *candidates*, not
verdicts. Known blind spots: nested `>` inside attribute values, regex literals and
nested template literals confuse the brace matcher. Always read the code before
recommending a change.

Usage:
    python analyze_vue.py [PATH ...] [--json] [--min-shared-rules N]
PATH is a .vue file or a directory (searched recursively); default: client/src.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from itertools import combinations
from pathlib import Path

SEVERITY_ORDER = {"high": 0, "warn": 1, "info": 2}


@dataclass
class Finding:
    rule: str
    severity: str
    file: str
    line: int
    message: str


@dataclass
class FileReport:
    file: str
    total_lines: int
    template_lines: int
    script_lines: int
    style_lines: int
    findings: list[Finding] = field(default_factory=list)


@dataclass
class FunctionDef:
    name: str
    file: str
    line: int
    body_hash: str
    body_len: int


def line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def match_brace(text: str, open_idx: int, js: bool = True) -> int:
    """Index of the brace closing the one at open_idx, or -1. Skips strings and comments."""
    depth, i, quote = 0, open_idx, None
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
        elif js and text.startswith("//", i):
            nl = text.find("\n", i)
            if nl == -1:
                return -1
            i = nl
        elif js and text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end == -1:
                return -1
            i = end + 1
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def split_sfc(text: str) -> dict[str, tuple[str, int]]:
    """Map section name to (content, offset). Top-level tags start at column 0, which keeps
    nested <template v-slot> blocks inside the template instead of ending it early."""
    sections: dict[str, tuple[str, int]] = {}
    for name in ("template", "script", "style"):
        m = re.search(rf"^<{name}\b[^>]*>\n?(.*)^</{name}>", text, re.S | re.M)
        if m:
            sections[name] = (m.group(1), m.start(1))
    return sections


def strip_js_comments(code: str) -> str:
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", code)


def analyze_template(rel: str, text: str, tpl: str, off: int, out: list[Finding]) -> None:
    for m in re.finditer(r"<([\w-]+)\b((?:[^<>]|=>)*?\sv-for=\"([^\"]*)\"(?:[^<>]|=>)*)>", tpl):
        attrs, expr = m.group(2), m.group(3)
        line = line_of(text, off + m.start())
        key = re.search(r"(?:v-bind:|:)key=\"([^\"]*)\"", attrs)
        aliases = re.match(r"\s*\(?\s*([\w\s,]+?)\s*\)?\s+(?:in|of)\s", expr)
        names = [a.strip() for a in aliases.group(1).split(",")] if aliases else []
        if not key:
            out.append(Finding("v-for-no-key", "high", rel, line,
                               f"v-for=\"{expr}\" has no :key; Vue cannot track items across updates."))
        elif len(names) >= 2 and key.group(1).strip() == names[1]:
            out.append(Finding("v-for-index-key", "warn", rel, line,
                               f":key=\"{key.group(1)}\" uses the loop index; reordering or filtering "
                               "re-renders and mis-binds row state. Use a stable id."))
        if re.search(r"\sv-if=", attrs):
            out.append(Finding("v-for-with-v-if", "warn", rel, line,
                               "v-if on the same element as v-for. In Vue 3 v-if runs first and cannot "
                               "see the loop variable; filter in a computed instead."))

    for m in re.finditer(r"\.(filter|sort|reduce|map|find|findIndex|slice)\(", tpl):
        out.append(Finding("template-heavy-expression", "warn", rel, line_of(text, off + m.start()),
                           f".{m.group(1)}() inside the template runs on every render; "
                           "move it into a computed property."))

    calls = Counter(m.group(1) for m in re.finditer(r"\{\{[^}]*?(?<![.\w$])([A-Za-z_]\w*)\(", tpl)
                    if m.group(1) not in {"t", "$t"})
    heavy = {fn: n for fn, n in calls.items() if n >= 3}
    if heavy:
        listing = ", ".join(f"{fn}() x{n}" for fn, n in sorted(heavy.items(), key=lambda kv: -kv[1]))
        out.append(Finding("template-method-calls", "info", rel, line_of(text, off),
                           f"Function calls in interpolations re-run each render: {listing}. "
                           "Harmless for cheap formatters; precompute in a computed if the function "
                           "loops, sorts or looks things up."))

    inline = len(re.findall(r"\sstyle=\"", tpl))
    if inline > 5:
        out.append(Finding("inline-styles", "info", rel, line_of(text, off),
                           f"{inline} inline style attributes; candidates for shared CSS classes."))


def analyze_script(rel: str, text: str, src: str, off: int, out: list[Finding]) -> None:
    logs = [line_of(text, off + m.start()) for m in re.finditer(r"\bconsole\.log\(", src)]
    if logs:
        shown = ", ".join(map(str, logs[:6])) + ("..." if len(logs) > 6 else "")
        out.append(Finding("console-log", "warn", rel, logs[0],
                           f"{len(logs)} console.log call(s) (lines {shown}). In functions called "
                           "from the template or a watcher they run on every render."))

    for m in re.finditer(r"deep:\s*true", src):
        out.append(Finding("deep-watcher", "warn", rel, line_of(text, off + m.start()),
                           "deep watcher traverses the whole object on every mutation; watch the "
                           "specific fields or a computed instead if possible."))

    big_refs = re.findall(r"(?:const|let)\s+(\w+)\s*=\s*ref\(\s*\[\s*\]\s*\)", src)
    if big_refs:
        out.append(Finding("shallowref-candidates", "info", rel, line_of(text, off),
                           f"ref([]) holding API data: {', '.join(big_refs)}. If rows are replaced "
                           "wholesale and never mutated in place, shallowRef avoids deep proxying."))

    ref_count = len(re.findall(r"\bref\(", src))
    if ref_count > 25:
        out.append(Finding("many-refs", "info", rel, line_of(text, off),
                           f"{ref_count} ref() declarations in one component; related state and "
                           "logic can move to a composable."))

    stripped = strip_js_comments(src)
    run: list[int] = []
    for i, ln in enumerate(src.split("\n")):
        if re.match(r"\s*(?:[\w.\[\]]+\s*=\s*|const\s+\w+\s*=\s*|const\s*\{[^}]*\}\s*=\s*)?await\s+\w+\.\w+", ln):
            run.append(i)
            continue
        if ln.strip() and not ln.strip().startswith("//"):
            if len(run) >= 2:
                out.append(Finding("sequential-awaits", "warn", rel, line_of(text, off) + run[0],
                                   f"{len(run)} awaited API calls in a row. If they do not depend on "
                                   "each other, run them with Promise.all."))
            run = []
    if len(run) >= 2:
        out.append(Finding("sequential-awaits", "warn", rel, line_of(text, off) + run[0],
                           f"{len(run)} awaited API calls in a row. If they do not depend on "
                           "each other, run them with Promise.all."))

    for add, remove, what in (("addEventListener", "removeEventListener", "event listener"),
                              ("setInterval", "clearInterval", "interval")):
        if stripped.count(add) > stripped.count(remove):
            out.append(Finding("leak-risk", "warn", rel, line_of(text, off + src.find(add)),
                               f"{add} without a matching {remove}; clean up in onUnmounted."))

    modals = re.findall(r"import\s+(\w+Modal)\s+from", src)
    if len(modals) >= 3:
        out.append(Finding("eager-modal-imports", "info", rel, line_of(text, off + src.find(modals[0])),
                           f"{len(modals)} modal components imported eagerly ({', '.join(modals)}); they "
                           "only render once opened, so defineAsyncComponent would shrink the route chunk."))


def extract_functions(rel: str, text: str, src: str, off: int) -> list[FunctionDef]:
    funcs: list[FunctionDef] = []
    pattern = re.compile(
        r"(?:function\s+(\w+)\s*\([^)]*\)\s*\{|"
        r"(?:const|let)\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>\s*\{)"
    )
    for m in pattern.finditer(src):
        open_idx = m.end() - 1
        close = match_brace(src, open_idx)
        if close == -1:
            continue
        body = re.sub(r"\s+", " ", strip_js_comments(src[open_idx + 1:close])).strip()
        funcs.append(FunctionDef(m.group(1) or m.group(2), rel, line_of(text, off + m.start()),
                                 hashlib.md5(body.encode()).hexdigest()[:10], len(body)))
    return funcs


def iter_css_rules(css: str, prefix: str = ""):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    i = 0
    while True:
        o = css.find("{", i)
        if o == -1:
            return
        head = " ".join(css[i:o].split())
        c = match_brace(css, o, js=False)
        if c == -1:
            return
        body = css[o + 1:c]
        if head.startswith(("@media", "@supports")):
            yield from iter_css_rules(body, f"{prefix}{head} ")
        else:
            decls = sorted(" ".join(d.split()) for d in body.split(";") if d.strip())
            yield prefix + head, tuple(decls)
        i = c + 1


def build_css_families(css_by_file: dict[str, set], min_shared: int) -> tuple[list[dict], int]:
    owners: dict[tuple, set[str]] = defaultdict(set)
    for f, rules in css_by_file.items():
        for rule in rules:
            if len(rule[1]) >= 2:  # one-liners like `display:flex` are too generic to be reuse signal
                owners[rule].add(f)
    pair_shared: Counter = Counter()
    for rule, files in owners.items():
        for a, b in combinations(sorted(files), 2):
            pair_shared[(a, b)] += 1

    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for (a, b), n in pair_shared.items():
        if n >= min_shared:
            parent[find(a)] = find(b)

    groups: dict[str, set[str]] = defaultdict(set)
    for f in parent:
        groups[find(f)].add(f)

    families = []
    for files in groups.values():
        if len(files) < 2:
            continue
        in_all = [r for r, fs in owners.items() if files <= fs]
        in_some = [r for r, fs in owners.items() if len(fs & files) >= 2]
        families.append({
            "files": sorted(files),
            "rules_in_all_files": len(in_all),
            "rules_shared_by_2_plus": len(in_some),
            "common_selectors": sorted({r[0] for r in in_all})[:15],
        })
    families.sort(key=lambda f: (-len(f["files"]), -f["rules_in_all_files"]))
    return families, sum(1 for fs in owners.values() if len(fs) >= 2)


def find_diverged_selectors(css_by_file: dict[str, set]) -> list[dict]:
    """Selectors repeated across files with differing declarations: a shared base style with
    per-component overrides is the usual reuse opportunity, and silent drift the usual bug."""
    versions: dict[str, dict[tuple, set[str]]] = defaultdict(lambda: defaultdict(set))
    for f, rules in css_by_file.items():
        for selector, decls in rules:
            if len(decls) >= 2:
                versions[selector][decls].add(f)
    out = [{"selector": sel, "variants": len(v), "files": len(set().union(*v.values()))}
           for sel, v in versions.items()
           if len(v) >= 2 and len(set().union(*v.values())) >= 3]
    return sorted(out, key=lambda d: (-d["files"], -d["variants"]))[:15]


def analyze_router(path: Path, rel: str, out: list[Finding]) -> None:
    src = path.read_text(encoding="utf-8", errors="replace")
    if "createRouter" not in src:
        return
    eager = re.findall(r"^import\s+(\w+)\s+from\s+['\"][^'\"]*views/[^'\"]+\.vue['\"]", src, re.M)
    if len(eager) >= 3:
        out.append(Finding("eager-route-components", "warn", rel, 1,
                           f"{len(eager)} route views imported statically ({', '.join(eager)}); "
                           "use `() => import('./views/X.vue')` so each page loads on demand."))


def collect_files(paths: list[str]) -> tuple[list[Path], list[Path]]:
    vue, other = [], []
    for p in map(Path, paths):
        if p.is_file():
            (vue if p.suffix == ".vue" else other).append(p)
        elif p.is_dir():
            vue += sorted(p.rglob("*.vue"))
            other += sorted(q for q in p.rglob("*") if q.suffix in {".js", ".ts"} and "node_modules" not in q.parts)
    return vue, other


def render_markdown(reports: list[FileReport], project_findings: list[Finding], dup_funcs: list[dict],
                    same_name: list[dict], families: list[dict], dup_rule_count: int,
                    diverged: list[dict]) -> str:
    lines = ["# Vue static analysis", "", "## Files (largest first)", "",
             "| File | Lines | Template | Script | Style | High | Warn | Info |", "|---|---|---|---|---|---|---|---|"]
    for r in sorted(reports, key=lambda r: -r.total_lines):
        n = Counter(f.severity for f in r.findings)
        lines.append(f"| {r.file} | {r.total_lines} | {r.template_lines} | {r.script_lines} | "
                     f"{r.style_lines} | {n['high']} | {n['warn']} | {n['info']} |")
    lines += ["", "## Findings", ""]
    all_findings = sorted([f for r in reports for f in r.findings] + project_findings,
                          key=lambda f: (SEVERITY_ORDER[f.severity], f.file, f.line))
    for f in all_findings:
        lines.append(f"- [{f.severity}] `{f.file}:{f.line}` **{f.rule}**: {f.message}")
    if not all_findings:
        lines.append("- none")
    lines += ["", "## Duplicated CSS (component families)", "",
              f"{dup_rule_count} multi-declaration CSS rules appear identically in 2+ files.", ""]
    for fam in families:
        lines.append(f"- {len(fam['files'])} files share {fam['rules_in_all_files']} identical rules "
                     f"(2+ files: {fam['rules_shared_by_2_plus']}): {', '.join(fam['files'])}")
        lines.append(f"  - common selectors: {', '.join(fam['common_selectors']) or 'none'}")
    if not families:
        lines.append("- none")
    lines += ["", "### Same selector, diverging styles (3+ files)", ""]
    for d in diverged:
        lines.append(f"- `{d['selector']}`: {d['variants']} different versions across {d['files']} files")
    if not diverged:
        lines.append("- none")
    lines += ["", "## Duplicated functions", ""]
    for d in dup_funcs:
        lines.append(f"- `{d['name']}` has an identical body ({d['body_len']} chars) in: {', '.join(d['where'])}")
    for d in same_name:
        lines.append(f"- `{d['name']}` is defined with different bodies in: {', '.join(d['where'])} (drift risk)")
    if not dup_funcs and not same_name:
        lines.append("- none")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", default=["client/src"])
    ap.add_argument("--json", action="store_true", help="emit JSON instead of markdown")
    ap.add_argument("--min-shared-rules", type=int, default=6,
                    help="identical CSS rules two files must share to be grouped as a family")
    args = ap.parse_args()

    vue_files, other_files = collect_files(args.paths)
    if not vue_files:
        print(f"No .vue files found under: {', '.join(args.paths)}", file=sys.stderr)
        return 1

    reports: list[FileReport] = []
    funcs: list[FunctionDef] = []
    css_by_file: dict[str, set] = {}
    cwd = Path.cwd()
    for path in vue_files:
        rel = str(path.resolve().relative_to(cwd)) if path.resolve().is_relative_to(cwd) else str(path)
        text = path.read_text(encoding="utf-8", errors="replace")
        sec = split_sfc(text)
        count = lambda name: sec[name][0].count("\n") if name in sec else 0  # noqa: E731
        report = FileReport(rel, text.count("\n") + 1, count("template"), count("script"), count("style"))
        if "template" in sec:
            analyze_template(rel, text, sec["template"][0], sec["template"][1], report.findings)
        if "script" in sec:
            src, off = sec["script"]
            analyze_script(rel, text, src, off, report.findings)
            funcs += extract_functions(rel, text, src, off)
        if "style" in sec:
            css_by_file[rel] = set(iter_css_rules(sec["style"][0]))
        if report.total_lines > 600:
            report.findings.append(Finding("large-component", "warn", rel, 1,
                                           f"{report.total_lines} lines; split into child components or composables."))
        elif report.total_lines > 400:
            report.findings.append(Finding("large-component", "info", rel, 1,
                                           f"{report.total_lines} lines; check for extractable sections."))
        reports.append(report)

    project_findings: list[Finding] = []
    for path in other_files:
        rel = str(path.resolve().relative_to(cwd)) if path.resolve().is_relative_to(cwd) else str(path)
        analyze_router(path, rel, project_findings)

    by_hash: dict[str, list[FunctionDef]] = defaultdict(list)
    by_name: dict[str, list[FunctionDef]] = defaultdict(list)
    for fn in funcs:
        if fn.body_len >= 60:  # shorter bodies are trivial one-liners, not worth extracting
            by_hash[fn.body_hash].append(fn)
            by_name[fn.name].append(fn)
    dup_funcs = [{"name": "/".join(sorted({f.name for f in g})), "body_len": g[0].body_len,
                  "where": [f"{f.file}:{f.line}" for f in g]}
                 for g in by_hash.values() if len({f.file for f in g}) >= 2]
    identical_names = {d["name"] for d in dup_funcs}
    same_name = [{"name": name, "where": [f"{f.file}:{f.line}" for f in g]}
                 for name, g in by_name.items()
                 if len({f.file for f in g}) >= 3 and len({f.body_hash for f in g}) > 1
                 and name not in identical_names]

    families, dup_rule_count = build_css_families(css_by_file, args.min_shared_rules)
    diverged = find_diverged_selectors(css_by_file)

    if args.json:
        print(json.dumps({"files": [asdict(r) for r in reports],
                          "project_findings": [asdict(f) for f in project_findings],
                          "duplicate_functions": dup_funcs, "same_name_different_body": same_name,
                          "css_families": families, "diverged_selectors": diverged,
                          "duplicated_css_rules": dup_rule_count}, indent=2))
    else:
        print(render_markdown(reports, project_findings, dup_funcs, same_name, families,
                              dup_rule_count, diverged))
    return 0


if __name__ == "__main__":
    sys.exit(main())
