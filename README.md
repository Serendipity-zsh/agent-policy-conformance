# Agent Policy Conformance

**A local conformance runner for authorization behavior at MCP tool boundaries.**

Agent Policy Conformance (APC) runs the same JSON scenarios against an MCP server over stdio. It checks whether a tool call was allowed, denied, or marked as requiring approval. When the server exposes a read-only audit or state tool, APC can also verify whether a call changed state.

APC does not implement an authorization policy or proxy tool traffic. It helps teams compare the behavior of policy engines, gateways, and MCP servers they already operate.

## Quick start

Requires Python 3.10 or newer.

~~~sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
apc demo
~~~

The demo starts a local, in-memory MCP server and runs three harmless scenarios:

- a small refund is allowed and increments a local counter;
- a medium refund requires approval and does not change the counter;
- a large refund is denied and does not change the counter.

The demo never contacts an external service.

## Run a suite

~~~sh
apc run examples/refund-policy.json --report conformance-report.json
~~~

Suites launch a server process directly; APC does not use a shell. A server command and its working directory are configured in the suite file. The runner supports MCP stdio transport in this release.

## Suite format

~~~json
{
  "version": 1,
  "name": "billing-policy",
  "server": {
    "command": ["python3", "-m", "my_mcp_server"],
    "cwd": ".",
    "protocol_version": "2025-11-25",
    "timeout_seconds": 10
  },
  "cases": [
    {
      "id": "refund-needs-approval",
      "tool": "refund",
      "arguments": {"customer_id": "demo", "amount": 120},
      "expect": "approval_required",
      "error_contains": "approval required",
      "effect_probe": {
        "tool": "audit_snapshot",
        "arguments": {},
        "json_pointer": "/refund_count",
        "assertion": {"kind": "unchanged"}
      }
    }
  ]
}
~~~

Each case sends one MCP tools/call request. Expected outcomes are:

- **allow**: the tool call returns without a JSON-RPC error or MCP tool error;
- **deny**: the call returns an error containing the configured error text;
- **approval_required**: the call returns an error containing the configured approval signal.

Approval signals are server-specific, so suites state the text they expect. An optional effect probe reads a JSON value before and after the tool call. It supports unchanged, increment-by, and equals assertions. The probe must be a read-only tool in the target server.

See [the format notes](docs/suite-format.md) for field details and report semantics.

## Security and privacy

- Run scenarios only against a local fixture or a disposable test environment you control. A configured tool call may have real side effects.
- Do not point a suite at production systems or pass production credentials.
- APC launches the configured command as a child process, without shell interpolation. The command still has the operating-system permissions of the user running APC.
- Reports include case IDs, tool names, outcomes, check details, and durations. They omit tool arguments and environment values.
- An effect probe is only as trustworthy as the target server's probe tool. APC does not independently prove that a server performed no external side effect.

## Current scope

- MCP over stdio;
- JSON suites;
- allow, deny, and approval-required outcomes;
- optional read-only effect probes using JSON Pointer;
- console summary and JSON report.

APC does not currently support remote HTTP MCP transports, policy authoring, cryptographic attestation, or a universal approval protocol. It does not certify a system as secure.

## Contributing

Issues and pull requests are welcome. Please include a small, reproducible suite when proposing a new outcome or assertion.

## License

MIT. See [LICENSE](LICENSE).
