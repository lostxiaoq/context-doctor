"""SARIF 2.1.0 renderer for GitHub Code Scanning and IDE security panels."""

from __future__ import annotations

import json
from typing import Any

from context_doctor import __version__
from context_doctor.models import ContextReport, Severity

_SARIF_SCHEMA = (
    "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/main/sarif-2.1/schema/"
    "sarif-schema-2.1.0.json"
)
_REPO_URL = "https://github.com/lostxiaoq/context-doctor"


def _sarif_level(severity: Severity) -> str:
    if severity is Severity.ERROR:
        return "error"
    if severity is Severity.WARNING:
        return "warning"
    return "note"


def render_sarif(report: ContextReport) -> str:
    """Render diagnostics in SARIF 2.1.0 JSON format."""
    rules_by_id: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []

    for diag in report.diagnostics:
        level = _sarif_level(diag.severity)
        if diag.code not in rules_by_id:
            rules_by_id[diag.code] = {
                "id": diag.code,
                "name": diag.code,
                "shortDescription": {"text": diag.title},
                "help": {"text": diag.suggestion},
                "defaultConfiguration": {"level": level},
            }

        entry: dict[str, Any] = {
            "ruleId": diag.code,
            "level": level,
            "message": {"text": f"{diag.message} Fix: {diag.suggestion}"},
        }
        if diag.path and not diag.path.startswith("~/") and not diag.path.startswith("/"):
            entry["locations"] = [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": diag.path.replace("\\", "/")},
                    }
                }
            ]
        if diag.estimated_savings > 0:
            entry["properties"] = {"estimatedSavingsTokens": diag.estimated_savings}
        results.append(entry)

    sarif = {
        "$schema": _SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "context-doctor",
                        "version": __version__,
                        "informationUri": _REPO_URL,
                        "rules": list(rules_by_id.values()),
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(sarif, indent=2, ensure_ascii=False)
