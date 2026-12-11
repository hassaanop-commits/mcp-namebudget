"""Load MCP tools/list dumps and check composed tool names against profiles."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

from .profiles import Profile

_UNSAFE = re.compile(r"[^A-Za-z0-9_-]")


@dataclass(frozen=True)
class Tool:
    server: str
    name: str


@dataclass(frozen=True)
class Finding:
    profile: str
    severity: str  # "error" | "warning"
    rule: str
    server: str
    tool: str
    model_name: str
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Budget:
    profile: str
    server: str
    tools: int
    longest_tool: str
    longest_measured: int
    max_len: int
    headroom: int
    max_server_name_len: int | None  # longest server name for which every tool fits

    def to_dict(self) -> dict:
        return asdict(self)


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #

def _extract_tools(doc) -> list[dict]:
    """Accept a JSON-RPC tools/list response, its result, or a bare list."""
    if isinstance(doc, list):
        return doc
    if isinstance(doc, dict):
        if "result" in doc and isinstance(doc["result"], dict):
            return _extract_tools(doc["result"])
        if "tools" in doc and isinstance(doc["tools"], list):
            return doc["tools"]
    raise ValueError("expected a tools/list response, {'tools': [...]} or a list of tools")


def tools_from_document(server: str, doc) -> list[Tool]:
    out = []
    for i, item in enumerate(_extract_tools(doc)):
        if isinstance(item, str):
            name = item
        elif isinstance(item, dict) and isinstance(item.get("name"), str):
            name = item["name"]
        else:
            raise ValueError(f"{server}: tool #{i} has no string 'name'")
        out.append(Tool(server=server, name=name))
    return out


def load_inputs(specs: Iterable[str]) -> list[Tool]:
    """Load tools from ``NAME=PATH`` specs, plain JSON paths, or directories.

    * ``NAME=PATH`` uses NAME as the MCP server name (the key in the client config).
    * ``PATH`` alone uses the file stem as the server name.
    * A directory loads every ``*.json`` file inside it.
    * A bundle file ``{"servers": {"name": <tools/list>, ...}}`` loads every server.
    """
    tools: list[Tool] = []
    for spec in specs:
        name = None
        path_s = spec
        if "=" in spec and not Path(spec).exists():
            name, path_s = spec.split("=", 1)
        path = Path(path_s)
        if path.is_dir():
            for child in sorted(path.glob("*.json")):
                tools.extend(_load_file(child, None))
        else:
            tools.extend(_load_file(path, name))
    return tools


def _load_file(path: Path, name: str | None) -> list[Tool]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(doc, dict) and isinstance(doc.get("servers"), dict) and name is None:
        out: list[Tool] = []
        for server, sub in doc["servers"].items():
            out.extend(tools_from_document(server, sub))
        return out
    return tools_from_document(name or path.stem, doc)


# --------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------- #

def sanitize(name: str) -> str:
    """The rewrite most clients apply: every unsafe character becomes '_'."""
    return _UNSAFE.sub("_", name)


def _pattern_problem(profile: Profile, name: str) -> str | None:
    """Describe a character/shape violation that is not merely about length."""
    if profile.pattern is None or profile.template is None or not name:
        return None
    cls = _charclass(profile.pattern)
    bad = sorted({c for c in name if not re.fullmatch(cls, c)})
    if bad:
        shown = " ".join(repr(c) for c in bad)
        return f"contains characters not allowed by {profile.key}: {shown}"
    probe = name[: profile.max_len]
    if not re.fullmatch(profile.pattern, probe):
        return f"does not match {profile.key} pattern ^{profile.pattern}$ (check the first character)"
    return None


def _charclass(pattern: str) -> str:
    """Return the last character class in a profile pattern (the body class)."""
    classes = re.findall(r"\[[^\]]*\]", pattern)
    return classes[-1] if classes else "."


def check(tools: list[Tool], profiles: Iterable[Profile]) -> tuple[list[Finding], list[Budget]]:
    findings: list[Finding] = []
    budgets: list[Budget] = []
    profiles = list(profiles)

    by_server: dict[str, list[Tool]] = defaultdict(list)
    for t in tools:
        by_server[t.server].append(t)

    for p in profiles:
        # ---- per-tool length and charset ---------------------------------
        for t in tools:
            model_name = p.compose(t.server, t.name)
            measured = p.measured_length(t.server, t.name)
            if measured > p.max_len:
                what = "server + tool name" if p.template is None else "name"
                findings.append(Finding(
                    p.key, "error", "length", t.server, t.name, model_name,
                    f"{what} is {measured} chars; limit is {p.max_len} "
                    f"(over by {measured - p.max_len})",
                ))
            problem = _pattern_problem(p, model_name)
            if problem:
                findings.append(Finding(p.key, "error", "charset", t.server, t.name, model_name, problem))

        # ---- collisions ---------------------------------------------------
        scopes = [tools] if p.shared_namespace else list(by_server.values())
        for scope in scopes:
            findings.extend(_collisions(p, scope))

        # ---- budgets ------------------------------------------------------
        for server, stools in sorted(by_server.items()):
            longest = max(stools, key=lambda t: (len(t.name), t.name))
            measured = p.measured_length(server, longest.name)
            if p.template is None:
                max_server: int | None = p.max_len - len(longest.name)
            elif "{server}" in p.template:
                fixed = len(p.template.format(server="", tool=""))
                max_server = p.max_len - fixed - len(longest.name)
            else:
                max_server = None  # the server name never reaches the model
            budgets.append(Budget(
                profile=p.key, server=server, tools=len(stools),
                longest_tool=longest.name, longest_measured=measured,
                max_len=p.max_len, headroom=p.max_len - measured,
                max_server_name_len=max_server,
            ))
    return findings, budgets


def _collisions(p: Profile, scope: list[Tool]) -> list[Finding]:
    out: list[Finding] = []
    groups: dict[str, list[Tool]] = defaultdict(list)
    for t in scope:
        groups[p.compose(t.server, t.name)].append(t)

    for model_name, ts in groups.items():
        if len(ts) > 1:
            where = ", ".join(f"{t.server}/{t.name}" for t in ts)
            for t in ts:
                out.append(Finding(
                    p.key, "error", "duplicate", t.server, t.name, model_name,
                    f"{len(ts)} tools present the same name to the model ({where}); "
                    "only one can be reached reliably",
                ))

    unique = sorted(groups)

    # Names that differ only by case.
    folded: dict[str, list[str]] = defaultdict(list)
    for n in unique:
        folded[n.lower()].append(n)
    for names in folded.values():
        if len(names) > 1:
            for n in names:
                t = groups[n][0]
                out.append(Finding(
                    p.key, "warning", "case-collision", t.server, t.name, n,
                    "differs from " + ", ".join(m for m in names if m != n) + " only by letter case",
                ))

    # Names that only become distinct-but-equal after the usual sanitization.
    if p.pattern is not None and p.template is not None:
        rewritten: dict[str, list[str]] = defaultdict(list)
        for n in unique:
            rewritten[sanitize(n)].append(n)
        for target, names in rewritten.items():
            # Only a problem when the client actually has to rewrite one of them.
            needs_rewrite = any(_pattern_problem(p, n) for n in names)
            if len(names) > 1 and needs_rewrite:
                for n in names:
                    t = groups[n][0]
                    out.append(Finding(
                        p.key, "warning", "rewrite-collision", t.server, t.name, n,
                        f"after replacing unsafe characters with '_' this becomes {target!r}, "
                        "the same as " + ", ".join(m for m in names if m != n),
                    ))

    # Names that would collide if the client truncates to the limit.
    if p.template is not None:
        truncated: dict[str, list[str]] = defaultdict(list)
        for n in unique:
            if len(n) > p.max_len:
                truncated[n[: p.max_len]].append(n)
        for n in unique:
            if len(n) <= p.max_len and n in truncated:
                truncated[n].append(n)
        for prefix, names in truncated.items():
            if len(names) > 1:
                for n in names:
                    t = groups[n][0]
                    out.append(Finding(
                        p.key, "warning", "truncation-collision", t.server, t.name, n,
                        f"truncated to {p.max_len} chars this becomes {prefix!r}, "
                        "the same as " + ", ".join(m for m in names if m != n),
                    ))
    return out
