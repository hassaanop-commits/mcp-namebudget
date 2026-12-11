import json
from pathlib import Path

import pytest

from mcp_namebudget import BUILTIN_PROFILES, Profile, Tool, check, load_inputs, sanitize
from mcp_namebudget.cli import main

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "servers"
P = BUILTIN_PROFILES


def rules(findings, profile=None, severity=None):
    return sorted(
        (f.rule, f.server, f.tool)
        for f in findings
        if (profile is None or f.profile == profile) and (severity is None or f.severity == severity)
    )


# --- regression cases taken from public bug reports -------------------------

def test_drupal_tool_api_name_overflows_claude_code():
    # drupal.org/project/mcp/issues/3569862
    tools = [Tool("drupal-local", "tools_ai_agent_agent___add_default_information_tool")]
    findings, budgets = check(tools, [P["claude-code"]])
    assert rules(findings) == [("length", "drupal-local", tools[0].name)]
    assert findings[0].model_name == "mcp__drupal-local__tools_ai_agent_agent___add_default_information_tool"
    assert "70 chars" in findings[0].message
    assert budgets[0].max_server_name_len == 6


def test_cursor_combined_limit_is_server_plus_tool():
    # forum.cursor.com/t/google-gws-cli-tool-names-too-long/153918
    ok = Tool("gws", "x" * 50)
    bad = Tool("google_workspace", "x" * 50)
    findings, _ = check([ok], [P["cursor"]])
    assert findings == []
    findings, _ = check([bad], [P["cursor"]])
    assert rules(findings) == [("length", "google_workspace", "x" * 50)]


def test_cursor_exactly_sixty_is_allowed():
    # The PostHog thread: exactly 60 must not be flagged.
    findings, _ = check([Tool("posthog", "y" * 53)], [P["cursor"]])
    assert findings == []
    findings, _ = check([Tool("posthog", "y" * 54)], [P["cursor"]])
    assert [f.rule for f in findings] == ["length"]


def test_same_tool_name_on_two_servers_collides_in_shared_namespace():
    # forum.cursor.com/t/mcp-tools-with-name-conflicts-arent-routed-correctly/91168
    tools = [Tool("github", "list_issues"), Tool("linear", "list_issues")]
    findings, _ = check(tools, [P["cursor"], P["openai"], P["claude-code"]])
    assert rules(findings, "cursor") == [
        ("duplicate", "github", "list_issues"), ("duplicate", "linear", "list_issues")]
    assert rules(findings, "openai") == rules(findings, "cursor")
    assert rules(findings, "claude-code") == []  # server prefix disambiguates


def test_openai_rejects_66_char_name():
    # community.openai.com/t/.../1365988 : "maximum length 64 ... length 66"
    findings, _ = check([Tool("s", "a" * 66)], [P["openai"]])
    assert [f.rule for f in findings] == ["length"]
    assert "66 chars" in findings[0].message


# --- character rules ----------------------------------------------------------

def test_dot_is_spec_valid_but_rejected_by_openai_and_claude_code():
    tools = [Tool("analytics", "reports.run")]
    findings, _ = check(tools, [P["mcp-spec"], P["openai"], P["claude-code"], P["gemini"]])
    assert rules(findings, "mcp-spec") == []
    assert rules(findings, "gemini") == []
    assert rules(findings, "openai") == [("charset", "analytics", "reports.run")]
    assert rules(findings, "claude-code") == [("charset", "analytics", "reports.run")]
    assert "'.'" in [f for f in findings if f.profile == "openai"][0].message


def test_gemini_first_character_rule():
    findings, _ = check([Tool("s", "3d_render")], [P["gemini"]])
    assert [f.rule for f in findings] == ["charset"]
    assert "first character" in findings[0].message


def test_server_name_characters_count_for_prefixing_clients():
    findings, _ = check([Tool("my.server", "run")], [P["claude-code"]])
    assert [f.rule for f in findings] == ["charset"]


def test_long_and_bad_chars_reports_both():
    name = "a" * 70 + "."
    findings, _ = check([Tool("s", name)], [P["openai"]])
    assert sorted(f.rule for f in findings) == ["charset", "length"]


def test_pure_length_failure_is_not_a_charset_failure():
    findings, _ = check([Tool("s", "a" * 65)], [P["openai"]])
    assert [f.rule for f in findings] == ["length"]


# --- collisions -----------------------------------------------------------------

def test_rewrite_collision_only_when_rewrite_is_needed():
    tools = [Tool("a", "reports.run"), Tool("a", "reports_run")]
    findings, _ = check(tools, [P["openai"], P["gemini"], P["mcp-spec"]])
    assert {f.rule for f in findings if f.profile == "openai"} == {"charset", "rewrite-collision"}
    assert [f for f in findings if f.profile in ("gemini", "mcp-spec")] == []


def test_case_collision_warning():
    findings, _ = check([Tool("a", "Query"), Tool("a", "query")], [P["openai"]])
    assert {(f.rule, f.severity) for f in findings} == {("case-collision", "warning")}


def test_truncation_collision():
    base = "x" * 64
    tools = [Tool("a", base + "_one"), Tool("a", base + "_two")]
    findings, _ = check(tools, [P["openai"]])
    assert ("truncation-collision", "a", base + "_one") in rules(findings)


def test_mcp_spec_duplicates_are_per_server_only():
    tools = [Tool("a", "run"), Tool("b", "run"), Tool("c", "go"), Tool("c", "go")]
    findings, _ = check(tools, [P["mcp-spec"]])
    assert rules(findings) == [("duplicate", "c", "go"), ("duplicate", "c", "go")]


def test_sanitize():
    assert sanitize("a.b/c d") == "a_b_c_d"
    assert sanitize("ok-name_1") == "ok-name_1"


# --- budgets --------------------------------------------------------------------

def test_budget_for_unprefixed_profile_ignores_server_name():
    _, budgets = check([Tool("a-very-long-server-name", "t")], [P["openai"]])
    assert budgets[0].max_server_name_len is None
    assert budgets[0].headroom == 63


def test_custom_profile():
    prof = Profile("tight", "Tight", "{server}.{tool}", 10, r"[a-z.]{1,10}", True, "")
    findings, budgets = check([Tool("ab", "cdefghij")], [prof])
    assert [f.rule for f in findings] == ["length"]
    assert budgets[0].max_server_name_len == 1


# --- loading and CLI -------------------------------------------------------------

def test_load_formats(tmp_path):
    (tmp_path / "bare.json").write_text(json.dumps([{"name": "a"}, "b"]))
    (tmp_path / "wrapped.json").write_text(json.dumps({"tools": [{"name": "c"}]}))
    bundle = tmp_path / "bundle.json"
    bundle.write_text(json.dumps({"servers": {"x": {"tools": [{"name": "d"}]}, "y": ["e"]}}))
    tools = load_inputs([str(tmp_path / "bare.json"), f"alias={tmp_path / 'wrapped.json'}", str(bundle)])
    assert [(t.server, t.name) for t in tools] == [
        ("bare", "a"), ("bare", "b"), ("alias", "c"), ("x", "d"), ("y", "e")]


def test_load_rejects_bad_document(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text(json.dumps({"nope": 1}))
    with pytest.raises(ValueError):
        load_inputs([str(p)])


def test_cli_examples_exit_code_and_json(capsys):
    assert main(["check", str(EXAMPLES), "--format", "json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["tools"] == 45
    summary = {row["profile"]: row for row in data["summary"]}
    assert summary["claude-code"]["errors"] == 6
    assert summary["cursor"]["tools_with_errors"] == 9


def test_cli_clean_input_exits_zero(tmp_path, capsys):
    p = tmp_path / "ok.json"
    p.write_text(json.dumps({"tools": [{"name": "search"}, {"name": "fetch"}]}))
    assert main(["check", str(p)]) == 0
    assert "0/2" in capsys.readouterr().out


def test_cli_unknown_profile(capsys):
    assert main(["check", str(EXAMPLES), "--client", "nope"]) == 2


def test_cli_fail_on_never(capsys):
    assert main(["check", str(EXAMPLES), "--fail-on", "never", "--format", "markdown"]) == 0


def test_cli_profiles_lists_sources(capsys):
    assert main(["profiles"]) == 0
    out = capsys.readouterr().out
    for key in BUILTIN_PROFILES:
        assert key in out
