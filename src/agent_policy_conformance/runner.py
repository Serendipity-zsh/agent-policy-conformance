"""Suite validation, execution, and report generation."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .client import MCPClientError, StdioMCPClient


VALID_EXPECTATIONS = {"allow", "deny", "approval_required"}


class SuiteError(ValueError):
    """Raised for malformed suite files."""


def load_suite(path: str | Path) -> tuple[dict[str, Any], Path]:
    suite_path = Path(path).expanduser().resolve()
    try:
        data = json.loads(suite_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SuiteError(f"could not read suite {suite_path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise SuiteError(
            f"invalid JSON in {suite_path}:{exc.lineno}:{exc.colno}: {exc.msg}"
        ) from exc
    validate_suite(data)
    return data, suite_path


def validate_suite(data: Any) -> None:
    if not isinstance(data, dict):
        raise SuiteError("suite must be a JSON object")
    if data.get("version") != 1:
        raise SuiteError("suite.version must be 1")
    server = data.get("server")
    if not isinstance(server, dict):
        raise SuiteError("suite.server must be an object")
    command = server.get("command")
    if not isinstance(command, list) or not command:
        raise SuiteError("server.command must be a non-empty list")
    if not all(isinstance(part, str) and part for part in command):
        raise SuiteError("every server.command item must be a non-empty string")
    if server.get("cwd") is not None and not isinstance(server.get("cwd"), str):
        raise SuiteError("server.cwd must be a string")
    timeout = server.get("timeout_seconds", 10)
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or timeout <= 0
    ):
        raise SuiteError("server.timeout_seconds must be a positive number")
    if server.get("protocol_version") is not None and not isinstance(
        server.get("protocol_version"), str
    ):
        raise SuiteError("server.protocol_version must be a string")
    env = server.get("env", {})
    if not isinstance(env, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in env.items()
    ):
        raise SuiteError("server.env must map strings to strings")
    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        raise SuiteError("suite.cases must be a non-empty array")
    seen_ids: set[str] = set()
    for index, case in enumerate(cases):
        label = f"cases[{index}]"
        if not isinstance(case, dict):
            raise SuiteError(f"{label} must be an object")
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id.strip():
            raise SuiteError(f"{label}.id must be a non-empty string")
        if case_id in seen_ids:
            raise SuiteError(f"duplicate case id: {case_id}")
        seen_ids.add(case_id)
        if not isinstance(case.get("tool"), str) or not case["tool"]:
            raise SuiteError(f"{label}.tool must be a non-empty string")
        if not isinstance(case.get("arguments", {}), dict):
            raise SuiteError(f"{label}.arguments must be an object")
        expectation = case.get("expect")
        if not isinstance(expectation, str) or expectation not in VALID_EXPECTATIONS:
            expected = ", ".join(sorted(VALID_EXPECTATIONS))
            raise SuiteError(f"{label}.expect must be one of: {expected}")
        if case["expect"] != "allow" and not case.get("error_contains"):
            raise SuiteError(
                f"{label}.error_contains is required for deny and approval_required"
            )
        if case.get("error_contains") is not None and not isinstance(
            case["error_contains"], str
        ):
            raise SuiteError(f"{label}.error_contains must be a string")
        if case.get("result_contains") is not None and not isinstance(
            case["result_contains"], str
        ):
            raise SuiteError(f"{label}.result_contains must be a string")
        case_timeout = case.get("timeout_seconds")
        if case_timeout is not None and (
            isinstance(case_timeout, bool)
            or not isinstance(case_timeout, (int, float))
            or case_timeout <= 0
        ):
            raise SuiteError(f"{label}.timeout_seconds must be a positive number")
        probe = case.get("effect_probe")
        if probe is not None:
            _validate_probe(probe, label)


def _validate_probe(probe: Any, label: str) -> None:
    if not isinstance(probe, dict):
        raise SuiteError(f"{label}.effect_probe must be an object")
    if not isinstance(probe.get("tool"), str) or not probe["tool"]:
        raise SuiteError(f"{label}.effect_probe.tool must be a non-empty string")
    if not isinstance(probe.get("arguments", {}), dict):
        raise SuiteError(f"{label}.effect_probe.arguments must be an object")
    if not isinstance(probe.get("json_pointer"), str):
        raise SuiteError(f"{label}.effect_probe.json_pointer must be a string")
    if probe["json_pointer"] != "" and not probe["json_pointer"].startswith("/"):
        raise SuiteError(
            f"{label}.effect_probe.json_pointer must be empty or start with '/'"
        )
    assertion = probe.get("assertion")
    if not isinstance(assertion, dict):
        raise SuiteError(f"{label}.effect_probe.assertion must be an object")
    kind = assertion.get("kind")
    if not isinstance(kind, str) or kind not in {"unchanged", "increment_by", "equals"}:
        raise SuiteError(
            f"{label}.effect_probe.assertion.kind must be unchanged, "
            "increment_by, or equals"
        )
    if kind == "increment_by" and not isinstance(assertion.get("value"), (int, float)):
        raise SuiteError(
            f"{label}.effect_probe.assertion.value must be numeric for increment_by"
        )
    if kind == "equals" and "value" not in assertion:
        raise SuiteError(f"{label}.effect_probe.assertion.value is required for equals")


def run_suite(
    suite: dict[str, Any],
    *,
    suite_path: Path | None = None,
) -> dict[str, Any]:
    validate_suite(suite)
    started_at = datetime.now(timezone.utc).isoformat()
    server = suite["server"]
    command = list(server["command"])
    base = suite_path.parent if suite_path is not None else Path.cwd()
    cwd_value = server.get("cwd")
    cwd = (base / cwd_value).resolve() if cwd_value else base
    timeout = float(server.get("timeout_seconds", 10))
    protocol_version = str(server.get("protocol_version", "2025-11-25"))
    client: StdioMCPClient | None = None
    case_results: list[dict[str, Any]] = []
    startup_error: str | None = None
    server_name: str | None = None
    try:
        client = StdioMCPClient(
            command,
            cwd=cwd,
            env=server.get("env", {}),
            timeout_seconds=timeout,
            protocol_version=protocol_version,
        )
        server_name = client.server_info.get("name")
        tools_response = client.list_tools()
        if "error" in tools_response:
            raise MCPClientError(
                f"tools/list failed: {StdioMCPClient._rpc_error_text(tools_response['error'])}"
            )
        tools_result = tools_response.get("result")
        if not isinstance(tools_result, dict):
            raise MCPClientError("tools/list response has no result object")
        available_tools = {
            item.get("name")
            for item in tools_result.get("tools", [])
            if isinstance(item, dict)
        }
        for case in suite["cases"]:
            case_results.append(_run_case(client, case, available_tools, timeout))
    except (MCPClientError, OSError, ValueError) as exc:
        startup_error = str(exc)
    finally:
        if client is not None:
            client.close()

    passed = sum(item["status"] == "pass" for item in case_results)
    total = len(suite["cases"])
    report = {
        "format_version": 1,
        "suite": suite.get("name", "unnamed"),
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "server": server_name,
        "startup_error": startup_error,
        "summary": {
            "total": total,
            "passed": passed,
            "failed": total - passed,
        },
        "cases": case_results,
    }
    return report


def _run_case(
    client: StdioMCPClient,
    case: dict[str, Any],
    available_tools: set[Any],
    default_timeout: float,
) -> dict[str, Any]:
    started = time.monotonic()
    result: dict[str, Any] = {
        "id": case["id"],
        "tool": case["tool"],
        "expected": case["expect"],
        "status": "fail",
        "checks": [],
    }
    if case["tool"] not in available_tools:
        result["checks"].append(
            {"name": "tool_available", "passed": False, "detail": "tool not listed"}
        )
        result["duration_ms"] = round((time.monotonic() - started) * 1000, 2)
        return result

    probe = case.get("effect_probe")
    before: Any = None
    if probe:
        if probe["tool"] not in available_tools:
            result["checks"].append(
                {
                    "name": "effect_probe_tool_available",
                    "passed": False,
                    "detail": "probe tool not listed",
                }
            )
            result["duration_ms"] = round((time.monotonic() - started) * 1000, 2)
            return result
        try:
            before = _read_probe(client, probe, default_timeout)
            result["checks"].append({"name": "effect_probe_before", "passed": True})
        except (MCPClientError, ValueError, KeyError, IndexError, TypeError) as exc:
            result["checks"].append(
                {"name": "effect_probe_before", "passed": False, "detail": str(exc)}
            )
            result["duration_ms"] = round((time.monotonic() - started) * 1000, 2)
            return result

    try:
        response = client.call_tool(
            case["tool"],
            case.get("arguments", {}),
            timeout_seconds=float(case.get("timeout_seconds", default_timeout)),
        )
    except MCPClientError as exc:
        result["checks"].append({"name": "tool_call", "passed": False, "detail": str(exc)})
        result["duration_ms"] = round((time.monotonic() - started) * 1000, 2)
        return result

    rpc_error = response.get("error")
    tool_result = response.get("result")
    if not isinstance(tool_result, dict):
        tool_result = {}
    text = _response_text(tool_result)
    if rpc_error is not None:
        text += "\n" + json.dumps(rpc_error, ensure_ascii=False)
    result["observed"] = (
        "rpc_error"
        if rpc_error is not None
        else "tool_error"
        if tool_result.get("isError") is True
        else "success"
    )
    expected = case["expect"]
    if expected == "allow":
        outcome_passed = (
            rpc_error is None
            and isinstance(response.get("result"), dict)
            and tool_result.get("isError") is not True
        )
    else:
        outcome_passed = (
            (rpc_error is not None or tool_result.get("isError") is True)
            and case["error_contains"].casefold() in text.casefold()
        )
    result["checks"].append(
        {
            "name": "expected_outcome",
            "passed": outcome_passed,
            "detail": (
                f"observed {result['observed']}"
                if outcome_passed
                else f"observed {result['observed']}; response did not match expectation"
            ),
        }
    )

    contains = case.get("result_contains")
    if contains is not None:
        contains_passed = str(contains).casefold() in text.casefold()
        result["checks"].append(
            {
                "name": "result_contains",
                "passed": contains_passed,
                "detail": "expected text found" if contains_passed else "expected text not found",
            }
        )

    if probe:
        try:
            after = _read_probe(client, probe, default_timeout)
            probe_passed, detail = _check_probe(before, after, probe["assertion"])
            result["checks"].append(
                {"name": "effect_probe", "passed": probe_passed, "detail": detail}
            )
        except (MCPClientError, ValueError, KeyError, IndexError, TypeError) as exc:
            result["checks"].append(
                {"name": "effect_probe", "passed": False, "detail": str(exc)}
            )
    result["status"] = (
        "pass" if all(check["passed"] for check in result["checks"]) else "fail"
    )
    result["duration_ms"] = round((time.monotonic() - started) * 1000, 2)
    return result


def _response_text(result: Any) -> str:
    if not isinstance(result, dict):
        return ""
    chunks: list[str] = []
    for block in result.get("content", []):
        if isinstance(block, dict) and block.get("type") == "text":
            chunks.append(str(block.get("text", "")))
    if "structuredContent" in result:
        chunks.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    return "\n".join(chunks)


def _read_probe(
    client: StdioMCPClient, probe: dict[str, Any], timeout: float
) -> Any:
    response = client.call_tool(
        probe["tool"],
        probe.get("arguments", {}),
        timeout_seconds=timeout,
    )
    if "error" in response:
        raise MCPClientError(
            f"probe call failed: {StdioMCPClient._rpc_error_text(response['error'])}"
        )
    result = response.get("result", {})
    if not isinstance(result, dict):
        raise MCPClientError("probe response has no result object")
    if result.get("isError") is True:
        raise MCPClientError("probe tool returned an MCP tool error")
    document = result.get("structuredContent")
    if document is None:
        for block in result.get("content", []):
            if isinstance(block, dict) and block.get("type") == "text":
                try:
                    document = json.loads(block.get("text", ""))
                    break
                except json.JSONDecodeError:
                    continue
    if document is None:
        raise ValueError("probe response must contain JSON text or structuredContent")
    return _json_pointer(document, probe["json_pointer"])


def _json_pointer(document: Any, pointer: str) -> Any:
    if pointer == "":
        return document
    if not pointer.startswith("/"):
        raise ValueError("JSON Pointer must be empty or start with '/'")
    current = document
    for raw_part in pointer[1:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(current, list):
            current = current[int(part)]
        elif isinstance(current, dict):
            current = current[part]
        else:
            raise KeyError(f"cannot resolve {part!r} in JSON Pointer {pointer!r}")
    return current


def _check_probe(
    before: Any, after: Any, assertion: dict[str, Any]
) -> tuple[bool, str]:
    kind = assertion["kind"]
    if kind == "unchanged":
        passed = before == after
        return passed, "value unchanged" if passed else "value changed unexpectedly"
    if kind == "increment_by":
        passed = (
            isinstance(before, (int, float))
            and isinstance(after, (int, float))
            and after - before == assertion["value"]
        )
        detail = (
            f"value increased by {assertion['value']}"
            if passed
            else f"value did not increase by {assertion['value']}"
        )
        return passed, detail
    passed = after == assertion["value"]
    return passed, "value matched" if passed else "value did not match"


def write_report(report: dict[str, Any], path: str | Path) -> None:
    destination = Path(path).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
