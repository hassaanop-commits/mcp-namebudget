"""Client and provider naming profiles.

Each profile describes how one MCP client (or one model API that MCP tools are
eventually forwarded to) turns an MCP tool name into the name the model sees,
and which constraints that final name must satisfy.

Every limit below is taken from a public source, linked in ``source``. Clients
change; treat the profiles as data and override them with ``--profiles`` when
your client behaves differently.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Profile:
    """How one client exposes MCP tool names to a model."""

    key: str
    title: str
    #: Template for the name the model sees. ``{server}`` and ``{tool}`` are
    #: substituted. ``None`` means the composed name is not documented and only
    #: ``budget`` (len(server) + len(tool)) is checked.
    template: str | None
    #: Maximum length of the composed name (or of server + tool when
    #: ``template`` is None).
    max_len: int
    #: Regular expression the composed name must fully match. ``None`` = no
    #: character constraint is known.
    pattern: str | None
    #: True when tools from all configured servers share one namespace in this
    #: client, so equal composed names collide across servers.
    shared_namespace: bool
    source: str
    notes: str = ""
    extra: dict = field(default_factory=dict)

    def compose(self, server: str, tool: str) -> str:
        if self.template is None:
            return tool
        return self.template.format(server=server, tool=tool)

    def measured_length(self, server: str, tool: str) -> int:
        if self.template is None:
            return len(server) + len(tool)
        return len(self.compose(server, tool))

    def overhead(self, server: str) -> int:
        """Characters the client adds around the tool name for ``server``."""
        if self.template is None:
            return len(server)
        return len(self.compose(server, ""))

    def matches(self, name: str) -> bool:
        if self.pattern is None:
            return True
        return re.fullmatch(self.pattern, name) is not None


SAFE_CHAR = re.compile(r"[A-Za-z0-9_-]")

BUILTIN_PROFILES: dict[str, Profile] = {
    "mcp-spec": Profile(
        key="mcp-spec",
        title="MCP specification (SEP-986)",
        template="{tool}",
        max_len=128,
        pattern=r"[A-Za-z0-9._-]{1,128}",
        shared_namespace=False,
        source="https://py.sdk.modelcontextprotocol.io/api/mcp/shared/tool_name_validation/",
        notes="Per-server rules only: names unique within a server, "
        "1-128 chars of A-Z a-z 0-9 _ - . (as validated by the MCP Python SDK).",
    ),
    "claude-code": Profile(
        key="claude-code",
        title="Claude Code (mcp__<server>__<tool>)",
        template="mcp__{server}__{tool}",
        max_len=64,
        pattern=r"[A-Za-z0-9_-]{1,64}",
        shared_namespace=True,
        source="https://www.drupal.org/project/mcp/issues/3569862",
        notes="Composed name is sent to the Anthropic API, which rejects names "
        "over 64 characters or outside ^[a-zA-Z0-9_-]{1,64}$.",
    ),
    "cursor": Profile(
        key="cursor",
        title="Cursor (server + tool <= 60)",
        template=None,
        max_len=60,
        pattern=None,
        shared_namespace=True,
        source="https://forum.cursor.com/t/google-gws-cli-tool-names-too-long/153918/4",
        notes="Cursor filters tools whose server name plus tool name exceeds 60 "
        "characters; same-named tools on two servers have been reported to "
        "route to the first server (forum thread 91168).",
    ),
    "openai": Profile(
        key="openai",
        title="OpenAI function tools (name passed through unprefixed)",
        template="{tool}",
        max_len=64,
        pattern=r"[A-Za-z0-9_-]{1,64}",
        shared_namespace=True,
        source="https://community.openai.com/t/clarifying-tool-name-rules-for-mcp-and-openai-apis/1365988",
        notes="tools[].function.name must match ^[a-zA-Z0-9_-]{1,64}$; frameworks "
        "that flatten several MCP servers without a prefix share one namespace.",
    ),
    "gemini": Profile(
        key="gemini",
        title="Gemini function declarations (name passed through unprefixed)",
        template="{tool}",
        max_len=64,
        pattern=r"[A-Za-z_][A-Za-z0-9_.:-]{0,63}",
        shared_namespace=True,
        source="https://github.com/google-gemini/gemini-cli/pull/12941",
        notes="Must start with a letter or underscore; letters, digits, _ . : - "
        "allowed; at most 64 characters.",
    ),
}

DEFAULT_PROFILES = ("mcp-spec", "claude-code", "cursor", "openai", "gemini")


def load_profiles(path: str | Path) -> dict[str, Profile]:
    """Load extra or overriding profiles from a JSON file.

    The file holds an object keyed by profile key; each value has the
    :class:`Profile` fields except ``key``.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out: dict[str, Profile] = {}
    for key, spec in data.items():
        out[key] = Profile(
            key=key,
            title=spec.get("title", key),
            template=spec.get("template"),
            max_len=int(spec["max_len"]),
            pattern=spec.get("pattern"),
            shared_namespace=bool(spec.get("shared_namespace", True)),
            source=spec.get("source", ""),
            notes=spec.get("notes", ""),
        )
    return out
