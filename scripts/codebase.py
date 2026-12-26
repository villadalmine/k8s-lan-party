#!/usr/bin/env python3
"""Deterministic codebase X-ray: every runtime module, shell entrypoint and gate script, its AST imports, features and unit tests.

    scripts/codebase.py write     generate docs/CODEBASE.md from tracked sources and docs/FEATURES.yml
    scripts/codebase.py check     verify docs/CODEBASE.md matches the current tree byte for byte (exit 1 when stale)

Standard library only (plus scripts/features.py). No network, no LLM, no wall clock: same git tree, same bytes.
"""
from __future__ import annotations

import ast
import fnmatch
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import features  # noqa: E402

ROOT = features.ROOT
DOC = ROOT / "docs" / "CODEBASE.md"

SECTIONS = (
    ("mesh", "Mesh, Admission & Tenancy"),
    ("console_page", "Consoles, Live Broadcast & Public Page"),
    ("ai_seat", "AI Gateway, Brains & Agent Seat"),
    ("doom", "Doom Container Runtime"),
    ("gates", "Catalog, Generators & CI Gates"),
)

AI_SEAT_FILES = {
    "poc/llm.py",
    "poc/llm_fake.py",
    "poc/brains.py",
    "poc/talk.py",
    "poc/agones.py",
    "poc/agones.sh",
    "poc/talk-bench.sh",
    "poc/seat_mcp.py",
    "poc/seat_agent.py",
    "poc/seat_talk.py",
    "poc/seat_web.py",
    "poc/seat_probe.py",
    "poc/seat-try.sh",
}

CLI_FILES = {"poc/mesh", "poc/edge-mesh", "poc/kc"}
IMPORT_DIRS = (
    "poc",
    "poc/console",
    "poc/page",
    "poc/page/whatsnew",
    "poc/doom",
    "poc/doom/detector",
    "scripts",
)


def is_runtime_or_gate(path: str) -> bool:
    name = Path(path).name
    if path.startswith("scripts/") and path.endswith(".py"):
        return True
    if path in CLI_FILES:
        return True
    if path.startswith("poc/") and path.endswith(".py"):
        return not name.startswith("test_")
    if path.startswith("poc/") and path.endswith(".sh"):
        return not name.startswith("poc-") and path != "poc/kind-cilium.sh"
    return False


def is_unit_test(path: str) -> bool:
    name = Path(path).name
    return (path.startswith("tests/") or path.startswith("poc/")) and name.startswith("test_") and path.endswith(".py")


def section_of(path: str) -> str:
    if path.startswith("scripts/"):
        return "gates"
    if path.startswith("poc/doom/"):
        return "doom"
    if path.startswith("poc/console/") or path.startswith("poc/page/") or path == "poc/panel.py":
        return "console_page"
    if path in AI_SEAT_FILES:
        return "ai_seat"
    return "mesh"


def clean_summary(text: str, limit: int = 140) -> str:
    text = " ".join(text.replace("|", "/").replace("`", "'").split()).strip()
    if len(text) <= limit:
        return text
    cut = text[: limit - 3].rsplit(" ", 1)[0]
    return (cut or text[: limit - 3]) + "..."


def shell_summary(source: str) -> str:
    for line in source.splitlines():
        s = line.strip()
        if not s or s.startswith("#!"):
            continue
        if s.startswith("#"):
            body = s.lstrip("#").strip()
            if body and not set(body) <= {"-", "=", "*"}:
                return clean_summary(body)
        elif s.startswith("set "):
            continue
        else:
            break
    return "-"


def py_summary(tree: ast.AST, source: str) -> str:
    doc = ast.get_docstring(tree)
    if doc:
        for line in doc.splitlines():
            if line.strip():
                return clean_summary(line)
    return shell_summary(source)


def resolve_module(name: str, current_dir: str, by_dir: dict[tuple[str, str], str], by_stem: dict[str, list[str]]) -> str | None:
    parts = [p for p in name.split(".") if p]
    if not parts:
        return None
    # Dotted path relative to repo root (e.g. poc.admission, scripts.features)
    dotted = "/".join(parts) + ".py"
    for paths in by_stem.values():
        if dotted in paths:
            return dotted
    stem = parts[-1]
    if (current_dir, stem) in by_dir:
        return by_dir[(current_dir, stem)]
    for d in IMPORT_DIRS:
        if (d, stem) in by_dir:
            return by_dir[(d, stem)]
    matches = by_stem.get(stem, [])
    return matches[0] if len(matches) == 1 else None


def ast_internal_imports(path: str, tree: ast.AST, by_dir: dict[tuple[str, str], str], by_stem: dict[str, list[str]]) -> list[str]:
    current_dir = str(Path(path).parent)
    found: set[str] = set()
    for node in ast.walk(tree):
        candidates: list[str] = []
        if isinstance(node, ast.Import):
            candidates.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            candidates.append(node.module)
            for alias in node.names:
                if alias.name != "*":
                    candidates.append(f"{node.module}.{alias.name}")
        for cand in candidates:
            target = resolve_module(cand, current_dir, by_dir, by_stem)
            if target and target != path:
                found.add(target)
    return sorted(found)


def inspect_repo(cat: dict, files: list[str] | None = None) -> list[dict]:
    """Extract deterministic metadata for every tracked runtime module, CLI/shell entrypoint and gate script."""
    tracked = sorted(features.tracked() if files is None else files)
    targets = [p for p in tracked if is_runtime_or_gate(p) and (ROOT / p).is_file()]
    tests = [p for p in tracked if is_unit_test(p) and (ROOT / p).is_file()]

    py_targets = [p for p in targets if p.endswith(".py")]
    by_dir: dict[tuple[str, str], str] = {}
    by_stem: dict[str, list[str]] = {}
    for p in py_targets:
        stem = Path(p).stem
        by_dir[(str(Path(p).parent), stem)] = p
        by_stem.setdefault(stem, []).append(p)

    # Index unit tests -> covered runtime targets via AST imports and explicit file mentions.
    token_re = re.compile(r"[\w.-]+")
    target_names = [(p, Path(p).name) for p in targets]
    test_covers: dict[str, set[str]] = {p: set() for p in targets}
    for tp in tests:
        src = (ROOT / tp).read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(src, filename=tp)
        except SyntaxError:
            tree = None
        if tree is not None:
            for dep in ast_internal_imports(tp, tree, by_dir, by_stem):
                if dep in test_covers:
                    test_covers[dep].add(tp)
        tokens = set(token_re.findall(src))
        for p, name in target_names:
            if p in src:
                test_covers[p].add(tp)
            elif (name.endswith((".py", ".sh")) or name == "edge-mesh") and name in tokens:
                test_covers[p].add(tp)
            elif p in ("poc/mesh", "poc/kc") and (f'"{name}"' in src or f"/{name}" in src):
                test_covers[p].add(tp)

    rows: list[dict] = []
    for p in targets:
        src = (ROOT / p).read_text(encoding="utf-8", errors="replace")
        imports: list[str] = []
        if p.endswith(".py"):
            tree = ast.parse(src, filename=p)
            summary = py_summary(tree, src)
            imports = ast_internal_imports(p, tree, by_dir, by_stem)
        else:
            summary = shell_summary(src)
        feats = sorted(
            f["id"]
            for f in cat.get("features") or []
            if any(fnmatch.fnmatchcase(p, g) for g in (f.get("paths") or []))
        )
        rows.append(
            {
                "path": p,
                "section": section_of(p),
                "summary": summary,
                "imports": imports,
                "features": feats,
                "tests": sorted(test_covers[p]),
            }
        )
    return rows


def seal(data: list[dict]) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def mermaid_graph(rows: list[dict]) -> list[str]:
    edges = sorted((r["path"], dep) for r in rows for dep in r["imports"])
    active = {p for pair in edges for p in pair}
    subgraphs = (
        ("mesh_core", "Mesh and admission", lambda p: section_of(p) == "mesh"),
        ("console", "Consoles", lambda p: p.startswith("poc/console/") or p == "poc/panel.py"),
        ("page", "Public and live page", lambda p: p.startswith("poc/page/")),
        ("seat", "AI gateway, brains and seat", lambda p: section_of(p) == "ai_seat"),
        ("doom", "Doom container runtime", lambda p: p.startswith("poc/doom/")),
        ("gates", "Catalog and CI gates", lambda p: p.startswith("scripts/")),
    )
    nid = lambda p: "m_" + re.sub(r"\W", "_", p)  # noqa: E731
    lines = ["```mermaid", "flowchart LR"]
    for gid, title, pred in subgraphs:
        nodes = sorted(p for p in active if pred(p))
        if not nodes:
            continue
        lines.append(f'  subgraph {gid}["{title}"]')
        for p in nodes:
            lines.append(f'    {nid(p)}["{p}"]')
        lines.append("  end")
    for a, b in edges:
        lines.append(f"  {nid(a)} --> {nid(b)}")
    lines.append("```")
    return lines


def markdown(cat: dict, files: list[str] | None = None) -> str:
    data = inspect_repo(cat, files=files)
    py_count = sum(1 for r in data if r["path"].endswith(".py"))
    sh_count = len(data) - py_count
    edge_count = sum(len(r["imports"]) for r in data)
    out = [
        "---",
        "tipo: doc",
        "id: k8s-lan-party-codebase",
        "version: 1.0.0",
        "fecha_alta: 2026-12-26",
        f"fecha_ultimo_cambio: {cat['meta']['fecha_ultimo_cambio']}",
        "categoria: plataforma",
        "dueno_agente: casa-orquestador",
        "pieza: k8s-lan-party",
        "meta: ../meta.yml",
        "depende_de: [docs/FEATURES.yml, scripts/codebase.py]",
        "lo_usan: [README.md, CONTRIBUTING.md]",
        "docs: [docs/FEATURES.yml, docs/LEARN.md]",
        "scripts: [scripts/codebase.py]",
        "runbooks: []",
        "tags: [codebase, architecture, ast, generated]",
        "---",
        "",
        "# Codebase X-ray: every module, its imports, features and tests",
        "",
        f"<!-- codebase-source-sha256: {seal(data)} -->",
        "<!-- GENERATED by scripts/codebase.py from tracked sources and docs/FEATURES.yml. Do not edit: run `make codebase`. "
        "`make codebase-check` and `make test` fail when this file is stale. -->",
        "",
        f"A deterministic map of this repository ({len(data)} files: {py_count} Python modules, {sh_count} shell/CLI entrypoints, "
        f"{edge_count} internal Python import edges). Built with Python's standard library (`ast`, `hashlib`) and "
        "[`docs/FEATURES.yml`](FEATURES.yml) — no network, no language model, no clock: the same git tree produces the exact same bytes.",
        "",
        "## Runtime Python import graph",
        "",
        *mermaid_graph(data),
        "",
    ]
    fmt = lambda items: ", ".join(f"`{x}`" for x in items) if items else "-"  # noqa: E731
    for sid, title in SECTIONS:
        mine = [r for r in data if r["section"] == sid]
        if not mine:
            continue
        out += [
            f"## {title}",
            "",
            "| File | Summary | Internal imports | Features | Unit tests |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
        for r in mine:
            out.append(f"| `{r['path']}` | {r['summary']} | {fmt(r['imports'])} | {fmt(r['features'])} | {fmt(r['tests'])} |")
        out.append("")
    return "\n".join(out)


def stale(cat: dict | None = None, files: list[str] | None = None) -> list[str]:
    cat = features.load() if cat is None else cat
    want = markdown(cat, files=files)
    if not DOC.is_file() or DOC.read_text(encoding="utf-8") != want:
        return [f"{DOC.relative_to(ROOT)}: stale; run `make codebase`"]
    return []


def main() -> int:
    cmd = (sys.argv[1:2] or [""])[0]
    cat = features.load()
    if cmd == "write":
        rows = inspect_repo(cat)
        text = markdown(cat)
        DOC.write_text(text, encoding="utf-8")
        print(f"wrote {DOC.relative_to(ROOT)} ({len(rows)} files, seal {seal(rows)[:12]})")
        return 0
    if cmd == "check":
        problems = stale(cat)
        print("\n".join(problems) or "docs/CODEBASE.md: matches the current tree")
        return 1 if problems else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
