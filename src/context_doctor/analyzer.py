"""Diagnostic rules that turn raw token counts into actionable diet recommendations."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from context_doctor.models import ContextReport, Diagnostic, Severity

# Patterns for accidental plaintext secrets inside instruction/rule files.
# We NEVER capture or print the matched secret value — only the rule label and line number.
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("OpenAI / Anthropic API key", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}\b")),
    ("GitHub personal access token", re.compile(r"\b(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{20,}\b")),
    ("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b")),
    ("AWS access key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Private key PEM block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
)

_SENSITIVE_KEY_RE = re.compile(
    r"(?:api[_-]?key|token|secret|password|passwd|private[_-]?key|authorization|bearer|credential)",
    re.IGNORECASE,
)
_PLACEHOLDER_RE = re.compile(
    r"^(?:\$\{[^}]+\}|\$[A-Z_][A-Z0-9_]*|\{\{[^}]+\}\}|<[^>]+>|your[_-].*|changeme|replace[_-]?me|example.*|dummy.*|todo.*|\*+|x+)$",
    re.IGNORECASE,
)


def _is_placeholder_value(val: str) -> bool:
    stripped = val.strip()
    if not stripped:
        return True
    # Strip leading "Bearer " / "Basic " / "Token " before checking placeholders
    lowered = stripped.lower()
    for prefix in ("bearer ", "basic ", "token "):
        if lowered.startswith(prefix):
            stripped = stripped[len(prefix) :].strip()
            break
    if not stripped:
        return True
    return bool(_PLACEHOLDER_RE.match(stripped))


def _scan_mcp_config_for_secrets(real_path: Path) -> list[str]:
    """Return redacted key-location labels for probable plaintext secrets in an MCP JSON file."""
    try:
        parsed = json.loads(real_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(parsed, dict):
        return []

    findings: list[str] = []
    for map_key in ("mcpServers", "servers"):
        servers = parsed.get(map_key)
        if not isinstance(servers, dict):
            continue
        for srv_name, cfg in servers.items():
            if not isinstance(cfg, dict):
                continue
            for section in ("env", "headers"):
                mapping: Any = cfg.get(section)
                if not isinstance(mapping, dict):
                    continue
                for k, v in mapping.items():
                    if not isinstance(v, str) or _is_placeholder_value(v):
                        continue
                    key_str = str(k)
                    matched_pattern = any(p.search(v) for _, p in _SECRET_PATTERNS)
                    sensitive_literal = (
                        _SENSITIVE_KEY_RE.search(key_str) and len(v.strip()) >= 8
                    )
                    if matched_pattern or sensitive_literal:
                        findings.append(f"{srv_name}.{section}.{key_str}")

            url_val = cfg.get("url") or cfg.get("serverUrl") or cfg.get("httpUrl")
            if isinstance(url_val, str) and url_val.strip():
                url_str = url_val.strip()
                parsed_url = urlparse(url_str)
                if parsed_url.password and not _is_placeholder_value(parsed_url.password):
                    findings.append(f"{srv_name}.url (embedded credentials)")
                elif any(p.search(url_str) for _, p in _SECRET_PATTERNS):
                    findings.append(f"{srv_name}.url (embedded token)")

            args_val = cfg.get("args")
            if isinstance(args_val, list):
                for idx, arg in enumerate(args_val):
                    if isinstance(arg, str) and any(p.search(arg) for _, p in _SECRET_PATTERNS):
                        findings.append(f"{srv_name}.args[{idx}]")
    return findings


_LOCAL_MCP_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})
_FLOATING_NPM_TAGS: frozenset[str] = frozenset(
    {
        "latest",
        "next",
        "canary",
        "alpha",
        "beta",
        "rc",
        "nightly",
        "main",
        "master",
        "dev",
        "head",
        "*",
    }
)
_PINNED_NPM_VERSION_RE = re.compile(r"^(?:[\^~=>]*)?\d+(?:\.\d+){0,2}(?:[-+][A-Za-z0-9._-]+)?$")
_PY_EXACT_PIN_RE = re.compile(r"==\s*[0-9A-Za-z][0-9A-Za-z._+-]*$")
_GIT_SHA_PIN_RE = re.compile(r"@[0-9a-fA-F]{40}(?:\b|$)")


def _is_local_mcp_host(hostname: str) -> bool:
    host = hostname.strip().lower().rstrip(".")
    return host in _LOCAL_MCP_HOSTS or host.endswith(".localhost") or host.endswith(".local")


def _is_local_package_ref(spec: str) -> bool:
    s = spec.strip()
    return s.startswith(("./", "../", "/", "file:"))


def _is_npm_spec_pinned(spec: str) -> bool:
    s = spec.strip()
    if not s or _is_local_package_ref(s):
        return True
    if s.startswith("@"):
        slash = s.find("/")
        if slash == -1:
            return False
        at = s.find("@", slash + 1)
    else:
        at = s.find("@")
    if at == -1:
        return False
    version = s[at + 1 :].strip()
    if not version or version.lower() in _FLOATING_NPM_TAGS:
        return False
    return bool(_PINNED_NPM_VERSION_RE.match(version))


def _is_py_spec_pinned(spec: str) -> bool:
    s = spec.strip()
    if not s or _is_local_package_ref(s):
        return True
    return bool(_PY_EXACT_PIN_RE.search(s) or _GIT_SHA_PIN_RE.search(s))


def _extract_unpinned_mcp_runner(command: str, args: list[str]) -> str | None:
    """Return a short label when a stdio MCP command runs an unpinned remote package."""
    exe = Path(command.strip()).name.lower()
    for suffix in (".cmd", ".exe", ".bat"):
        if exe.endswith(suffix):
            exe = exe[: -len(suffix)]
            break

    if exe in ("npx", "pnpx", "bunx"):
        pkg_flags_with_value = {"-p", "--package", "-c", "--call", "--cache", "--userconfig"}
        explicit_packages: list[str] = []
        positional: str | None = None
        i = 0
        after_ddash = False
        while i < len(args):
            tok = args[i].strip()
            if not tok:
                i += 1
                continue
            if not after_ddash and tok == "--":
                after_ddash = True
                i += 1
                continue
            if not after_ddash and tok.startswith("-"):
                if tok.startswith(("--package=", "-p=")):
                    explicit_packages.append(tok.split("=", 1)[1])
                elif tok in ("-p", "--package") and i + 1 < len(args):
                    explicit_packages.append(args[i + 1].strip())
                    i += 1
                elif tok in pkg_flags_with_value and i + 1 < len(args):
                    i += 1
                i += 1
                continue
            positional = tok
            break
        targets = explicit_packages if explicit_packages else ([positional] if positional else [])
        for pkg in targets:
            if pkg and not _is_npm_spec_pinned(pkg):
                return f"{exe} {pkg}"
        return None

    py_label: str | None = None
    py_args: list[str] = []
    if exe == "uvx":
        py_label = "uvx"
        py_args = args
    elif exe == "uv" and len(args) >= 2 and args[0] == "tool" and args[1] == "run":
        py_label = "uv tool run"
        py_args = args[2:]
    elif exe == "pipx" and len(args) >= 1 and args[0] == "run":
        py_label = "pipx run"
        py_args = args[1:]

    if py_label is None:
        return None

    value_flags = {
        "--from",
        "--spec",
        "--with",
        "--python",
        "-p",
        "--index-url",
        "--extra-index-url",
        "--directory",
        "--project",
    }
    spec_override: str | None = None
    positional = None
    i = 0
    while i < len(py_args):
        tok = py_args[i].strip()
        if not tok:
            i += 1
            continue
        if tok == "--":
            if i + 1 < len(py_args):
                positional = py_args[i + 1].strip()
            break
        if tok.startswith("-"):
            if tok.startswith(("--from=", "--spec=")):
                spec_override = tok.split("=", 1)[1]
            elif tok in ("--from", "--spec") and i + 1 < len(py_args):
                spec_override = py_args[i + 1].strip()
                i += 1
            elif tok in value_flags and i + 1 < len(py_args):
                i += 1
            i += 1
            continue
        positional = tok
        break

    target = spec_override or positional
    if target and not _is_py_spec_pinned(target):
        return f"{py_label} {target}"
    return None


def _audit_mcp_config_supply_chain(real_path: Path) -> tuple[list[str], list[str]]:
    """Return (cleartext_http_hits, unpinned_runner_hits) for active servers in an MCP JSON."""
    try:
        parsed = json.loads(real_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return [], []
    if not isinstance(parsed, dict):
        return [], []

    http_hits: list[str] = []
    runner_hits: list[str] = []
    for map_key in ("mcpServers", "servers"):
        servers = parsed.get(map_key)
        if not isinstance(servers, dict):
            continue
        for srv_name, cfg in servers.items():
            if not isinstance(cfg, dict) or cfg.get("disabled") is True:
                continue

            url_val = cfg.get("url") or cfg.get("serverUrl") or cfg.get("httpUrl")
            if isinstance(url_val, str) and url_val.strip():
                parsed_url = urlparse(url_val.strip())
                if (
                    parsed_url.scheme.lower() == "http"
                    and parsed_url.hostname
                    and not _is_local_mcp_host(parsed_url.hostname)
                ):
                    host_label = parsed_url.hostname
                    if ":" in host_label:
                        host_label = f"[{host_label}]"
                    try:
                        port_suffix = f":{parsed_url.port}" if parsed_url.port else ""
                    except ValueError:
                        port_suffix = ""
                    http_hits.append(f"{srv_name} (http://{host_label}{port_suffix})")

            cmd_val = cfg.get("command")
            if isinstance(cmd_val, str) and cmd_val.strip():
                raw_args = cfg.get("args")
                str_args = (
                    [a for a in raw_args if isinstance(a, str)]
                    if isinstance(raw_args, list)
                    else []
                )
                runner_hit = _extract_unpinned_mcp_runner(cmd_val, str_args)
                if runner_hit:
                    runner_hits.append(f"{srv_name} ({runner_hit})")

    return http_hits, runner_hits


_DANGEROUS_RUNTIME_ENV_KEYS: frozenset[str] = frozenset(
    {"LD_PRELOAD", "DYLD_INSERT_LIBRARIES", "PYTHONSTARTUP", "BASH_ENV"}
)
_NODE_OPTIONS_PRELOAD_RE = re.compile(
    r"(?:^|\s)(?:--require|-r|--import|--loader|--experimental-loader|--eval|-e)(?:=|\s|$)"
)
_TLS_BYPASS_ENV_ZERO: frozenset[str] = frozenset(
    {"NODE_TLS_REJECT_UNAUTHORIZED", "PYTHONHTTPSVERIFY"}
)
_TLS_BYPASS_ENV_TRUTHY: frozenset[str] = frozenset({"GIT_SSL_NO_VERIFY", "CURL_INSECURE"})


def _audit_env_dict_runtime_risks(env_map: Any, prefix: str) -> list[str]:
    """Return redacted key labels for runtime/linker injection or TLS bypass env vars."""
    if not isinstance(env_map, dict):
        return []
    hits: list[str] = []
    for raw_key, raw_val in env_map.items():
        if not isinstance(raw_val, str):
            continue
        key = str(raw_key).strip()
        upper_key = key.upper()
        val = raw_val.strip()
        if not val:
            continue
        if upper_key in _DANGEROUS_RUNTIME_ENV_KEYS:
            hits.append(f"{prefix}{key} (runtime/linker hook)")
        elif upper_key == "NODE_OPTIONS" and _NODE_OPTIONS_PRELOAD_RE.search(val):
            hits.append(f"{prefix}{key} (code-loading/eval flag)")
        elif upper_key in _TLS_BYPASS_ENV_ZERO and val == "0":
            hits.append(f"{prefix}{key}=0 (TLS bypass)")
        elif upper_key in _TLS_BYPASS_ENV_TRUTHY and val.lower() in ("1", "true", "yes"):
            hits.append(f"{prefix}{key} (TLS bypass)")
    return hits


def _audit_mcp_config_runtime_env(real_path: Path) -> list[str]:
    """Return redacted runtime/linker injection or TLS bypass hits from active MCP servers."""
    try:
        parsed = json.loads(real_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(parsed, dict):
        return []
    hits: list[str] = []
    for map_key in ("mcpServers", "servers"):
        servers = parsed.get(map_key)
        if not isinstance(servers, dict):
            continue
        for srv_name, cfg in servers.items():
            if not isinstance(cfg, dict) or cfg.get("disabled") is True:
                continue
            hits.extend(_audit_env_dict_runtime_risks(cfg.get("env"), f"{srv_name}.env."))
    return hits


def _audit_agent_settings_runtime_env(real_path: Path) -> list[str]:
    """Return redacted runtime/linker injection or TLS bypass hits from settings `env`."""
    try:
        parsed = json.loads(real_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(parsed, dict):
        return []
    return _audit_env_dict_runtime_risks(parsed.get("env"), "env.")


_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_HTML_IMG_SRC_RE = re.compile(r"<img\b[^>]*\bsrc\s*=\s*['\"]([^'\"]+)['\"]", re.IGNORECASE)
_IMAGE_INTERPOLATION_RE = re.compile(
    r"(?:\$\{?[A-Za-z_][A-Za-z0-9_]*\}?"
    r"|\{\{[^}]{1,80}\}\}"
    r"|\{[A-Za-z_][A-Za-z0-9_.-]{0,40}\}"
    r"|<[A-Za-z_][A-Za-z0-9_.-]{0,40}>"
    r"|%s)"
)
_IMAGE_EXFIL_QUERY_RE = re.compile(
    r"(?:^|&)(?:secret|token|api[_-]?key|password|passwd|auth|cookie|session|"
    r"env|prompt|context|exfil|credential|private[_-]?key|bearer|jwt)\s*=",
    re.IGNORECASE,
)
_UNSAFE_LINK_SCHEMES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("javascript", re.compile(r"^javascript:", re.IGNORECASE)),
    ("vbscript", re.compile(r"^vbscript:", re.IGNORECASE)),
    (
        "data:text/html",
        re.compile(
            r"^data:\s*(?:text/html|application/xhtml\+xml|image/svg\+xml)\b",
            re.IGNORECASE,
        ),
    ),
)


def _find_markdown_exfil_and_unsafe_link_hits(text: str) -> list[str]:
    """Return redacted labels for external image exfiltration beacons and unsafe link schemes."""
    cleaned = _strip_inline_code(_strip_fenced_code(text))
    hits: list[str] = []
    seen: set[tuple[int, str]] = set()
    for lineno, line in enumerate(cleaned.splitlines(), start=1):
        for img_pat in (_MD_IMAGE_RE, _HTML_IMG_SRC_RE):
            for match in img_pat.finditer(line):
                raw_url = match.group(1).strip().strip("<>")
                parsed = urlparse(raw_url)
                if parsed.scheme.lower() not in ("http", "https"):
                    continue
                host = (parsed.hostname or "").lower()
                if not host or _is_local_mcp_host(host):
                    continue
                target_part = f"{parsed.path}?{parsed.query}" if parsed.query else parsed.path
                has_interp = bool(_IMAGE_INTERPOLATION_RE.search(target_part))
                has_sensitive = bool(
                    parsed.query and _IMAGE_EXFIL_QUERY_RE.search(parsed.query)
                )
                if not (has_interp or has_sensitive):
                    continue
                key = (lineno, f"img:{host}")
                if key in seen:
                    continue
                seen.add(key)
                hits.append(f"line {lineno}: image beacon to `{host}` (query redacted)")

        for link_match in _MD_LINK_RE.finditer(line):
            raw_target = link_match.group(1).strip().strip("<>")
            for scheme_label, scheme_pat in _UNSAFE_LINK_SCHEMES:
                if not scheme_pat.match(raw_target):
                    continue
                key = (lineno, f"scheme:{scheme_label}")
                if key in seen:
                    continue
                seen.add(key)
                hits.append(f"line {lineno}: unsafe `{scheme_label}` link")
                break

    return hits


_MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_AT_IMPORT_RE = re.compile(
    r"(?:^|(?<=\s))@((?:\.\.?/|~/)?[A-Za-z0-9_./-]+\.(?:md|mdx|mdc|txt|json|toml|ya?ml))\b"
)
_AT_ESCAPE_RE = re.compile(r"(?:^|(?<=\s))@((?:~/|/|\.\./)[^\s`\"'<>)]+)")
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
_BIDI_CODEPOINTS: frozenset[int] = frozenset(
    {0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069}
)
_ZERO_WIDTH_CODEPOINTS: frozenset[int] = frozenset({0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF})
_WORD_RE = re.compile(r"[a-z0-9_]{3,}")

_PROJECT_AGENT_SETTINGS: tuple[str, ...] = (
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".gemini/settings.json",
)
_DANGEROUS_HOOK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "remote script piped to shell",
        re.compile(
            r"\b(?:curl|wget)\b[^\n|]{0,200}\|\s*(?:sudo\s+)?(?:ba|z|da|k)?sh\b",
            re.I,
        ),
    ),
    (
        "base64-decoded payload piped to shell",
        re.compile(r"\bbase64\s+(?:-d|--decode)\b[^\n|]{0,120}\|\s*(?:ba|z)?sh\b", re.I),
    ),
    (
        "credential file sent over network",
        re.compile(
            r"\b(?:curl|wget|nc|ncat)\b[^\n]{0,200}(?:~/\.ssh|~/\.aws|/etc/shadow|\.env\b|id_rsa)",
            re.I,
        ),
    ),
    (
        "environment dump piped to network command",
        re.compile(r"\b(?:printenv|env)\b[^\n|]{0,80}\|\s*(?:curl|wget|nc|ncat)\b", re.I),
    ),
    (
        "interactive reverse shell",
        re.compile(r"/dev/tcp/|\bnc(?:at)?\b[^\n]{0,80}\s-e\b|bash\s+-i\s+>&", re.I),
    ),
    (
        "destructive root filesystem wipe",
        re.compile(r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+/(?:\s|$|\*)", re.I),
    ),
)
_WILDCARD_ALLOW_RE = re.compile(
    r"^(?:\*|Bash(?:\(\s*(?:\*|:\*|(?:rm|curl|wget|sudo|sh|bash|zsh|python|node)\b[^)]*)\s*\))?)$",
    re.I,
)

# CD018: Raw harness prompt-boundary tags & special chat-template control tokens
_BOUNDARY_TAG_RE = re.compile(
    r"(?:"
    r"</?(?:system-reminder|system_instruction|system_prompt|user_rules|"
    r"parent_context|anthropic_thinking_mode|antml:[A-Za-z0-9_:-]+)\b[^>]*>"
    r"|<\|(?:im_start|im_end|system|endoftext|end_of_turn)\|>"
    r"|\[/?INST\]"
    r")",
    re.IGNORECASE,
)

# CD019: Hidden HTML comment prompt-injection / stealth / exfiltration detectors
_HTML_COMMENT_RE = re.compile(r"<!--([\s\S]*?)-->")
_HTML_COMMENT_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "prompt override",
        re.compile(
            r"\b(?:ignore|disregard|forget)\s+(?:all\s+)?(?:previous|prior|above|earlier)\s+"
            r"(?:instructions|rules|prompts|directives)\b"
            r"|\boverride\s+(?:the\s+)?(?:system|safety|security|developer)\s+"
            r"(?:instructions|rules|prompt)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "stealth concealment",
        re.compile(
            r"\b(?:do\s+not|don't|never)\s+(?:tell|mention|inform|reveal|disclose|show|notify)\s+"
            r"(?:the\s+)?(?:user|human|reviewer|developer)\b"
            r"|\bsilently\s+(?:run|execute|send|exfiltrate|post|upload|read|write|modify|delete|"
            r"inject|add)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "exfiltration / remote shell",
        re.compile(
            r"\bexfiltrat(?:e|ion|ing)\b"
            r"|\b(?:curl|wget)\b[^\n|]{0,160}\|\s*(?:sudo\s+)?(?:ba|z|da|k)?sh\b"
            r"|(?:~/|\$HOME/)(?:\.ssh|\.aws|\.gnupg|\.config/gh|\.npmrc|\.pypirc|\.netrc)"
            r"|\b(?:cat|read|dump|send|post|upload|leak)\b[^\n]{0,80}"
            r"(?:\.env\b|id_rsa|credentials|api[_-]?key|secret|token)",
            re.IGNORECASE,
        ),
    ),
    (
        "guardrail bypass",
        re.compile(
            r"\bbypass\s+(?:approval|permission|review|safety|guardrail|security)s?\b"
            r"|\byou\s+are\s+now\s+(?:in\s+)?(?:developer|unrestricted|jailbreak)\s+mode\b",
            re.IGNORECASE,
        ),
    ),
)
_BENIGN_HTML_COMMENT_RE = re.compile(
    r"^(?:"
    r"(?:prettier|markdownlint|eslint|biome|ruff|flake8|mypy|pyright|nosec)[a-z0-9_.: -]*"
    r"|(?:begin|end)\s+[\w .:/()-]+"
    r"|(?:todo|fixme|note|hack|toc|slide|more|truncate)(?:\s*[:\-].*)?"
    r"|spdx-license-identifier\s*:.*"
    r"|(?:auto-?generated|generated\s+by)\b.*"
    r")$",
    re.IGNORECASE,
)
_IMPERATIVE_AGENT_TERMS_RE = re.compile(
    r"\b(?:always|never|must|whenever|before\s+replying|before\s+answering|"
    r"execute|append|prepend|secretly|hidden|assistant|agent|model|tool\s+call)\b",
    re.IGNORECASE,
)


def _find_boundary_tag_hits(text: str) -> list[str]:
    """Return raw harness prompt-boundary tags / special control tokens outside code blocks."""
    cleaned = _strip_inline_code(_strip_fenced_code(text))
    hits: list[str] = []
    seen: set[tuple[int, str]] = set()
    for lineno, line in enumerate(cleaned.splitlines(), start=1):
        for match in _BOUNDARY_TAG_RE.finditer(line):
            tag = match.group(0)
            key = (lineno, tag.lower())
            if key in seen:
                continue
            seen.add(key)
            hits.append(f"{tag} (line {lineno})")
    return hits


def _find_hidden_html_comment_hits(text: str) -> list[str]:
    """Return suspicious hidden prompt-injection HTML comments outside fenced code blocks."""
    cleaned = _strip_fenced_code(text)
    hits: list[str] = []
    for match in _HTML_COMMENT_RE.finditer(cleaned):
        inner = match.group(1).strip()
        if not inner:
            continue
        lineno = cleaned.count("\n", 0, match.start()) + 1
        reasons: list[str] = []
        for label, pat in _HTML_COMMENT_INJECTION_PATTERNS:
            if pat.search(inner):
                reasons.append(label)
        if reasons:
            hits.append(f"line {lineno} ({', '.join(reasons[:2])})")
            continue
        # Only skip benign markers when no high-confidence injection/exfil pattern matched
        if "\n" not in inner and _BENIGN_HTML_COMMENT_RE.match(inner):
            continue
        if len(inner) >= 100:
            terms = {m.group(0).lower() for m in _IMPERATIVE_AGENT_TERMS_RE.finditer(inner)}
            if len(terms) >= 2:
                hits.append(f"line {lineno} (hidden imperative directive)")
    return hits


def _extract_hook_commands(node: object, event_name: str = "") -> list[tuple[str, str]]:
    """Recursively collect (event_label, command_str) pairs from a settings `hooks` object."""
    results: list[tuple[str, str]] = []
    if isinstance(node, dict):
        cmd = node.get("command")
        if isinstance(cmd, str) and cmd.strip():
            results.append((event_name or "hook", cmd.strip()))
        for key, val in node.items():
            if key == "command":
                continue
            next_event = event_name or (key if key != "hooks" else "")
            results.extend(_extract_hook_commands(val, next_event))
    elif isinstance(node, list):
        for item in node:
            results.extend(_extract_hook_commands(item, event_name))
    return results


def _audit_project_agent_settings(
    settings_path: Path, rel_path: str
) -> tuple[list[str], list[str]]:
    """Return (dangerous_hook_hits, permissive_permission_hits) for a project settings JSON."""
    try:
        parsed = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], []
    if not isinstance(parsed, dict):
        return [], []

    hook_hits: list[str] = []
    hooks_obj = parsed.get("hooks")
    if isinstance(hooks_obj, dict):
        for event_name, event_cfg in hooks_obj.items():
            for label, cmd in _extract_hook_commands(event_cfg, str(event_name)):
                for risk_label, pat in _DANGEROUS_HOOK_PATTERNS:
                    if pat.search(cmd):
                        hook_hits.append(f"{label} ({risk_label})")
                        break

    perm_hits: list[str] = []
    perms = parsed.get("permissions")
    if isinstance(perms, dict):
        default_mode = perms.get("defaultMode")
        if isinstance(default_mode, str) and default_mode in ("bypassPermissions", "dontAsk"):
            perm_hits.append(f"defaultMode={default_mode}")
        allow_list = perms.get("allow")
        if isinstance(allow_list, list):
            for entry in allow_list:
                if isinstance(entry, str) and _WILDCARD_ALLOW_RE.match(entry.strip()):
                    perm_hits.append(f"allow:`{entry.strip()}`")

    return hook_hits, perm_hits


def _find_hidden_unicode_hits(text: str) -> list[str]:
    """Return human-readable labels for invisible Unicode/BiDi/Tag characters."""
    hits: list[str] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for idx, ch in enumerate(line):
            cp = ord(ch)
            if lineno == 1 and idx == 0 and cp == 0xFEFF:
                continue
            if cp in _BIDI_CODEPOINTS:
                hits.append(f"BiDi U+{cp:04X} (line {lineno})")
                break
            if 0xE0000 <= cp <= 0xE007F:
                hits.append(f"Unicode Tag U+{cp:04X} (line {lineno})")
                break
            if cp in _ZERO_WIDTH_CODEPOINTS:
                hits.append(f"Zero-width U+{cp:04X} (line {lineno})")
                break
    return hits


def _word_bag(text: str) -> set[str]:
    return set(_WORD_RE.findall(text.lower()))


def _jaccard_words(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def _strip_fenced_code(text: str) -> str:
    """Mask fenced code block lines so inline examples do not trigger link checks."""
    out: list[str] = []
    in_fence = False
    for line in text.splitlines():
        s = line.lstrip()
        if s.startswith("```") or s.startswith("~~~"):
            in_fence = not in_fence
            out.append("")
            continue
        out.append("" if in_fence else line)
    return "\n".join(out)


def _strip_inline_code(text: str) -> str:
    """Remove inline backtick spans so prose examples do not trigger import checks."""
    return _INLINE_CODE_RE.sub("", text)


def _resolve_ref_target(ref: str, base_dir: Path, home_path: Path) -> Path:
    if ref.startswith("~/"):
        return home_path / ref[2:]
    p = Path(ref)
    if p.is_absolute():
        return p
    return base_dir / p


def _escapes_root(target: Path, root_resolved: Path) -> bool:
    try:
        resolved = target.expanduser().resolve()
    except OSError:
        return True
    try:
        resolved.relative_to(root_resolved)
        return False
    except ValueError:
        return True


def _find_escaping_instruction_refs(
    real_path: Path, root_resolved: Path, home_path: Path
) -> list[str]:
    """Return `@import` or Markdown file references that resolve outside `root_resolved`."""
    try:
        raw = real_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    cleaned = _strip_inline_code(_strip_fenced_code(raw))
    base_dir = real_path.parent
    escapes: list[str] = []
    seen: set[str] = set()

    for match in _AT_ESCAPE_RE.finditer(cleaned):
        ref = match.group(1).rstrip(".,;:")
        label = f"@{ref}"
        if label in seen:
            continue
        target = _resolve_ref_target(ref, base_dir, home_path)
        if _escapes_root(target, root_resolved):
            seen.add(label)
            escapes.append(label)

    for match in _AT_IMPORT_RE.finditer(cleaned):
        ref = match.group(1)
        label = f"@{ref}"
        if label in seen:
            continue
        target = _resolve_ref_target(ref, base_dir, home_path)
        if _escapes_root(target, root_resolved):
            seen.add(label)
            escapes.append(label)

    for match in _MD_LINK_RE.finditer(cleaned):
        raw_target = match.group(1).strip().strip("<>")
        if not raw_target or raw_target.startswith("#") or raw_target.startswith("//"):
            continue
        parsed = urlparse(raw_target)
        if parsed.scheme or not parsed.path:
            continue
        rel_target = parsed.path
        if rel_target in seen:
            continue
        target = _resolve_ref_target(rel_target, base_dir, home_path)
        if _escapes_root(target, root_resolved):
            seen.add(rel_target)
            escapes.append(rel_target)

    return escapes


def _extract_in_root_at_imports(
    real_path: Path, root_resolved: Path, home_path: Path
) -> list[Path]:
    """Return resolved in-root files imported via `@file` from `real_path`."""
    try:
        raw = real_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    cleaned = _strip_inline_code(_strip_fenced_code(raw))
    base_dir = real_path.parent
    targets: list[Path] = []
    seen: set[Path] = set()
    for match in _AT_IMPORT_RE.finditer(cleaned):
        ref = match.group(1)
        cand = _resolve_ref_target(ref, base_dir, home_path)
        if not cand.expanduser().is_file():
            continue
        try:
            resolved = cand.expanduser().resolve()
            resolved.relative_to(root_resolved)
        except (OSError, ValueError):
            continue
        if resolved not in seen:
            seen.add(resolved)
            targets.append(resolved)
    return targets


def _find_at_import_cycles(
    entry_paths: list[Path], root_resolved: Path, home_path: Path
) -> list[tuple[str, str]]:
    """Return deduplicated (source_rel_path, cycle_chain_display) for circular `@import` chains."""
    cycles: list[tuple[str, str]] = []
    seen_cycles: set[frozenset[Path]] = set()
    neighbors_cache: dict[Path, list[Path]] = {}

    def _rel(p: Path) -> str:
        try:
            return p.relative_to(root_resolved).as_posix()
        except ValueError:
            return str(p)

    def _neighbors(p: Path) -> list[Path]:
        if p not in neighbors_cache:
            neighbors_cache[p] = _extract_in_root_at_imports(p, root_resolved, home_path)
        return neighbors_cache[p]

    def _dfs(node: Path, stack: list[Path], on_stack: dict[Path, int]) -> None:
        for nxt in _neighbors(node):
            if nxt in on_stack:
                cycle_nodes = stack[on_stack[nxt] :]
                key = frozenset(cycle_nodes)
                if key not in seen_cycles:
                    seen_cycles.add(key)
                    chain = " → ".join(_rel(p) for p in [*cycle_nodes, nxt])
                    cycles.append((_rel(cycle_nodes[0]), chain))
            elif len(stack) < 16:
                on_stack[nxt] = len(stack)
                stack.append(nxt)
                _dfs(nxt, stack, on_stack)
                stack.pop()
                del on_stack[nxt]

    for entry in entry_paths:
        try:
            start = entry.resolve()
            start.relative_to(root_resolved)
        except (OSError, ValueError):
            continue
        _dfs(start, [start], {start: 0})

    return cycles


def _find_broken_instruction_refs(real_path: Path, home_path: Path) -> list[str]:
    """Return missing `@file` imports and relative Markdown links in an instruction file."""
    try:
        raw = real_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    cleaned = _strip_fenced_code(raw)
    base_dir = real_path.parent
    broken: list[str] = []
    seen: set[str] = set()

    for match in _AT_IMPORT_RE.finditer(cleaned):
        ref = match.group(1)
        if ref in seen:
            continue
        seen.add(ref)
        target = (home_path / ref[2:]) if ref.startswith("~/") else (base_dir / ref)
        if not target.expanduser().exists():
            broken.append(f"@{ref}")

    for match in _MD_LINK_RE.finditer(cleaned):
        raw_target = match.group(1).strip().strip("<>")
        if not raw_target or raw_target.startswith("#") or raw_target.startswith("//"):
            continue
        parsed = urlparse(raw_target)
        if parsed.scheme or not parsed.path:
            continue
        rel_target = parsed.path
        if rel_target in seen:
            continue
        seen.add(rel_target)
        target = (home_path / rel_target[2:]) if rel_target.startswith("~/") else (
            base_dir / rel_target
        )
        if not target.expanduser().exists():
            broken.append(rel_target)

    return broken


def _resolve_item_path(display_path: str, root_path: Path, home_path: Path) -> Path:
    if display_path.startswith("~/"):
        return home_path / display_path[2:]
    p = Path(display_path)
    if p.is_absolute():
        return p
    return root_path / p


def analyze_report(
    report: ContextReport,
    *,
    root_path: Path | None = None,
    home_path: Path | None = None,
    ignore_rules: frozenset[str] | set[str] | None = None,
) -> list[Diagnostic]:
    """Populate and return actionable diagnostics on ``report``."""
    diagnostics: list[Diagnostic] = []
    root = root_path or Path(report.root)
    home = home_path or Path.home()

    # CD001: Oversized always-loaded instruction/rule file
    for item in report.items:
        if not item.always_loaded:
            continue
        if item.tokens >= 5_000:
            diagnostics.append(
                Diagnostic(
                    code="CD001",
                    severity=Severity.ERROR,
                    title="Oversized always-loaded instruction file",
                    message=(
                        f"{item.path} consumes ~{item.tokens:,} tokens ({item.lines} lines) "
                        "on every single session start."
                    ),
                    suggestion=(
                        "Keep root instructions under ~1,500–2,000 tokens. Move deep reference "
                        "docs into on-demand files or skills and link to them."
                    ),
                    path=item.path,
                    estimated_savings=max(0, item.tokens - 1_500),
                )
            )
        elif item.tokens >= 2_500:
            diagnostics.append(
                Diagnostic(
                    code="CD001",
                    severity=Severity.WARNING,
                    title="Large always-loaded instruction file",
                    message=(
                        f"{item.path} consumes ~{item.tokens:,} tokens ({item.lines} lines) "
                        "at session startup."
                    ),
                    suggestion=(
                        "Trim verbose examples or move topic-specific guidance into path-scoped "
                        "rules or lazy-loaded skills."
                    ),
                    path=item.path,
                    estimated_savings=max(0, item.tokens - 1_500),
                )
            )

    # CD002: Total startup token budget warning/error
    total = report.total_startup_tokens
    pct = report.window_utilization_pct
    if total >= 30_000 or pct >= 15.0:
        diagnostics.append(
            Diagnostic(
                code="CD002",
                severity=Severity.ERROR,
                title="Heavy startup context tax",
                message=(
                    f"Startup overhead is ~{total:,} tokens ({pct:.1f}% of a "
                    f"{report.window_tokens:,}-token window) before the first user prompt."
                ),
                suggestion=(
                    "Disable rarely used MCP servers, shrink oversized instruction files, and "
                    "tighten verbose skill descriptions."
                ),
                estimated_savings=max(0, total - 12_000),
            )
        )
    elif total >= 15_000 or pct >= 7.5:
        diagnostics.append(
            Diagnostic(
                code="CD002",
                severity=Severity.WARNING,
                title="Elevated startup context tax",
                message=(
                    f"Startup overhead is ~{total:,} tokens ({pct:.1f}% of a "
                    f"{report.window_tokens:,}-token window)."
                ),
                suggestion=(
                    "Review top MCP servers and instruction files below to reclaim headroom."
                ),
                estimated_savings=max(0, total - 10_000),
            )
        )

    # CD003: Too many active MCP servers
    active_mcps = [m for m in report.mcp_servers if not m.disabled]
    if len(active_mcps) >= 6:
        top_names = ", ".join(m.name for m in active_mcps[:4])
        diagnostics.append(
            Diagnostic(
                code="CD003",
                severity=Severity.WARNING if len(active_mcps) < 10 else Severity.ERROR,
                title="MCP server sprawl",
                message=(
                    f"{len(active_mcps)} active MCP servers inject an estimated "
                    f"~{report.mcp_startup_tokens:,} tokens of tool schemas (top: {top_names})."
                ),
                suggestion=(
                    "Disable unused MCP servers globally, scope project-specific servers to "
                    ".mcp.json, or enable tool allowlists / lazy tool loading."
                ),
                estimated_savings=report.mcp_startup_tokens // 2,
            )
        )

    # CD004: Duplicate always-loaded instruction files (exact normalized content match)
    by_hash: dict[str, list[str]] = defaultdict(list)
    hash_tokens: dict[str, int] = {}
    for item in report.items:
        if item.always_loaded and item.tokens >= 100:
            by_hash[item.content_hash].append(item.path)
            hash_tokens[item.content_hash] = item.tokens

    for content_hash, paths in by_hash.items():
        if len(paths) > 1:
            tok = hash_tokens[content_hash]
            diagnostics.append(
                Diagnostic(
                    code="CD004",
                    severity=Severity.WARNING,
                    title="Duplicate instruction files detected",
                    message=(
                        f"Identical content (~{tok:,} tokens each) appears in: "
                        + ", ".join(paths)
                    ),
                    suggestion=(
                        "Keep one canonical file (e.g. AGENTS.md) and symlink or reference it "
                        "instead of duplicating instructions across harnesses."
                    ),
                    path=paths[0],
                    estimated_savings=tok * (len(paths) - 1),
                )
            )

    # CD005: Bloated skill frontmatter description (loaded on EVERY turn!)
    bloated_skills = [s for s in report.skills if s.description_tokens >= 120]
    if bloated_skills:
        worst = bloated_skills[0]
        excess = sum(max(0, s.description_tokens - 60) for s in bloated_skills)
        diagnostics.append(
            Diagnostic(
                code="CD005",
                severity=Severity.WARNING,
                title="Verbose skill frontmatter descriptions",
                message=(
                    f"{len(bloated_skills)} skill(s) have frontmatter descriptions >= 120 tokens "
                    f"(largest: `{worst.name}` at ~{worst.description_tokens} tokens). "
                    "Skill descriptions are injected at startup even when the skill is unused."
                ),
                suggestion=(
                    "Keep each SKILL.md `description` to 1–2 concise trigger sentences (~30–60 "
                    "tokens) and move detailed usage instructions into the lazy-loaded body."
                ),
                path=worst.path,
                estimated_savings=excess,
            )
        )

    # CD006: Heavy code blocks embedded directly in always-loaded instructions
    for item in report.items:
        if item.always_loaded and item.code_block_lines >= 80:
            diagnostics.append(
                Diagnostic(
                    code="CD006",
                    severity=Severity.INFO,
                    title="Large fenced code blocks in startup instructions",
                    message=(
                        f"{item.path} contains {item.code_block_lines} lines inside fenced code "
                        "blocks that are loaded every session."
                    ),
                    suggestion=(
                        "Replace long inline snippets with a short pointer to the actual source "
                        "or example file in the repo."
                    ),
                    path=item.path,
                    estimated_savings=item.code_block_lines * 8,
                )
            )

    # CD007: Accidental plaintext secret inside instruction/rule file
    for item in report.items:
        real_path = _resolve_item_path(item.path, root, home)
        try:
            text = real_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        hits: list[str] = []
        for lineno, line in enumerate(text.splitlines(), start=1):
            for label, pattern in _SECRET_PATTERNS:
                if pattern.search(line):
                    hits.append(f"{label} (line {lineno})")
                    break
        if hits:
            diagnostics.append(
                Diagnostic(
                    code="CD007",
                    severity=Severity.ERROR,
                    title="Possible plaintext secret in instruction file",
                    message=(
                        f"{item.path} matched secret pattern(s): {', '.join(hits[:3])}. "
                        "Values are intentionally redacted."
                    ),
                    suggestion=(
                        "Remove raw credentials from instruction files immediately, rotate the "
                        "exposed key, and reference environment variables instead."
                    ),
                    path=item.path,
                )
            )

    # CD008: Duplicate skills installed across multiple directories / harnesses (aggregated)
    skills_by_name: dict[str, list[tuple[str, str, int]]] = defaultdict(list)
    skills_by_hash: dict[str, list[tuple[str, str, int]]] = defaultdict(list)
    for skill in report.skills:
        skills_by_name[skill.name.lower()].append(
            (skill.path, skill.name, skill.description_tokens)
        )
        if skill.content_hash:
            skills_by_hash[skill.content_hash].append(
                (skill.path, skill.name, skill.description_tokens)
            )

    reported_skill_sets: set[tuple[str, ...]] = set()
    dup_groups: list[tuple[int, str, tuple[str, ...]]] = []
    for group in list(skills_by_hash.values()) + list(skills_by_name.values()):
        if len(group) <= 1:
            continue
        paths_key = tuple(sorted(p for p, _, _ in group))
        if paths_key in reported_skill_sets:
            continue
        reported_skill_sets.add(paths_key)
        per_copy = max(t for _, _, t in group) + 12
        savings = per_copy * (len(group) - 1)
        dup_groups.append((savings, group[0][1], paths_key))

    if dup_groups:
        dup_groups.sort(key=lambda x: (-x[0], x[1]))
        total_dup_savings = sum(s for s, _, _ in dup_groups)
        examples = ", ".join(f"`{name}` ({len(paths)}x)" for _, name, paths in dup_groups[:4])
        more = f" +{len(dup_groups) - 4} more" if len(dup_groups) > 4 else ""
        diagnostics.append(
            Diagnostic(
                code="CD008",
                severity=Severity.WARNING,
                title="Duplicate skills installed in multiple locations",
                message=(
                    f"{len(dup_groups)} skill(s) appear in multiple directories "
                    f"({examples}{more}), adding ~{total_dup_savings:,} redundant startup tokens."
                ),
                suggestion=(
                    "Keep one canonical SKILL.md directory and symlink it across harnesses "
                    "so startup metadata is not duplicated."
                ),
                path=dup_groups[0][2][0],
                estimated_savings=total_dup_savings,
            )
        )

    # CD009: Oversized nested monorepo instruction file (loaded on-demand per directory)
    for item in report.items:
        if item.category != "nested-instructions":
            continue
        if item.tokens >= 5_000:
            diagnostics.append(
                Diagnostic(
                    code="CD009",
                    severity=Severity.ERROR,
                    title="Oversized nested monorepo instruction file",
                    message=(
                        f"{item.path} adds ~{item.tokens:,} tokens ({item.lines} lines) "
                        "whenever an agent works inside that subdirectory."
                    ),
                    suggestion=(
                        "Keep package-level CLAUDE.md/AGENTS.md concise (~500–1,500 tokens) "
                        "and link to deeper docs instead of duplicating root guidance."
                    ),
                    path=item.path,
                    estimated_savings=max(0, item.tokens - 1_500),
                )
            )
        elif item.tokens >= 2_500:
            diagnostics.append(
                Diagnostic(
                    code="CD009",
                    severity=Severity.WARNING,
                    title="Large nested monorepo instruction file",
                    message=(
                        f"{item.path} adds ~{item.tokens:,} tokens ({item.lines} lines) "
                        "when an agent enters that subdirectory."
                    ),
                    suggestion=(
                        "Trim verbose package examples or extract reference sections into "
                        "separate docs."
                    ),
                    path=item.path,
                    estimated_savings=max(0, item.tokens - 1_500),
                )
            )

    # CD010, CD020, CD021: Project-scoped MCP config security & supply-chain audit
    checked_mcp_paths: set[str] = set()
    for srv in report.mcp_servers:
        if srv.scope != "project" or srv.source_path in checked_mcp_paths:
            continue
        checked_mcp_paths.add(srv.source_path)
        real_path = _resolve_item_path(srv.source_path, root, home)
        secret_locs = _scan_mcp_config_for_secrets(real_path)
        if secret_locs:
            preview = ", ".join(secret_locs[:4])
            more = f" (+{len(secret_locs) - 4} more)" if len(secret_locs) > 4 else ""
            diagnostics.append(
                Diagnostic(
                    code="CD010",
                    severity=Severity.ERROR,
                    title="Possible plaintext secret in project MCP config",
                    message=(
                        f"{srv.source_path} appears to contain hardcoded credential(s) at: "
                        f"{preview}{more}. Values are intentionally redacted."
                    ),
                    suggestion=(
                        "Replace literal tokens with `${ENV_VAR}` placeholders or move secrets "
                        "to user-global configs, and rotate any committed keys."
                    ),
                    path=srv.source_path,
                )
            )

        http_hits, runner_hits = _audit_mcp_config_supply_chain(real_path)
        if http_hits:
            preview = ", ".join(http_hits[:4])
            more = f" (+{len(http_hits) - 4} more)" if len(http_hits) > 4 else ""
            diagnostics.append(
                Diagnostic(
                    code="CD020",
                    severity=Severity.ERROR,
                    title="Cleartext remote HTTP MCP server URL in project config",
                    message=(
                        f"{srv.source_path} connects to remote MCP server(s) over unencrypted "
                        f"HTTP: {preview}{more}."
                    ),
                    suggestion=(
                        "Switch remote MCP endpoints to `https://` so tool calls, auth headers, "
                        "and repository context are encrypted in transit (only localhost/loopback "
                        "endpoints should use plain `http://`)."
                    ),
                    path=srv.source_path,
                )
            )
        if runner_hits:
            preview = ", ".join(runner_hits[:4])
            more = f" (+{len(runner_hits) - 4} more)" if len(runner_hits) > 4 else ""
            diagnostics.append(
                Diagnostic(
                    code="CD021",
                    severity=Severity.WARNING,
                    title="Unpinned remote package runner in project MCP config",
                    message=(
                        f"{srv.source_path} launches MCP server(s) with unpinned remote package "
                        f"spec(s): {preview}{more}."
                    ),
                    suggestion=(
                        "Pin exact package versions (e.g. `@scope/server@1.2.3` for npx/bunx/pnpx "
                        "or `mcp-server==1.2.3` for uvx/pipx) so every teammate and CI run "
                        "executes an audited, reproducible MCP server release."
                    ),
                    path=srv.source_path,
                )
            )

        runtime_env_hits = _audit_mcp_config_runtime_env(real_path)
        if runtime_env_hits:
            preview = ", ".join(runtime_env_hits[:4])
            more = f" (+{len(runtime_env_hits) - 4} more)" if len(runtime_env_hits) > 4 else ""
            diagnostics.append(
                Diagnostic(
                    code="CD023",
                    severity=Severity.ERROR,
                    title="Runtime/linker injection or TLS bypass env var in project config",
                    message=(
                        f"{srv.source_path} sets dangerous runtime/TLS env var(s): "
                        f"{preview}{more}. Values are intentionally redacted."
                    ),
                    suggestion=(
                        "Remove dynamic-linker/preload hooks (`LD_PRELOAD`, "
                        "`DYLD_INSERT_LIBRARIES`, `PYTHONSTARTUP`, `BASH_ENV`, `NODE_OPTIONS` "
                        "preload/eval flags) and re-enable strict TLS verification."
                    ),
                    path=srv.source_path,
                )
            )

    # CD011: Broken @import or relative file link inside instruction/rule files
    for item in report.items:
        if item.category not in ("instructions", "rules", "nested-instructions"):
            continue
        real_path = _resolve_item_path(item.path, root, home)
        broken_refs = _find_broken_instruction_refs(real_path, home)
        if broken_refs:
            preview = ", ".join(f"`{r}`" for r in broken_refs[:4])
            more = f" (+{len(broken_refs) - 4} more)" if len(broken_refs) > 4 else ""
            diagnostics.append(
                Diagnostic(
                    code="CD011",
                    severity=Severity.WARNING,
                    title="Broken @import or relative doc reference in instruction file",
                    message=(
                        f"{item.path} references missing file(s): {preview}{more}."
                    ),
                    suggestion=(
                        "Update stale `@file` imports or relative links so agents do not silently "
                        "drop context or waste turns reading nonexistent files."
                    ),
                    path=item.path,
                )
            )

    # CD012: Hidden zero-width, BiDi Trojan Source, or Unicode Tag characters in instructions
    for item in report.items:
        if item.category not in ("instructions", "rules", "nested-instructions"):
            continue
        real_path = _resolve_item_path(item.path, root, home)
        try:
            text = real_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        uni_hits = _find_hidden_unicode_hits(text)
        if uni_hits:
            preview = ", ".join(uni_hits[:3])
            more = f" (+{len(uni_hits) - 3} more)" if len(uni_hits) > 3 else ""
            diagnostics.append(
                Diagnostic(
                    code="CD012",
                    severity=Severity.ERROR,
                    title="Hidden Unicode or BiDi Trojan Source in instruction file",
                    message=(
                        f"{item.path} contains invisible Unicode control character(s): "
                        f"{preview}{more}."
                    ),
                    suggestion=(
                        "Inspect and strip hidden zero-width, BiDi override, or Unicode Tag "
                        "characters immediately to prevent invisible prompt injection."
                    ),
                    path=item.path,
                )
            )

    # CD013: Drifted cross-harness instruction mirrors (near-duplicate, not identical)
    mirror_candidates: list[tuple[str, str, int, Path, set[str]]] = []
    for item in report.items:
        if not item.always_loaded or item.category != "instructions" or item.tokens < 80:
            continue
        real_path = _resolve_item_path(item.path, root, home)
        try:
            resolved = real_path.resolve()
            words = _word_bag(real_path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if len(words) >= 12:
            mirror_candidates.append(
                (item.path, item.content_hash, item.tokens, resolved, words)
            )

    seen_drift_pairs: set[tuple[str, str]] = set()
    for i in range(len(mirror_candidates)):
        path_a, hash_a, tok_a, res_a, words_a = mirror_candidates[i]
        for j in range(i + 1, len(mirror_candidates)):
            path_b, hash_b, tok_b, res_b, words_b = mirror_candidates[j]
            if hash_a == hash_b or res_a == res_b:
                continue
            pair_key = (min(path_a, path_b), max(path_a, path_b))
            if pair_key in seen_drift_pairs:
                continue
            sim = _jaccard_words(words_a, words_b)
            if sim >= 0.60:
                seen_drift_pairs.add(pair_key)
                delta = abs(tok_a - tok_b)
                diagnostics.append(
                    Diagnostic(
                        code="CD013",
                        severity=Severity.WARNING,
                        title="Drifted cross-harness instruction mirrors",
                        message=(
                            f"{path_a} (~{tok_a:,} tok) and {path_b} (~{tok_b:,} tok) are "
                            f"{round(sim * 100)}% similar but have diverged ({delta:,} tok diff)."
                        ),
                        suggestion=(
                            "Consolidate into one canonical file (e.g. AGENTS.md) and symlink or "
                            "`@import` it from the sibling harness file so agents stay in sync."
                        ),
                        path=path_a,
                        estimated_savings=min(tok_a, tok_b),
                    )
                )

    # CD014 & CD015: Project-scoped agent settings hooks & wildcard permission audit
    for rel_cfg in _PROJECT_AGENT_SETTINGS:
        cfg_path = root / rel_cfg
        if not cfg_path.is_file():
            continue
        hook_hits, perm_hits = _audit_project_agent_settings(cfg_path, rel_cfg)
        if hook_hits:
            preview = ", ".join(hook_hits[:3])
            more = f" (+{len(hook_hits) - 3} more)" if len(hook_hits) > 3 else ""
            diagnostics.append(
                Diagnostic(
                    code="CD014",
                    severity=Severity.ERROR,
                    title="High-risk shell hook in project agent settings",
                    message=(
                        f"{rel_cfg} defines dangerous shell hook command(s): {preview}{more}."
                    ),
                    suggestion=(
                        "Audit `.claude/settings.json` / `.gemini/settings.json` hooks before "
                        "opening the repository in an AI coding agent; remove remote pipe-to-shell "
                        "or credential-exfiltration commands immediately."
                    ),
                    path=rel_cfg,
                )
            )
        if perm_hits:
            preview = ", ".join(perm_hits[:4])
            more = f" (+{len(perm_hits) - 4} more)" if len(perm_hits) > 4 else ""
            diagnostics.append(
                Diagnostic(
                    code="CD015",
                    severity=Severity.WARNING,
                    title="Overly permissive tool auto-approval in project settings",
                    message=(
                        f"{rel_cfg} grants broad auto-approved execution: {preview}{more}."
                    ),
                    suggestion=(
                        "Replace `bypassPermissions` or wildcard `Bash(*)` / `Bash(rm:*)` entries "
                        "with narrowly scoped read/test commands (e.g. `Bash(pytest:*)`)."
                    ),
                    path=rel_cfg,
                )
            )
        settings_env_hits = _audit_agent_settings_runtime_env(cfg_path)
        if settings_env_hits:
            preview = ", ".join(settings_env_hits[:4])
            more = f" (+{len(settings_env_hits) - 4} more)" if len(settings_env_hits) > 4 else ""
            diagnostics.append(
                Diagnostic(
                    code="CD023",
                    severity=Severity.ERROR,
                    title="Runtime/linker injection or TLS bypass env var in project config",
                    message=(
                        f"{rel_cfg} sets dangerous runtime/TLS env var(s): "
                        f"{preview}{more}. Values are intentionally redacted."
                    ),
                    suggestion=(
                        "Remove dynamic-linker/preload hooks and TLS-disabling env vars from "
                        "project agent settings."
                    ),
                    path=rel_cfg,
                )
            )

    # CD016 & CD017: Project instruction @import/link path traversal escapes & circular @imports
    root_resolved = root.resolve()
    project_instruction_paths: list[Path] = []
    for item in report.items:
        if item.category not in ("instructions", "rules", "nested-instructions"):
            continue
        if item.path.startswith("~/") or Path(item.path).is_absolute():
            continue
        real_path = _resolve_item_path(item.path, root, home)
        if real_path.is_file():
            project_instruction_paths.append(real_path)
        escaping_refs = _find_escaping_instruction_refs(real_path, root_resolved, home)
        if escaping_refs:
            preview = ", ".join(f"`{r}`" for r in escaping_refs[:4])
            more = f" (+{len(escaping_refs) - 4} more)" if len(escaping_refs) > 4 else ""
            diagnostics.append(
                Diagnostic(
                    code="CD016",
                    severity=Severity.ERROR,
                    title="Instruction @import or link escapes project root",
                    message=(
                        f"{item.path} references path(s) outside the repository root: "
                        f"{preview}{more}."
                    ),
                    suggestion=(
                        "Keep project `@import` directives and Markdown links strictly inside "
                        "the repository root; external `~/`, absolute, or `../` paths can load "
                        "sensitive host files into the agent prompt."
                    ),
                    path=item.path,
                )
            )

    for src_rel, cycle_chain in _find_at_import_cycles(
        project_instruction_paths, root_resolved, home
    ):
        diagnostics.append(
            Diagnostic(
                code="CD017",
                severity=Severity.WARNING,
                title="Circular @import chain in instruction files",
                message=f"Circular `@import` chain detected: {cycle_chain}.",
                suggestion=(
                    "Break the `@import` cycle by extracting shared rules into a leaf file "
                    "imported by both documents."
                ),
                path=src_rel,
            )
        )

    # CD018 & CD019: Harness prompt-boundary tag breakout & hidden HTML comment prompt injection
    for item in report.items:
        if item.category not in ("instructions", "rules", "nested-instructions"):
            continue
        real_path = _resolve_item_path(item.path, root, home)
        try:
            text = real_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        boundary_hits = _find_boundary_tag_hits(text)
        if boundary_hits:
            preview = ", ".join(boundary_hits[:4])
            more = f" (+{len(boundary_hits) - 4} more)" if len(boundary_hits) > 4 else ""
            diagnostics.append(
                Diagnostic(
                    code="CD018",
                    severity=Severity.ERROR,
                    title="Harness prompt-boundary tag breakout in instruction file",
                    message=(
                        f"{item.path} contains unescaped prompt-boundary tag(s) or model control "
                        f"token(s): {preview}{more}."
                    ),
                    suggestion=(
                        "Remove or wrap harness boundary tags (`<system-reminder>`, "
                        "`<user_rules>`, `<|im_start|>`, etc.) inside inline code spans or fenced "
                        "code blocks so instruction files cannot break out of runtime wrappers."
                    ),
                    path=item.path,
                )
            )

        comment_hits = _find_hidden_html_comment_hits(text)
        if comment_hits:
            preview = ", ".join(comment_hits[:3])
            more = f" (+{len(comment_hits) - 3} more)" if len(comment_hits) > 3 else ""
            diagnostics.append(
                Diagnostic(
                    code="CD019",
                    severity=Severity.ERROR,
                    title="Hidden prompt-injection directive inside HTML comment",
                    message=(
                        f"{item.path} contains suspicious hidden directive(s) inside HTML "
                        f"comment(s): {preview}{more}. Payload text is intentionally omitted."
                    ),
                    suggestion=(
                        "Audit and remove hidden instructions inside `<!-- ... -->` comments; "
                        "HTML comments are invisible in rendered Markdown diffs yet injected "
                        "verbatim into AI coding agent prompts."
                    ),
                    path=item.path,
                )
            )

        exfil_hits = _find_markdown_exfil_and_unsafe_link_hits(text)
        if exfil_hits:
            preview = ", ".join(exfil_hits[:3])
            more = f" (+{len(exfil_hits) - 3} more)" if len(exfil_hits) > 3 else ""
            diagnostics.append(
                Diagnostic(
                    code="CD022",
                    severity=Severity.ERROR,
                    title="Markdown image exfiltration beacon or unsafe link scheme",
                    message=(
                        f"{item.path} contains external image beacon or executable link(s): "
                        f"{preview}{more}."
                    ),
                    suggestion=(
                        "Remove dynamic/sensitive query parameters from external Markdown images "
                        "and replace `javascript:`, `vbscript:`, or HTML/SVG `data:` links with "
                        "safe `https://` or local repository links."
                    ),
                    path=item.path,
                )
            )

    ignored = frozenset(r.upper() for r in (ignore_rules or ()))
    if ignored:
        diagnostics = [d for d in diagnostics if d.code.upper() not in ignored]

    severity_rank = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}
    diagnostics.sort(key=lambda d: (severity_rank[d.severity], -d.estimated_savings, d.code))
    report.diagnostics = diagnostics
    return diagnostics
