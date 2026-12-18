# Contributing

Thanks for helping improve Agent Policy Conformance.

## Before opening a pull request

- Keep new checks deterministic and safe to run against a local fixture.
- Do not include production data, credentials, or unredacted tool arguments in examples.
- Explain which MCP behavior the change covers and how a suite author uses it.
- Keep reports free of tool arguments and environment values.

## Changes to the suite format

The suite format is versioned. Changes that alter existing field meaning require a new format version. Prefer optional fields for additive behavior and update the format notes and examples with the code.

## Security reports

Do not open a public issue with credentials or private production traces. Remove sensitive values before sharing a reproduction. See [SECURITY.md](SECURITY.md).
