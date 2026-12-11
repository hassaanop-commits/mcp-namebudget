"""Command-line interface: ``mcp-namebudget``."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .core import check, load_inputs
from .profiles import BUILTIN_PROFILES, DEFAULT_PROFILES, load_profiles
from .report import RENDERERS


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="mcp-namebudget",
        description="Check the tool names your MCP clients will actually send to the "
        "model: prefix length budgets, provider character rules and cross-server collisions.",
    )
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="check one or more tools/list dumps")
    c.add_argument("inputs", nargs="+", metavar="INPUT",
                   help="NAME=tools.json, tools.json (server = file stem), a directory "
                        "of *.json dumps, or a bundle {'servers': {...}}")
    c.add_argument("--client", default=",".join(DEFAULT_PROFILES),
                   help="comma-separated profiles to check (default: %(default)s)")
    c.add_argument("--profiles", help="JSON file with extra or overriding profiles")
    c.add_argument("--format", choices=sorted(RENDERERS), default="text")
    c.add_argument("--fail-on", choices=["error", "warning", "never"], default="error",
                   help="exit 1 when findings of this severity exist (default: error)")

    sub.add_parser("profiles", help="list built-in profiles and their sources")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    profiles = dict(BUILTIN_PROFILES)

    if args.command == "profiles":
        for p in profiles.values():
            limit = f"server+tool <= {p.max_len}" if p.template is None else f"<= {p.max_len}"
            print(f"{p.key:<12} {p.template or '(not documented)':<24} {limit:<18} {p.source}")
        return 0

    if args.profiles:
        profiles.update(load_profiles(args.profiles))
    selected = []
    for key in [k.strip() for k in args.client.split(",") if k.strip()]:
        if key not in profiles:
            print(f"mcp-namebudget: unknown profile {key!r}; known: {', '.join(profiles)}",
                  file=sys.stderr)
            return 2
        selected.append(profiles[key])

    try:
        tools = load_inputs(args.inputs)
    except (OSError, ValueError) as exc:
        print(f"mcp-namebudget: {exc}", file=sys.stderr)
        return 2

    findings, budgets = check(tools, selected)
    sys.stdout.write(RENDERERS[args.format](tools, selected, findings, budgets))

    if args.fail_on == "never":
        return 0
    levels = {"error"} if args.fail_on == "error" else {"error", "warning"}
    return 1 if any(f.severity in levels for f in findings) else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
