"""Small synchronous MCP stdio client used by the conformance runner."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any


class MCPClientError(RuntimeError):
    """Raised when the MCP process or JSON-RPC stream cannot be used."""


_EOF = object()


class StdioMCPClient:
    """Launch and communicate with one MCP server over newline-delimited stdio."""

    def __init__(
        self,
        command: list[str],
        *,
        cwd: str | Path | None = None,
        env: dict[str, str] | None = None,
        timeout_seconds: float = 10.0,
        protocol_version: str = "2025-11-25",
    ) -> None:
        if not command or not all(isinstance(part, str) and part for part in command):
            raise ValueError("server.command must be a non-empty list of strings")
        self.timeout_seconds = timeout_seconds
        self._next_id = 1
        self._messages: queue.Queue[Any] = queue.Queue()
        self._write_lock = threading.Lock()
        self._stderr = deque(maxlen=30)
        process_env = os.environ.copy()
        if env:
            process_env.update(env)
        try:
            self.process = subprocess.Popen(
                command,
                cwd=str(cwd) if cwd is not None else None,
                env=process_env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )
        except OSError as exc:
            raise MCPClientError(f"could not start MCP server: {exc}") from exc

        self._stdout_thread = threading.Thread(
            target=self._read_stdout, name="apc-mcp-stdout", daemon=True
        )
        self._stderr_thread = threading.Thread(
            target=self._read_stderr, name="apc-mcp-stderr", daemon=True
        )
        self._stdout_thread.start()
        self._stderr_thread.start()

        try:
            response = self.request(
                "initialize",
                {
                    "protocolVersion": protocol_version,
                    "capabilities": {},
                    "clientInfo": {
                        "name": "agent-policy-conformance",
                        "version": "0.1.0",
                    },
                },
                timeout_seconds=timeout_seconds,
            )
            if "error" in response:
                raise MCPClientError(self._rpc_error_text(response["error"]))
            result = response.get("result")
            if not isinstance(result, dict):
                raise MCPClientError("MCP initialize response has no result object")
            negotiated_version = result.get("protocolVersion")
            if negotiated_version != protocol_version:
                raise MCPClientError(
                    "MCP server selected protocol version "
                    f"{negotiated_version!r}; suite requested {protocol_version!r}"
                )
            self.server_info = result.get("serverInfo", {})
            self.notify("notifications/initialized")
        except Exception:
            self.close()
            raise

    def _read_stdout(self) -> None:
        assert self.process.stdout is not None
        try:
            for line in self.process.stdout:
                if not line.strip():
                    continue
                try:
                    self._messages.put(json.loads(line))
                except json.JSONDecodeError:
                    self._messages.put(
                        MCPClientError(
                            "MCP server wrote non-JSON data to stdout "
                            "(contents omitted)"
                        )
                    )
        finally:
            self._messages.put(_EOF)

    def _read_stderr(self) -> None:
        assert self.process.stderr is not None
        for line in self.process.stderr:
            self._stderr.append(line.rstrip())

    def _send(self, message: dict[str, Any]) -> None:
        if self.process.poll() is not None:
            raise MCPClientError(self._closed_message())
        assert self.process.stdin is not None
        wire = json.dumps(message, separators=(",", ":"), ensure_ascii=False)
        try:
            with self._write_lock:
                self.process.stdin.write(wire + "\n")
                self.process.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise MCPClientError(self._closed_message()) from exc

    def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        request_id = self._next_id
        self._next_id += 1
        message: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
        }
        if params is not None:
            message["params"] = params
        self._send(message)
        deadline = time.monotonic() + (
            self.timeout_seconds if timeout_seconds is None else timeout_seconds
        )
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise MCPClientError(f"timed out waiting for MCP method {method!r}")
            try:
                incoming = self._messages.get(timeout=remaining)
            except queue.Empty as exc:
                raise MCPClientError(
                    f"timed out waiting for MCP method {method!r}"
                ) from exc
            if incoming is _EOF:
                raise MCPClientError(self._closed_message())
            if isinstance(incoming, MCPClientError):
                raise incoming
            if not isinstance(incoming, dict):
                continue
            # Sampling and other server-initiated requests are outside this
            # read-only client's scope; answer them with JSON-RPC method-not-found.
            if "method" in incoming and "id" in incoming:
                self._send(
                    {
                        "jsonrpc": "2.0",
                        "id": incoming["id"],
                        "error": {"code": -32601, "message": "Method not supported"},
                    }
                )
                continue
            if incoming.get("id") == request_id:
                return incoming

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        self._send(message)

    def list_tools(self) -> dict[str, Any]:
        return self.request("tools/list", {})

    def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        return self.request(
            "tools/call",
            {"name": name, "arguments": arguments},
            timeout_seconds=timeout_seconds,
        )

    @staticmethod
    def _rpc_error_text(error: Any) -> str:
        if isinstance(error, dict):
            return f"JSON-RPC error {error.get('code')}: {error.get('message', '')}"
        return f"JSON-RPC error: {error}"

    def _closed_message(self) -> str:
        code = self.process.poll()
        message = f"MCP server closed its stdio stream (exit code {code})"
        if self._stderr:
            message += " (server stderr omitted from the report)"
        return message

    def close(self) -> None:
        if self.process.poll() is None:
            if self.process.stdin is not None:
                try:
                    self.process.stdin.close()
                except OSError:
                    pass
            try:
                self.process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:
                    self.process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=0.5)

    def __enter__(self) -> "StdioMCPClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
