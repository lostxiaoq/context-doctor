"""Configuration loader for .context-doctor.toml and [tool.context-doctor] in pyproject.toml."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback
    tomllib = None  # type: ignore[assignment]


@dataclass(frozen=True)
class ProjectConfig:
    """Optional repository-level defaults loaded from TOML."""

    max_tokens: int | None = None
    window_tokens: int | None = None
    price_per_m: float | None = None
    ignore_rules: frozenset[str] = field(default_factory=frozenset)
    ignore_paths: tuple[str, ...] = ()
    scan_nested: bool | None = None
    source_path: str | None = None


def _parse_minimal_toml_fallback(text: str) -> dict[str, Any]:
    """Tiny flat/array TOML parser used only on Python 3.10 if tomllib is absent."""
    data: dict[str, Any] = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("[") or "=" not in line:
            continue
        k, v = [part.strip() for part in line.split("=", 1)]
        if v.startswith("[") and v.endswith("]"):
            inner = v[1:-1].strip()
            items = [x.strip().strip('"').strip("'") for x in inner.split(",") if x.strip()]
            data[k] = items
        elif v.lower() in ("true", "false"):
            data[k] = v.lower() == "true"
        elif v.isdigit():
            data[k] = int(v)
        else:
            try:
                data[k] = float(v)
            except ValueError:
                data[k] = v.strip('"').strip("'")
    return data


def _extract_section(path: Path, nested_tool_key: bool) -> dict[str, Any] | None:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    if tomllib is not None:
        try:
            parsed = tomllib.loads(raw)
        except Exception:
            return None
        if nested_tool_key:
            tool = parsed.get("tool")
            if isinstance(tool, dict) and isinstance(tool.get("context-doctor"), dict):
                return tool["context-doctor"]
            return None
        return parsed if isinstance(parsed, dict) else None
    if nested_tool_key:
        return None
    return _parse_minimal_toml_fallback(raw)


def load_project_config(root: str | Path) -> ProjectConfig:
    """Load ``.context-doctor.toml`` or ``pyproject.toml`` ``[tool.context-doctor]``."""
    root_path = Path(root).expanduser().resolve()
    candidates = (
        (root_path / ".context-doctor.toml", False),
        (root_path / "pyproject.toml", True),
    )
    for path, nested in candidates:
        if not path.is_file():
            continue
        section = _extract_section(path, nested)
        if not section:
            continue
        max_tokens = section.get("max_tokens")
        window_tokens = section.get("window_tokens")
        price_per_m = section.get("price_per_m")
        ignore_rules = section.get("ignore_rules") or []
        ignore_paths = section.get("ignore_paths") or []
        scan_nested = section.get("scan_nested")
        return ProjectConfig(
            max_tokens=int(max_tokens) if isinstance(max_tokens, int) else None,
            window_tokens=int(window_tokens) if isinstance(window_tokens, int) else None,
            price_per_m=float(price_per_m) if isinstance(price_per_m, (int, float)) else None,
            ignore_rules=frozenset(str(r).upper() for r in ignore_rules if isinstance(r, str)),
            ignore_paths=tuple(str(p) for p in ignore_paths if isinstance(p, str)),
            scan_nested=scan_nested if isinstance(scan_nested, bool) else None,
            source_path=str(path.name),
        )
    return ProjectConfig()
