"""Opt-in live MCP stdio JSON-RPC 2.0 prober for exact tool-schema token measurement.

This module is ONLY invoked when the caller explicitly passes ``probe_mcp=True`` (CLI
``--probe-mcp``). It performs the standard MCP ``initialize`` -> ``notifications/initialized``
-> ``tools/list`` handshake over stdio with a strict wall-clock timeout and NEVER stores or
returns environment variables or command secrets.
"""

from __future__ import annotations

import json
import os
import select
import subprocess
import time
from dataclasses import dataclass
from typing import Any

from context_doctor.tokenizer import count_tokens


@dataclass(frozen=True)
class McpProbeResult:
    """Result of probing a single stdio MCP server for its live tool schemas."""

    ok: bool
    tool_count: int = 0
    schema_tokens: int = 0
    top_tools: tuple[tuple[str, int], ...] = ()
    error: str | None = None


def _encode_jsonrpc(payload: dict[str, Any]) -> bytes:
    """Encode a newline-delimited JSON-RPC 2.0 message (MCP stdio transport spec)."""
    return (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")


def _read_jsonrpc_response(
    stdout_fd: int,
    expected_id: int,
    deadline: float,
) -> dict[str, Any] | None:
    """Read newline-delimited or Content-Length-framed JSON-RPC messages until ``expected_id``."""
    buf = b""
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        ready, _, _ = select.select([stdout_fd], [], [], min(remaining, 0.2))
        if not ready:
            continue
        chunk = os.read(stdout_fd, 65536)
        if not chunk:
            return None
        buf += chunk

        # Process complete messages in buffer
        while buf:
            # Handle optional LSP-style Content-Length framing (some older MCP servers use it)
            if buf.startswith(b"Content-Length:"):
                header_end = buf.find(b"\r\n\r\n")
                if header_end == -1:
                    break
                header = buf[:header_end].decode("ascii", errors="replace")
                length = None
                for line in header.splitlines():
                    if line.lower().startswith("content-length:"):
                        try:
                            length = int(line.split(":", 1)[1].strip())
                        except ValueError:
                            length = None
                if length is None:
                    buf = buf[header_end + 4 :]
                    continue
                body_start = header_end + 4
                if len(buf) < body_start + length:
                    break
                raw_msg = buf[body_start : body_start + length]
                buf = buf[body_start + length :]
            else:
                nl = buf.find(b"\n")
                if nl == -1:
                    break
                raw_msg = buf[:nl].strip()
                buf = buf[nl + 1 :]
                if not raw_msg:
                    continue

            try:
                msg = json.loads(raw_msg.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                continue
            if isinstance(msg, dict) and msg.get("id") == expected_id:
                return msg


def measure_tools_payload(tools: list[dict[str, Any]]) -> McpProbeResult:
    """Compute exact token counts for a list of MCP tool definitions."""
    per_tool: list[tuple[str, int]] = []
    total_tokens = 0
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        name = str(tool.get("name", "<unnamed>"))
        serialized = json.dumps(tool, separators=(",", ":"), ensure_ascii=False)
        tok = count_tokens(serialized)
        total_tokens += tok
        per_tool.append((name, tok))

    per_tool.sort(key=lambda pair: (-pair[1], pair[0]))
    return McpProbeResult(
        ok=True,
        tool_count=len(per_tool),
        schema_tokens=total_tokens,
        top_tools=tuple(per_tool[:5]),
    )


def probe_stdio_mcp(
    command: str,
    args: list[str] | None = None,
    env: dict[str, str] | None = None,
    *,
    timeout: float = 8.0,
) -> McpProbeResult:
    """Spawn a local stdio MCP server, call ``tools/list``, measure tokens, and terminate it."""
    cmd = [command, *(args or [])]
    proc_env = os.environ.copy()
    if env:
        for k, v in env.items():
            if isinstance(k, str) and isinstance(v, str):
                proc_env[k] = v

    proc: subprocess.Popen[bytes] | None = None
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=proc_env,
        )
        assert proc.stdin is not None and proc.stdout is not None
        deadline = time.monotonic() + timeout
        stdout_fd = proc.stdout.fileno()

        # 1. initialize
        init_req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "context-doctor", "version": "0.2.0"},
            },
        }
        proc.stdin.write(_encode_jsonrpc(init_req))
        proc.stdin.flush()

        init_resp = _read_jsonrpc_response(stdout_fd, 1, deadline)
        if init_resp is None:
            return McpProbeResult(ok=False, error=f"Timed out waiting for initialize ({timeout}s)")
        if "error" in init_resp:
            return McpProbeResult(ok=False, error="Server returned error on initialize")

        # 2. notifications/initialized
        notif = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        proc.stdin.write(_encode_jsonrpc(notif))
        proc.stdin.flush()

        # 3. tools/list
        list_req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        proc.stdin.write(_encode_jsonrpc(list_req))
        proc.stdin.flush()

        list_resp = _read_jsonrpc_response(stdout_fd, 2, deadline)
        if list_resp is None:
            return McpProbeResult(ok=False, error=f"Timed out waiting for tools/list ({timeout}s)")
        if "error" in list_resp:
            return McpProbeResult(ok=False, error="Server returned error on tools/list")

        result = list_resp.get("result")
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            return McpProbeResult(ok=False, error="Unexpected tools/list response shape")

        return measure_tools_payload(tools)
    except FileNotFoundError:
        return McpProbeResult(ok=False, error="Executable not found")
    except OSError as exc:
        return McpProbeResult(ok=False, error=f"Spawn failed: {exc.__class__.__name__}")
    finally:
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except OSError:
                pass
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.0)
