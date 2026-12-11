# mcp-namebudget

[![CI](https://github.com/hassaanop-commits/mcp-namebudget/actions/workflows/ci.yml/badge.svg)](https://github.com/hassaanop-commits/mcp-namebudget/actions/workflows/ci.yml)

Check MCP tool names the way each client will present them to the model, and catch the length overflows, illegal characters and cross-server collisions that a spec-compliant server can still trigger.

## The problem

An MCP tool name can be valid under the MCP specification and still break in a real client, because the client changes the name before the model sees it:

- **Claude Code** prefixes every tool as `mcp__<server>__<tool>` and sends the result to an API that allows at most 64 characters. A Drupal tool named `tools_ai_agent_agent___add_default_information_tool` on a server keyed `drupal-local` failed with `String should have at most 64 characters` ([drupal.org #3569862](https://www.drupal.org/project/mcp/issues/3569862), [#3528937](https://www.drupal.org/node/3528937)). The same failure was reported for remote connectors added through Claude.ai ([claude-code #20643](https://claudeissues.com/issue/20643-mcp-tool-names-can-exceed-64-character-api-limit-causing-session-breaking-errors)).
- **Cursor** filters out tools whose server name plus tool name is longer than 60 characters ([Cursor forum](https://forum.cursor.com/t/google-gws-cli-tool-names-too-long/153918/4), [PostHog report](https://forum.cursor.com/t/posthog-mcp-tool-names-too-long/155408)), and when two servers expose the same tool name, calls have been reported to go to the first server ([Cursor forum](https://forum.cursor.com/t/mcp-tools-with-name-conflicts-arent-routed-correctly/91168)).
- **OpenAI** rejects function names outside `^[a-zA-Z0-9_-]{1,64}$`, so dotted names that MCP allows fail, as do names over 64 characters ([OpenAI community](https://community.openai.com/t/clarifying-tool-name-rules-for-mcp-and-openai-apis/1365988)). Duplicate names from different servers have hung agent runs ([openai-agents-python #1167](https://github.com/openai/openai-agents-python/issues/1167)).
- **Gemini** requires a leading letter or underscore and at most 64 characters ([gemini-cli #12941](https://github.com/google-gemini/gemini-cli/pull/12941)).
- The **MCP spec** allows up to 128 characters and the `.` character, as validated by the [MCP Python SDK](https://py.sdk.modelcontextprotocol.io/api/mcp/shared/tool_name_validation/) under [SEP-986](https://modelcontextprotocol.io/community/seps/986-specify-format-for-tool-names).

Existing linters check one server's names against one provider's rules. Some of these failures only appear when you know the server key a user picked and the other servers installed beside it, and that is the part `mcp-namebudget` checks.

## How it works

1. **Load** one or more `tools/list` dumps, each tied to the server key used in the client config (`github=github.json`, a file stem, a directory, or a bundle file).
2. **Compose** the name each client profile shows to the model (`mcp__github__list_issues`, `list_issues`, ...).
3. **Check** each composed name:

| rule | severity | meaning |
|---|---|---|
| `length` | error | composed name (or server + tool for Cursor) is over the profile's limit |
| `charset` | error | contains characters the profile rejects, or starts with a character the profile does not allow first |
| `duplicate` | error | two tools show the model the same name (across servers when the client has one shared namespace, within a server otherwise) |
| `rewrite-collision` | warning | a client that replaces unsafe characters with `_` would map two different tools to one name |
| `truncation-collision` | warning | a client that truncates to the limit would map two different tools to one name |
| `case-collision` | warning | names differ only by letter case |

4. **Budget**: for every server and profile, report the longest server key that still lets every tool fit, so the fix is often renaming one config key, not the tools.

Profiles are plain data (`mcp-namebudget profiles` prints each one with its source). Override or add profiles with `--profiles my-profiles.json`.

## Results

### Reproducing public bug reports

Each row is a regression test in `tests/test_namebudget.py`.

| reported failure | source | mcp-namebudget result |
|---|---|---|
| Drupal Tool API name too long in Claude Code | drupal.org #3569862 | `length` error: 70 chars, limit 64. The issue text says 69; counting the quoted name gives 70 |
| Long tool names filtered by Cursor under server `google_workspace` | Cursor forum 153918 | `length` error for a 50-char tool under a 16-char key; passes under `gws` |
| Exactly 60 characters wrongly flagged by Cursor | Cursor forum 155408 | 60 is accepted, 61 is not |
| `list_issues` on both GitHub and Linear routed to the wrong server | Cursor forum 91168 | `duplicate` error for Cursor and OpenAI profiles; none for Claude Code (prefix disambiguates) |
| 66-char name rejected by OpenAI | OpenAI community 1365988 | `length` error: 66 chars, limit 64 |

### Example configuration

`examples/servers/` has six illustrative `tools/list` fixtures (45 tools), modelled on the reports above and on common server naming styles. They are not verbatim dumps of those products' servers. Output of `mcp-namebudget check examples/servers`:

| profile | errors | warnings | tools failing |
|---|---:|---:|---:|
| mcp-spec | 1 | 2 | 1/45 |
| claude-code | 6 | 4 | 6/45 |
| cursor | 9 | 2 | 9/45 |
| openai | 9 | 4 | 9/45 |
| gemini | 7 | 2 | 7/45 |

Only 1 of the 45 names breaks the MCP spec, but the same set fails in every client profile, and the failing tools differ by client: dotted names fail OpenAI and Claude Code but pass Gemini, while the GitHub/Linear duplicates fail every unprefixed client but not Claude Code.

## Install

```bash
pip install git+https://github.com/hassaanop-commits/mcp-namebudget
```

Python 3.10+, no runtime dependencies.

## Usage

Dump each server's `tools/list` result to JSON (for example from MCP Inspector), then:

```console
$ mcp-namebudget check examples/servers/drupal-local.json --client claude-code,cursor
mcp-namebudget: 3 tools from 1 server (drupal-local)

profile      errors warnings  tools failing
claude-code       1        0  1/3
cursor            1        0  1/3

== Claude Code (mcp__<server>__<tool>)
  ERROR   length               drupal-local/tools_ai_agent_agent___add_default_information_tool
          -> mcp__drupal-local__tools_ai_agent_agent___add_default_information_tool: name is 70 chars; limit is 64 (over by 6)

== Cursor (server + tool <= 60)
  ERROR   length               drupal-local/tools_ai_agent_agent___add_default_information_tool
          -> tools_ai_agent_agent___add_default_information_tool: server + tool name is 63 chars; limit is 60 (over by 3)

Suggested fixes
  [claude-code] drupal-local: rename the server key to at most 6 chars (now 12), or shorten 'tools_ai_agent_agent___add_default_information_tool'
  [cursor] drupal-local: rename the server key to at most 9 chars (now 12), or shorten 'tools_ai_agent_agent___add_default_information_tool'
```

Check a whole multi-server setup, naming each server by its config key:

```console
$ mcp-namebudget check github=examples/servers/github.json linear=examples/servers/linear.json --client claude-code,openai --format markdown
| profile | errors | warnings | tools failing |
|---|---:|---:|---:|
| claude-code | 0 | 0 | 0/17 |
| openai | 6 | 0 | 6/17 |
...
```

Options:

- `--client a,b`: profiles to check (default: `mcp-spec,claude-code,cursor,openai,gemini`)
- `--format text|markdown|json`: JSON includes per-server budgets and the suggested fixes
- `--fail-on error|warning|never`: exit code policy for CI (default `error`, exit 1)
- `--profiles FILE`: extra or overriding profiles, e.g. `{"my-client": {"template": "{server}_{tool}", "max_len": 64, "pattern": "[A-Za-z0-9_-]{1,64}"}}`

As a library:

```python
from mcp_namebudget import BUILTIN_PROFILES, Tool, check

findings, budgets = check([Tool("github", "list_issues"), Tool("linear", "list_issues")],
                          [BUILTIN_PROFILES["openai"]])
```

### For server authors

Add a CI step that dumps your own `tools/list` and runs `mcp-namebudget check myserver=tools.json`. For prefixing clients, the `budgets` field in the JSON output tells you how long a server key your users can choose before something breaks. Document that limit in your README.

## Limits

- Client behaviour is taken from public bug reports and docs, not from client source code. Cursor's composed name is undocumented, so only its 60-character server + tool rule is checked. Clients change; check `mcp-namebudget profiles` against your client version and override when needed.
- `rewrite-collision` and `truncation-collision` assume the common rewrite (unsafe character → `_`) and plain truncation. Clients that hash or number names (for example ToolUniverse's shortening) avoid some of these collisions.
- Only names are checked. Description quality, schema compatibility and semantic overlap between tools ("search" vs "web_search") are out of scope; see the references for tools that cover those.
- The example fixtures are illustrative, not captured from production servers.

## References

- MCP SEP-986, tool name format: https://modelcontextprotocol.io/community/seps/986-specify-format-for-tool-names
- MCP Python SDK tool name validation: https://py.sdk.modelcontextprotocol.io/api/mcp/shared/tool_name_validation/
- Drupal MCP issue #3569862 (Claude Code prefix overflow): https://www.drupal.org/project/mcp/issues/3569862
- Cursor forum, 60-character server + tool limit: https://forum.cursor.com/t/google-gws-cli-tool-names-too-long/153918/4
- Cursor forum, same-name tools mis-routed: https://forum.cursor.com/t/mcp-tools-with-name-conflicts-arent-routed-correctly/91168
- OpenAI community, MCP vs OpenAI tool name rules: https://community.openai.com/t/clarifying-tool-name-rules-for-mcp-and-openai-apis/1365988
- gemini-cli #12941, function name sanitization: https://github.com/google-gemini/gemini-cli/pull/12941
- Microsoft Research, tool-space interference in MCP agents: https://www.microsoft.com/en-us/research/video/tool-space-interference-an-emerging-problem-for-llm-agents/
- ToolUniverse MCP name shortening: https://zitniklab.hms.harvard.edu/ToolUniverse/guide/mcp_name_shortening.html

## License

MIT © 2026 Muhammad Hassaan
