"""Live MySQL scan: read DDL and settings from information_schema / SHOW statements."""

from __future__ import annotations

import os
from typing import Any

import pymysql

from . import mysql_check
from .report import Finding, Severity

SYSTEM_SCHEMAS = ("mysql", "sys", "information_schema", "performance_schema")
SYSTEM_USERS = ("mysql.sys", "mysql.session", "mysql.infoschema")


def connect_from_env(prefix: str = "MYSQL_") -> Any:
    """Connect using ``<prefix>HOST/PORT/USER/PASSWORD/SSL_CA`` environment variables."""
    ssl_ca = os.environ.get(f"{prefix}SSL_CA")
    return pymysql.connect(
        host=os.environ.get(f"{prefix}HOST", "127.0.0.1"),
        port=int(os.environ.get(f"{prefix}PORT", "3306")),
        user=os.environ.get(f"{prefix}USER", "root"),
        password=os.environ.get(f"{prefix}PASSWORD", ""),
        ssl={"ca": ssl_ca} if ssl_ca else None,
        connect_timeout=10,
    )


def scan(conn: Any, schemas: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    with conn.cursor() as cur:
        for schema in schemas:
            findings += _scan_schema(cur, schema)
        cur.execute("SELECT @@GLOBAL.sql_mode")
        findings += mysql_check.check_sql_mode(str(cur.fetchone()[0]))
        cur.execute(
            "SELECT PLUGIN_NAME FROM information_schema.PLUGINS WHERE PLUGIN_STATUS = 'ACTIVE'"
        )
        findings += mysql_check.check_plugins(r[0] for r in cur.fetchall())
        findings += _scan_accounts(cur)
    return findings


def _scan_schema(cur: Any, schema: str) -> list[Finding]:
    findings: list[Finding] = []
    cur.execute(
        "SELECT TABLE_NAME, TABLE_TYPE FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s "
        "ORDER BY TABLE_NAME",
        (schema,),
    )
    for name, table_type in cur.fetchall():
        kind = "VIEW" if table_type == "VIEW" else "TABLE"
        cur.execute(f"SHOW CREATE {kind} `{schema}`.`{name}`")
        findings += mysql_check.check_ddl(str(cur.fetchone()[1]))
    cur.execute(
        "SELECT ROUTINE_NAME, ROUTINE_DEFINITION FROM information_schema.ROUTINES "
        "WHERE ROUTINE_SCHEMA = %s",
        (schema,),
    )
    for name, body in cur.fetchall():
        findings += [
            f.__class__(f.severity, f.code, f"{schema}.{name}", f.message, f.suggestion)
            for f in mysql_check.check_ddl(str(body or ""))
        ]
    return findings


def _scan_accounts(cur: Any) -> list[Finding]:
    try:
        cur.execute("SELECT user, host, plugin FROM mysql.user")
    except pymysql.err.MySQLError:
        return [
            Finding(
                Severity.INFO,
                "accounts-skipped",
                "mysql.user",
                "No privilege to read mysql.user; account plugins not checked",
            )
        ]
    rows = [(str(u), str(h), str(p)) for u, h, p in cur.fetchall() if u not in SYSTEM_USERS]
    return mysql_check.check_accounts(rows)


def user_schemas(conn: Any) -> list[str]:
    with conn.cursor() as cur:
        cur.execute("SELECT SCHEMA_NAME FROM information_schema.SCHEMATA ORDER BY SCHEMA_NAME")
        return [r[0] for r in cur.fetchall() if r[0] not in SYSTEM_SCHEMAS]
