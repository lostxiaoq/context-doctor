"""Opt-in live MCP JSON-RPC 2.0 probers (stdio & Streamable HTTP/SSE).

This module is ONLY invoked when the caller explicitly passes ``probe_mcp=True`` (CLI
``--probe-mcp``). It performs the standard MCP ``initialize`` -> ``notifications/initialized``
-> ``tools/list`` handshake with a strict wall-clock timeout and NEVER stores or returns
environment variables, auth headers, or URL credentials.
"""

from __future__ import annotations

import json
import os
import re
import select
import subprocess
import time
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse, urlunparse
from urllib.request import Request, urlopen

from context_doctor.tokenizer import count_tokens

_ENV_PLACEHOLDER_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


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
                "clientInfo": {"name": "context-doctor", "version": "0.6.0"},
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


def sanitize_url_for_display(raw_url: str) -> str:
    """Strip credentials, query parameters, and fragments from a URL before display."""
    parsed = urlparse(raw_url)
    if not parsed.scheme or not parsed.netloc:
        return "<invalid-url>"
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"{host}:{parsed.port}" if parsed.port else host
    return urlunparse((parsed.scheme, netloc, parsed.path, "", "", ""))


def _expand_header_env(value: str) -> tuple[str, bool]:
    """Expand ``${ENV_VAR}`` placeholders using ``os.environ``; report if any were missing."""
    missing = False

    def _replace(match: re.Match[str]) -> str:
        nonlocal missing
        env_val = os.environ.get(match.group(1))
        if env_val is None:
            missing = True
            return ""
        return env_val

    expanded = _ENV_PLACEHOLDER_RE.sub(_replace, value)
    return expanded, not missing


def _parse_rpc_http_body(
    content_type: str,
    body_text: str,
    expected_id: int,
) -> dict[str, Any] | None:
    """Parse either ``application/json`` or ``text/event-stream`` (SSE) JSON-RPC payloads."""
    if "text/event-stream" in content_type.lower():
        last_match: dict[str, Any] | None = None
        for raw_line in body_text.splitlines():
            line = raw_line.strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                parsed = json.loads(payload)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                if parsed.get("id") == expected_id:
                    return parsed
                last_match = parsed
        return last_match

    try:
        parsed = json.loads(body_text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def probe_http_mcp(
    url: str,
    headers: dict[str, str] | None = None,
    *,
    timeout: float = 8.0,
) -> McpProbeResult:
    """Probe a Streamable HTTP / SSE MCP server via ``initialize`` + ``tools/list``.

    Supports both ``application/json`` and ``text/event-stream`` responses, propagates
    ``mcp-session-id`` across requests, expands ``${ENV_VAR}`` header placeholders at
    request time only, and never includes secrets or query strings in error messages.
    """
    parsed_url = urlparse(url.strip())
    if parsed_url.scheme.lower() not in ("http", "https") or not parsed_url.netloc:
        return McpProbeResult(ok=False, error="Only http:// and https:// MCP URLs can be probed")

    safe_url = sanitize_url_for_display(url.strip())
    req_headers: dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if headers:
        for k, v in headers.items():
            if not isinstance(k, str) or not isinstance(v, str):
                continue
            expanded, resolved = _expand_header_env(v)
            if not resolved:
                return McpProbeResult(
                    ok=False,
                    error=f"Header {k} references an unset environment variable",
                )
            req_headers[k] = expanded

    def _post(
        payload: dict[str, Any],
        extra_headers: dict[str, str],
    ) -> tuple[int, str, str | None, str]:
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        req = Request(url.strip(), data=data, headers=extra_headers, method="POST")
        with urlopen(req, timeout=timeout) as resp:  # noqa: S310 (scheme validated above)
            status = getattr(resp, "status", 200)
            ctype = resp.headers.get("Content-Type", "")
            session_id = resp.headers.get("mcp-session-id")
            body = resp.read().decode("utf-8", errors="replace")
            return status, ctype, session_id, body

    try:
        init_req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "context-doctor", "version": "0.6.0"},
            },
        }
        _, init_ctype, session_id, init_body = _post(init_req, req_headers)
        if init_body.strip():
            init_resp = _parse_rpc_http_body(init_ctype, init_body, 1)
            if init_resp and "error" in init_resp:
                return McpProbeResult(ok=False, error="Server returned error on initialize")

        session_headers = dict(req_headers)
        if session_id:
            session_headers["mcp-session-id"] = session_id

        # Best-effort initialized notification (servers often reply 202/204)
        try:
            _post({"jsonrpc": "2.0", "method": "notifications/initialized"}, session_headers)
        except (HTTPError, URLError, TimeoutError, OSError):
            pass

        list_req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        _, list_ctype, _, list_body = _post(list_req, session_headers)
        list_resp = _parse_rpc_http_body(list_ctype, list_body, 2)
        if list_resp is None:
            return McpProbeResult(ok=False, error="Unexpected non-JSON tools/list response")
        if "error" in list_resp:
            return McpProbeResult(ok=False, error="Server returned error on tools/list")

        result = list_resp.get("result")
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            return McpProbeResult(ok=False, error="Unexpected tools/list response shape")
        return measure_tools_payload(tools)
    except HTTPError as exc:
        return McpProbeResult(ok=False, error=f"HTTP {exc.code} from {safe_url}")
    except TimeoutError:
        return McpProbeResult(ok=False, error=f"Timed out probing {safe_url} ({timeout}s)")
    except URLError as exc:
        reason = exc.reason.__class__.__name__ if exc.reason else "URLError"
        return McpProbeResult(ok=False, error=f"Connection failed ({reason}) for {safe_url}")
    except OSError as exc:
        return McpProbeResult(ok=False, error=f"HTTP probe failed: {exc.__class__.__name__}")
