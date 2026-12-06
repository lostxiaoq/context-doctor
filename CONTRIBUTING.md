# Contributing to context-doctor

Contributions of all sizes are welcome — bug fixes, new harness support, diagnostic rules, and documentation improvements.

## Design Principles

1. **Zero required runtime dependencies** — core features must run on pure Python 3.10+ stdlib (`tiktoken` stays optional).
2. **Read-only & secret-safe** — never modify user files automatically, and never capture, log, or print raw credentials or MCP `env` values.
3. **Actionable over noisy** — every diagnostic rule (`CD001`–`CD010`) should point to a clear root cause and a concrete fix.

## Local Setup

```bash
git clone https://github.com/lostxiaoq/context-doctor.git
cd context-doctor
uv run --extra dev pytest -v
uv run --extra dev ruff check src tests
```

## Pull Request Checklist

- Add or update unit tests in `tests/` covering the bug fix or feature.
- Ensure `uv run --extra dev pytest` and `uv run --extra dev ruff check src tests` pass cleanly.
- If adding or modifying a diagnostic rule, update `src/context_doctor/rules.py` and the Diagnostic Rules table in `README.md`.
- Keep changes focused on one concern per pull request.
