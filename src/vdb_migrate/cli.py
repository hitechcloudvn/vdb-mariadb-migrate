"""Command-line interface: ``vdb-migrate``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, live, mysql_check, pg_ddl
from .plan import PlanInput, runbook
from .report import Finding, Severity, to_json, to_text


def _emit(findings: list[Finding], fmt: str) -> int:
    sys.stdout.write(to_json(findings) + "\n" if fmt == "json" else to_text(findings))
    return 1 if any(f.severity is Severity.ERROR for f in findings) else 0


def cmd_check_mysql(args: argparse.Namespace) -> int:
    if args.ddl:
        findings = mysql_check.check_ddl(Path(args.ddl).read_text(encoding="utf-8"))
        if args.sql_mode:
            findings += mysql_check.check_sql_mode(args.sql_mode)
    else:
        conn = live.connect_from_env()
        try:
            schemas = args.schema or live.user_schemas(conn)
            findings = live.scan(conn, schemas)
        finally:
            conn.close()
    return _emit(findings, args.format)


def cmd_pg_ddl(args: argparse.Namespace) -> int:
    source = sys.stdin.read() if args.file == "-" else Path(args.file).read_text("utf-8")
    ddl, findings = pg_ddl.translate(source, args.target)
    if args.output:
        Path(args.output).write_text(ddl, encoding="utf-8")
    else:
        sys.stdout.write(ddl)
    sys.stderr.write(to_text(findings))
    return 1 if args.strict and any(f.severity is Severity.ERROR for f in findings) else 0


def cmd_plan(args: argparse.Namespace) -> int:
    sys.stdout.write(
        runbook(PlanInput(args.source, args.size_gb, args.downtime_min, args.target, args.schemas))
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vdb-migrate", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check-mysql", help="scan a MySQL schema for MariaDB compatibility")
    src = c.add_mutually_exclusive_group(required=True)
    src.add_argument("--ddl", help="mysqldump --no-data file")
    src.add_argument(
        "--live",
        action="store_true",
        help="connect with MYSQL_HOST/PORT/USER/PASSWORD/SSL_CA env vars",
    )
    c.add_argument("--schema", action="append", help="schema to scan (live; repeatable)")
    c.add_argument("--sql-mode", help="source sql_mode to check (file mode)")
    c.add_argument("--format", choices=["text", "json"], default="text")
    c.set_defaults(func=cmd_check_mysql)

    p = sub.add_parser("pg-ddl", help="translate PostgreSQL DDL to MariaDB")
    p.add_argument("file", help="pg_dump --schema-only file, or - for stdin")
    p.add_argument("--target", choices=pg_ddl.TARGETS, default="11.4")
    p.add_argument("-o", "--output", help="write DDL here instead of stdout")
    p.add_argument("--strict", action="store_true", help="exit 1 when errors are reported")
    p.set_defaults(func=cmd_pg_ddl)

    r = sub.add_parser("plan", help="print a migration runbook")
    r.add_argument("--source", choices=["mysql", "postgres", "mariadb"], required=True)
    r.add_argument("--size-gb", type=float, required=True)
    r.add_argument("--downtime-min", type=int, default=60)
    r.add_argument("--target", choices=pg_ddl.TARGETS, default="11.4")
    r.add_argument("--schemas", default="app", help="comma-separated schema names")
    r.set_defaults(func=cmd_plan)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
