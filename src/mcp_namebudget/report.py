"""Render check results as text, Markdown or JSON."""

from __future__ import annotations

import json
from collections import Counter, defaultdict

from .core import Budget, Finding, Tool
from .profiles import Profile


def summarize(tools: list[Tool], profiles: list[Profile], findings: list[Finding]) -> list[dict]:
    rows = []
    for p in profiles:
        fs = [f for f in findings if f.profile == p.key]
        failing = {(f.server, f.tool) for f in fs if f.severity == "error"}
        rows.append({
            "profile": p.key,
            "tools": len(tools),
            "tools_with_errors": len(failing),
            "errors": sum(f.severity == "error" for f in fs),
            "warnings": sum(f.severity == "warning" for f in fs),
            "by_rule": dict(sorted(Counter(f.rule for f in fs).items())),
        })
    return rows


def advice(budgets: list[Budget], findings: list[Finding]) -> list[str]:
    """One fix per (profile, server) that has length errors."""
    over = {(f.profile, f.server) for f in findings if f.rule == "length"}
    lines = []
    for b in budgets:
        if (b.profile, b.server) not in over:
            continue
        if b.max_server_name_len is None or b.max_server_name_len < 1:
            lines.append(
                f"[{b.profile}] {b.server}: no server alias is short enough; tool "
                f"'{b.longest_tool}' itself must lose {-b.headroom} chars"
            )
        elif b.max_server_name_len < len(b.server):
            lines.append(
                f"[{b.profile}] {b.server}: rename the server key to at most "
                f"{b.max_server_name_len} chars (now {len(b.server)}), or shorten "
                f"'{b.longest_tool}'"
            )
    return lines


def render_text(tools, profiles, findings, budgets) -> str:
    out = []
    servers = sorted({t.server for t in tools})
    noun = "server" if len(servers) == 1 else "servers"
    out.append(f"mcp-namebudget: {len(tools)} tools from {len(servers)} {noun} "
               f"({', '.join(servers)})")
    out.append("")
    out.append(f"{'profile':<12} {'errors':>6} {'warnings':>8}  tools failing")
    for row in summarize(tools, profiles, findings):
        out.append(f"{row['profile']:<12} {row['errors']:>6} {row['warnings']:>8}  "
                   f"{row['tools_with_errors']}/{row['tools']}")
    by_profile: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        by_profile[f.profile].append(f)
    for p in profiles:
        fs = by_profile.get(p.key)
        if not fs:
            continue
        out.append("")
        out.append(f"== {p.title}")
        for f in sorted(fs, key=lambda f: (f.severity != "error", f.rule, f.server, f.tool)):
            out.append(f"  {f.severity.upper():7} {f.rule:<20} {f.server}/{f.tool}")
            out.append(f"          -> {f.model_name}: {f.message}")
    fixes = advice(budgets, findings)
    if fixes:
        out.append("")
        out.append("Suggested fixes")
        out.extend("  " + line for line in fixes)
    return "\n".join(out) + "\n"


def render_markdown(tools, profiles, findings, budgets) -> str:
    out = ["| profile | errors | warnings | tools failing |", "|---|---:|---:|---:|"]
    for row in summarize(tools, profiles, findings):
        out.append(f"| {row['profile']} | {row['errors']} | {row['warnings']} | "
                   f"{row['tools_with_errors']}/{row['tools']} |")
    if findings:
        out += ["", "| profile | severity | rule | tool | name seen by model |", "|---|---|---|---|---|"]
        for f in findings:
            out.append(f"| {f.profile} | {f.severity} | {f.rule} | `{f.server}/{f.tool}` | `{f.model_name}` |")
    return "\n".join(out) + "\n"


def render_json(tools, profiles, findings, budgets) -> str:
    return json.dumps({
        "tools": len(tools),
        "servers": sorted({t.server for t in tools}),
        "summary": summarize(tools, profiles, findings),
        "findings": [f.to_dict() for f in findings],
        "budgets": [b.to_dict() for b in budgets],
        "advice": advice(budgets, findings),
    }, indent=2) + "\n"


RENDERERS = {"text": render_text, "markdown": render_markdown, "json": render_json}
