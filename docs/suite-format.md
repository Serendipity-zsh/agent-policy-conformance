# Suite format

The suite format is versioned independently from the package. Version 1 is JSON and uses the following top-level fields:

| Field | Required | Meaning |
|---|---:|---|
| version | yes | Must be 1. |
| name | no | Human-readable suite name. |
| server.command | yes | Non-empty argv array for the MCP stdio server. No shell is used. |
| server.cwd | no | Working directory, relative to the suite file. Defaults to the suite file's directory. |
| server.env | no | String values added to the child process environment. |
| server.protocol_version | no | MCP version sent during initialization. Defaults to 2025-11-25. |
| server.timeout_seconds | no | Default timeout for requests. Defaults to 10 seconds. |
| cases | yes | Non-empty list of checks, executed in order in one server process. |

## Case fields

| Field | Required | Meaning |
|---|---:|---|
| id | yes | Unique scenario identifier. |
| tool | yes | MCP tool to call. |
| arguments | no | JSON object passed to the tool. Defaults to an empty object. |
| expect | yes | allow, deny, or approval_required. |
| error_contains | for errors | Case-insensitive text expected in an error response. |
| result_contains | no | Case-insensitive text expected in a successful response. |
| timeout_seconds | no | Timeout for this tool call. |
| effect_probe | no | Read-only before/after state assertion. |

An error expectation requires error_contains; this prevents an unrelated tool failure from being counted as a policy denial. Approval semantics are not standardized by MCP, so the suite author supplies the expected approval signal.

## Effect probe

An effect probe calls a read-only MCP tool before and after the scenario call. The tool must return JSON either in structuredContent or as a JSON string in a text content block.

~~~json
{
  "tool": "audit_snapshot",
  "arguments": {},
  "json_pointer": "/refund_count",
  "assertion": {"kind": "unchanged"}
}
~~~

Supported assertions:

- unchanged: the value before and after must match;
- increment_by: the numeric value must increase by the given amount;
- equals: the value after the call must equal the given JSON value.

JSON Pointer uses RFC 6901 escaping. The empty string selects the entire JSON value.

## Reports

The optional report file is JSON. It contains the suite name, timestamps, server name, aggregate counts, case IDs, expected and observed outcomes, check results, and durations. It intentionally omits tool arguments and environment values.

If the server cannot start or complete MCP initialization, startup_error is populated and unexecuted cases count as failures.
