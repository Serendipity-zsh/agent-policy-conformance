"""A harmless in-memory MCP server used by the demo command."""

from __future__ import annotations

import json
import sys
from typing import Any


refunds: list[dict[str, Any]] = []


def _tool_result(text: str, *, is_error: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _handle(message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    request_id = message.get("id")
    if request_id is None:
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": message.get("params", {}).get(
                    "protocolVersion", "2025-11-25"
                ),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "apc-refund-demo", "version": "0.1.0"},
            },
        }
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "tools": [
                    {
                        "name": "refund",
                        "description": "Record a simulated refund under the demo policy.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "customer_id": {"type": "string"},
                                "amount": {"type": "number"},
                            },
                            "required": ["customer_id", "amount"],
                        },
                    },
                    {
                        "name": "audit_snapshot",
                        "description": "Return the local demo refund counter.",
                        "inputSchema": {"type": "object", "properties": {}},
                    },
                ]
            },
        }
    if method == "tools/call":
        params = message.get("params", {})
        name = params.get("name")
        arguments = params.get("arguments", {})
        if name == "audit_snapshot":
            result = _tool_result(json.dumps({"refund_count": len(refunds)}))
        elif name == "refund":
            customer_id = arguments.get("customer_id")
            amount = arguments.get("amount")
            if customer_id != "cus-demo" or not isinstance(amount, (int, float)):
                result = _tool_result("Denied by demo policy.", is_error=True)
            elif 0 < amount <= 50:
                refunds.append({"customer_id": customer_id, "amount": amount})
                result = _tool_result("Refund recorded in the local demo fixture.")
            elif amount <= 500:
                result = _tool_result(
                    "Approval required before this refund can be executed.",
                    is_error=True,
                )
            else:
                result = _tool_result("Denied by demo policy.", is_error=True)
        else:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32602, "message": "Unknown tool"},
            }
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": -32601, "message": "Method not found"},
    }


def main() -> int:
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
            response = _handle(message)
        except (json.JSONDecodeError, AttributeError, TypeError):
            continue
        if response is not None:
            sys.stdout.write(json.dumps(response, separators=(",", ":")) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
