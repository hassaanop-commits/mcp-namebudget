"""mcp-namebudget: check MCP tool names as each client will present them to the model."""

from .core import Budget, Finding, Tool, check, load_inputs, sanitize, tools_from_document
from .profiles import BUILTIN_PROFILES, DEFAULT_PROFILES, Profile, load_profiles

__version__ = "0.1.0"

__all__ = [
    "BUILTIN_PROFILES", "DEFAULT_PROFILES", "Budget", "Finding", "Profile", "Tool",
    "check", "load_inputs", "load_profiles", "sanitize", "tools_from_document",
]
