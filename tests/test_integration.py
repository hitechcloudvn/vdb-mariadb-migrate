"""Integration tests: apply generated DDL to real MariaDB, scan a real MySQL 8.0.

MariaDB: TEST_MARIADB_HOST, TEST_MARIADB_PORT, TEST_MARIADB_PASSWORD (root),
TEST_MARIADB_VERSION (10.11 | 11.4 | 11.8). MySQL: MYSQL_HOST, MYSQL_PORT, MYSQL_USER,
MYSQL_PASSWORD (same variables the CLI uses for --live).
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pymysql
import pytest

from vdb_migrate import live
from vdb_migrate.cli import main
from vdb_migrate.mysql_check import check_ddl
from vdb_migrate.pg_ddl import translate
from vdb_migrate.sqltext import split_statements

pytestmark = pytest.mark.integration
FIXTURES = Path(__file__).parent / "fixtures"
VERSION = os.environ.get("TEST_MARIADB_VERSION", "11.4")


def mariadb(database: str | None = None) -> Any:
    return pymysql.connect(
        host=os.environ.get("TEST_MARIADB_HOST", "127.0.0.1"),
        port=int(os.environ.get("TEST_MARIADB_PORT", "3306")),
        user="root",
        password=os.environ["TEST_MARIADB_PASSWORD"],
        database=database,
        autocommit=True,
    )


@pytest.fixture
def fresh_db(request: pytest.FixtureRequest) -> Iterator[Any]:
    name = "it_" + request.node.name.replace("[", "_").replace("]", "")[:50]
    admin = mariadb()
    with admin.cursor() as cur:
        cur.execute(f"DROP DATABASE IF EXISTS `{name}`")
        cur.execute(f"CREATE DATABASE `{name}`")
    conn = mariadb(name)
    yield conn
    conn.close()
    with admin.cursor() as cur:
        cur.execute(f"DROP DATABASE `{name}`")
    admin.close()


def apply(conn: Any, ddl: str) -> None:
    with conn.cursor() as cur:
        for stmt in split_statements(ddl):
            cur.execute(stmt)


def test_server_version_matches_matrix() -> None:
    conn = mariadb()
    with conn.cursor() as cur:
        cur.execute("SELECT VERSION()")
        assert cur.fetchone()[0].startswith(VERSION)


def test_postgres_translation_applies(fresh_db: Any) -> None:
    ddl, _ = translate((FIXTURES / "postgres_schema.sql").read_text(), VERSION)
    apply(fresh_db, ddl)
    with fresh_db.cursor() as cur:
        cur.execute("INSERT INTO customers (email) VALUES ('an@example.com')")
        cur.execute("SELECT id, ext_id, profile, tags, active, full_name FROM customers")
        cid, ext_id, profile, tags, active, full_name = cur.fetchone()
        assert cid == 1 and len(str(ext_id)) == 36
        assert (profile, tags, active, full_name) == ("{}", "[]", 1, "")
        cur.execute("INSERT INTO orders (customer_id, total) VALUES (%s, 10.5)", (cid,))
        with pytest.raises(pymysql.err.IntegrityError):  # FK enforced
            cur.execute("INSERT INTO orders (customer_id, total) VALUES (999, 1)")
        with pytest.raises(pymysql.err.OperationalError):  # CHECK enforced
            cur.execute("INSERT INTO orders (customer_id, total) VALUES (%s, -1)", (cid,))
        with pytest.raises(pymysql.err.IntegrityError):  # UNIQUE enforced
            cur.execute("INSERT INTO customers (email) VALUES ('an@example.com')")
        cur.execute("DELETE FROM customers")
        cur.execute("SELECT COUNT(*) FROM orders")
        assert cur.fetchone()[0] == 0  # ON DELETE CASCADE


def test_postgres_vector_translation(fresh_db: Any) -> None:
    if VERSION != "11.8":
        pytest.skip("MariaDB Vector needs 11.8")
    ddl, _ = translate((FIXTURES / "postgres_vector.sql").read_text(), "11.8")
    apply(fresh_db, ddl)
    with fresh_db.cursor() as cur:
        cur.executemany(
            "INSERT INTO docs (title, embedding) VALUES (%s, VEC_FromText(%s))",
            [("a", "[1,0,0]"), ("b", "[0,1,0]"), ("c", "[0.9,0.1,0]")],
        )
        cur.execute(
            "SELECT title FROM docs ORDER BY VEC_DISTANCE_COSINE(embedding, "
            "VEC_FromText('[1,0,0]')) LIMIT 2"
        )
        assert [r[0] for r in cur.fetchall()] == ["a", "c"]


def test_suggested_collations_exist() -> None:
    suggestions = {
        f.suggestion.removeprefix("Use ")
        for f in check_ddl((FIXTURES / "mysql_schema.sql").read_text())
        if f.code == "collation-0900"
    }
    assert suggestions
    conn = mariadb()
    with conn.cursor() as cur:
        for coll in sorted(suggestions):
            # Full utf8mb4_uca1400_* names are resolved by the server; I_S.COLLATIONS lists
            # the character-set-independent uca1400_* names, so use the collation instead.
            cur.execute(f"SELECT _utf8mb4'Đà Nẵng' COLLATE {coll} = _utf8mb4'da nang'")
            assert cur.fetchone()[0] in (0, 1), coll


@pytest.fixture(scope="module")
def mysql_loaded() -> Iterator[Any]:
    conn = live.connect_from_env()
    with conn.cursor() as cur:
        cur.execute("DROP DATABASE IF EXISTS shop")
        cur.execute("CREATE DATABASE shop")
        cur.execute("USE shop")
        for stmt in split_statements((FIXTURES / "mysql_schema.sql").read_text()):
            cur.execute(stmt)
    yield conn
    conn.close()


def test_live_mysql_scan(mysql_loaded: Any) -> None:
    findings = live.scan(mysql_loaded, ["shop"])
    codes = {f.code for f in findings}
    assert {
        "collation-0900",
        "functional-index",
        "invisible-index",
        "generated-not-null",
        "srid-attribute",
        "json-type",
        "sql-mode",
        "auth-plugin",
    } <= codes
    assert any(f.obj == "'legacy_app'@'localhost'" for f in findings)


def test_live_cli(mysql_loaded: Any, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check-mysql", "--live", "--schema", "shop"]) == 1
    assert "utf8mb4_uca1400_vietnamese_ai_ci" in capsys.readouterr().out
