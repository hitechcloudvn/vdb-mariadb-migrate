"""Findings shared by all checks."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from enum import Enum


class Severity(str, Enum):
    ERROR = "error"  # will fail on MariaDB or change behaviour; must fix
    WARNING = "warning"  # works, but differs; review
    INFO = "info"  # good to know


@dataclass(frozen=True)
class Finding:
    severity: Severity
    code: str
    obj: str
    message: str
    suggestion: str = ""


_ORDER = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}


def sort_findings(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: (_ORDER[f.severity], f.obj, f.code))


def to_text(findings: list[Finding]) -> str:
    if not findings:
        return "No compatibility issues found.\n"
    lines = []
    for f in sort_findings(findings):
        lines.append(f"{f.severity.value.upper():7} {f.code:22} {f.obj}: {f.message}")
        if f.suggestion:
            lines.append(f"        -> {f.suggestion}")
    counts = {s: sum(1 for f in findings if f.severity is s) for s in Severity}
    lines.append(
        f"\n{counts[Severity.ERROR]} error(s), {counts[Severity.WARNING]} warning(s), "
        f"{counts[Severity.INFO]} info"
    )
    return "\n".join(lines) + "\n"


def to_json(findings: list[Finding]) -> str:
    return json.dumps(
        [asdict(f) | {"severity": f.severity.value} for f in sort_findings(findings)],
        ensure_ascii=False,
        indent=2,
    )
