"""MySQL -> MariaDB compatibility checks.

Works on DDL text (``mysqldump --no-data`` output or ``SHOW CREATE TABLE`` results), so
the file mode and the live mode share the same rules. Live mode adds account, sql_mode
and plugin checks that only a running server can answer.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from .report import Finding, Severity
from .sqltext import outer_parens, split_statements, split_top_level, unquote_ident

# MySQL 8 UCA 9.0.0 collations -> MariaDB UCA 14.0.0 collations (MariaDB 10.10+).
_LANG = {
    "vi": "vietnamese", "de_pb": "german2", "da": "danish", "cs": "czech", "es": "spanish",
    "es_trad": "spanish2", "et": "estonian", "hr": "croatian", "hu": "hungarian",
    "is": "icelandic", "la": "roman", "lt": "lithuanian", "lv": "latvian", "pl": "polish",
    "ro": "romanian", "sk": "slovak", "sl": "slovenian", "sv": "swedish", "tr": "turkish",
    "eo": "esperanto", "ja": "japanese", "ru": "russian", "zh": "chinese",
}  # fmt: skip
_COLL_RE = re.compile(r"\butf8mb4_(?:([a-z_]+?)_)?0900_(ai_ci|as_ci|as_cs|bin)\b", re.I)

RESERVED_IN_MARIADB = frozenset({
    "DELETE_DOMAIN_ID", "DO_DOMAIN_IDS", "GENERAL", "IGNORE_DOMAIN_IDS", "IGNORE_SERVER_IDS",
    "MASTER_HEARTBEAT_PERIOD", "PAGE_CHECKSUM", "PARSE_VCOL_EXPR", "REF_SYSTEM_ID",
    "RETURNING", "SLOW", "STATS_AUTO_RECALC", "STATS_PERSISTENT", "STATS_SAMPLE_PAGES",
})  # fmt: skip

_JSON_ARROW = re.compile(r"[`\w)]\s*->>?\s*'\$")
MYSQL_ONLY_AUTH = ("caching_sha2_password", "sha256_password", "authentication_ldap_sasl")
MYSQL8_DEFAULT_MODES = ("ONLY_FULL_GROUP_BY", "NO_ZERO_IN_DATE", "NO_ZERO_DATE")


def suggest_collation(mysql_collation: str) -> str | None:
    """Map a MySQL ``utf8mb4_*0900*`` collation to its MariaDB equivalent."""
    m = _COLL_RE.fullmatch(mysql_collation.strip())
    if not m:
        return None
    lang, kind = (m.group(1) or "").lower(), m.group(2).lower()
    if kind == "bin":
        return "utf8mb4_bin"
    if lang and lang not in _LANG:
        return f"utf8mb4_uca1400_{kind}"
    prefix = f"utf8mb4_uca1400_{_LANG[lang]}_" if lang else "utf8mb4_uca1400_"
    return prefix + kind


def check_ddl(sql: str) -> list[Finding]:
    """Check every statement of a DDL script."""
    findings: list[Finding] = []
    for stmt in split_statements(sql):
        findings.extend(check_statement(stmt))
    return findings


def check_statement(stmt: str) -> list[Finding]:
    head = stmt.lstrip()[:200].upper()
    if re.match(r"CREATE\s+(TEMPORARY\s+)?TABLE", head):
        return check_create_table(stmt)
    if re.match(r"(CREATE|ALTER)\s+USER", head):
        return _check_auth(_user_name(stmt), stmt)
    findings = _check_generic(stmt, _object_name(stmt))
    return findings


def check_create_table(stmt: str) -> list[Finding]:
    parts = outer_parens(stmt)
    if parts is None:
        return []
    before, body, after = parts
    table = unquote_ident(before.split()[-1])
    findings = _check_generic(stmt, table)
    findings += _check_table_options(table, after)
    for item in split_top_level(body):
        findings += _check_table_item(table, item)
    return findings


def _check_table_item(table: str, item: str) -> list[Finding]:
    upper = item.upper()
    if re.match(r"(UNIQUE\s+|FULLTEXT\s+|SPATIAL\s+)?(KEY|INDEX)\b", upper):
        return _check_index(table, item)
    if re.match(r"(PRIMARY|CONSTRAINT|FOREIGN|CHECK)\b", upper):
        return []
    return _check_column(table, item)


def _check_column(table: str, item: str) -> list[Finding]:
    name = unquote_ident(item.split()[0])
    obj = f"{table}.{name}"
    upper = item.upper()
    findings: list[Finding] = []
    col_type = item.split()[1].upper() if len(item.split()) > 1 else ""
    if col_type == "JSON":
        findings.append(
            Finding(
                Severity.INFO,
                "json-type",
                obj,
                "MariaDB JSON is LONGTEXT with a JSON_VALID() check, not a binary type",
                "Index JSON paths through a generated column (JSON_VALUE) instead of "
                "multi-valued indexes",
            )
        )
    if "GENERATED ALWAYS" in upper or re.search(r"\bAS\s*\(", upper):
        if re.search(r"\bNOT\s+NULL\b", upper):
            findings.append(
                Finding(
                    Severity.ERROR,
                    "generated-not-null",
                    obj,
                    "MariaDB does not allow NOT NULL on generated columns",
                    "Remove NOT NULL from the generated column definition",
                )
            )
        findings.append(
            Finding(
                Severity.INFO,
                "generated-column",
                obj,
                "Generated column: check the expression uses functions available in MariaDB",
            )
        )
    if re.search(r"\bSRID\s+\d+", upper):
        findings.append(
            Finding(
                Severity.ERROR,
                "srid-attribute",
                obj,
                "Column attribute SRID is MySQL syntax",
                "Use REF_SYSTEM_ID=<srid> in MariaDB, or drop the attribute",
            )
        )
    if re.search(r"\bINVISIBLE\b", upper):
        findings.append(
            Finding(
                Severity.INFO,
                "invisible-column",
                obj,
                "Invisible columns are supported in MariaDB (10.3+); SELECT * behaves the same",
            )
        )
    if name.upper() in RESERVED_IN_MARIADB:
        findings.append(_reserved(obj, name))
    return findings


def _check_index(table: str, item: str) -> list[Finding]:
    findings: list[Finding] = []
    parts = outer_parens(item)
    name = unquote_ident(parts[0].split()[-1]) if parts and len(parts[0].split()) > 1 else "?"
    obj = f"{table}.{name}"
    if parts and any(p.strip().startswith("(") for p in split_top_level(parts[1])):
        findings.append(
            Finding(
                Severity.ERROR,
                "functional-index",
                obj,
                "Functional key parts ((expr)) are MySQL 8 syntax; MariaDB does not support them",
                "Add a generated column for the expression and index that column",
            )
        )
    if parts and re.search(r"\bINVISIBLE\b", parts[2], re.I):
        findings.append(
            Finding(
                Severity.ERROR,
                "invisible-index",
                obj,
                "INVISIBLE indexes are MySQL syntax",
                "Use IGNORED (MariaDB 10.6+): ALTER TABLE ... ALTER INDEX name IGNORED",
            )
        )
    return findings


def _check_table_options(table: str, options: str) -> list[Finding]:
    findings: list[Finding] = []
    engine = re.search(r"ENGINE\s*=?\s*(\w+)", options, re.I)
    if engine and engine.group(1).lower() not in {"innodb", "myisam", "aria", "memory"}:
        findings.append(
            Finding(
                Severity.ERROR,
                "engine",
                table,
                f"Engine {engine.group(1)} is not available",
                "Use ENGINE=InnoDB",
            )
        )
    if re.search(r"ENCRYPTION\s*=\s*'Y'", options, re.I):
        findings.append(
            Finding(
                Severity.WARNING,
                "table-encryption",
                table,
                "ENCRYPTION='Y' is MySQL syntax; MariaDB uses ENCRYPTED=YES",
                "Remove the option; data-at-rest encryption on a managed service is handled "
                "by the provider",
            )
        )
    return findings


def _check_generic(stmt: str, obj: str) -> list[Finding]:
    findings: list[Finding] = []
    for coll in sorted({m.group(0) for m in _COLL_RE.finditer(stmt)}):
        findings.append(
            Finding(
                Severity.ERROR,
                "collation-0900",
                obj,
                f"Collation {coll} does not exist in MariaDB",
                f"Use {suggest_collation(coll)}",
            )
        )
    if re.search(r"\bJSON_TABLE\s*\(", stmt, re.I):
        findings.append(
            Finding(
                Severity.WARNING,
                "json-table",
                obj,
                "JSON_TABLE exists in MariaDB 10.6+, but error handling and type conversion differ",
                "Test queries using JSON_TABLE against MariaDB",
            )
        )
    if _JSON_ARROW.search(stmt):
        findings.append(
            Finding(
                Severity.ERROR,
                "json-arrow",
                obj,
                "MySQL's -> / ->> JSON operators are not supported by MariaDB",
                "Use JSON_EXTRACT(col, '$.path') / JSON_UNQUOTE(JSON_EXTRACT(...)) or "
                "JSON_VALUE(col, '$.path')",
            )
        )
    if re.search(r"\bgroup_replication", stmt, re.I):
        findings.append(
            Finding(
                Severity.ERROR,
                "group-replication",
                obj,
                "MySQL Group Replication is not available in MariaDB",
                "Use the vDB high_availability option (primary + replica or 3-node cluster)",
            )
        )
    return findings


def _check_auth(user: str, stmt: str) -> list[Finding]:
    for plugin in MYSQL_ONLY_AUTH:
        if plugin in stmt.lower():
            return [_auth_finding(user, plugin)]
    return []


def _auth_finding(user: str, plugin: str) -> Finding:
    return Finding(
        Severity.ERROR,
        "auth-plugin",
        user,
        f"Authentication plugin {plugin} is MySQL-only",
        "Re-create the account on MariaDB with a new password "
        "(IDENTIFIED BY ... uses mysql_native_password; ed25519 is also available)",
    )


def _reserved(obj: str, word: str) -> Finding:
    return Finding(
        Severity.WARNING,
        "reserved-word",
        obj,
        f"{word} is a reserved word in MariaDB",
        "Quote it with backticks in application SQL, or rename it",
    )


def _user_name(stmt: str) -> str:
    m = re.search(r"USER\s+(?:IF\s+(?:NOT\s+)?EXISTS\s+)?(\S+)", stmt, re.I)
    return m.group(1) if m else "?"


def _object_name(stmt: str) -> str:
    words = stmt.split()
    return " ".join(words[:3]) if words else "?"


def check_sql_mode(sql_mode: str) -> list[Finding]:
    """Warn about MySQL 8 default modes that MariaDB does not enable by default."""
    active = {m.strip().upper() for m in sql_mode.split(",") if m.strip()}
    missing = [m for m in MYSQL8_DEFAULT_MODES if m in active]
    if not missing:
        return []
    return [
        Finding(
            Severity.WARNING,
            "sql-mode",
            "@@sql_mode",
            f"Source uses {', '.join(missing)}; MariaDB does not enable them by default",
            "Set the same sql_mode for your application sessions (SET SESSION sql_mode=...) "
            "or ask support to set it on the vDB service",
        )
    ]


def check_accounts(rows: Iterable[tuple[str, str, str]]) -> list[Finding]:
    """rows: (user, host, plugin) from mysql.user."""
    return [
        _auth_finding(f"'{user}'@'{host}'", plugin)
        for user, host, plugin in rows
        if plugin in MYSQL_ONLY_AUTH
    ]


def check_plugins(active_plugins: Iterable[str]) -> list[Finding]:
    names = {p.lower() for p in active_plugins}
    findings = []
    if "group_replication" in names:
        findings.append(
            Finding(
                Severity.ERROR,
                "group-replication",
                "plugins",
                "Group Replication is active on the source; MariaDB has no equivalent plugin",
                "Use the vDB high_availability option instead",
            )
        )
    return findings
