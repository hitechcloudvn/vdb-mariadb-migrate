from pathlib import Path

import pytest

from vdb_migrate.pg_ddl import Translator, translate
from vdb_migrate.pg_types import map_type, parse_type
from vdb_migrate.report import Severity

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    ("pg", "mariadb"),
    [
        ("integer", "INT"),
        ("bigint", "BIGINT"),
        ("smallint", "SMALLINT"),
        ("numeric(10,2)", "DECIMAL(10,2)"),
        ("double precision", "DOUBLE"),
        ("character varying(50)", "VARCHAR(50)"),
        ("character varying", "LONGTEXT"),
        ("text", "LONGTEXT"),
        ("boolean", "BOOLEAN"),
        ("timestamp without time zone", "DATETIME(6)"),
        ("timestamp(3) with time zone", "DATETIME(3)"),
        ("timestamptz", "DATETIME(6)"),
        ("date", "DATE"),
        ("jsonb", "JSON"),
        ("uuid", "UUID"),
        ("bytea", "LONGBLOB"),
        ("inet", "INET6"),
        ("text[]", "JSON"),
        ("integer ARRAY", "JSON"),
        ("char(2)", "CHAR(2)"),
    ],
)
def test_type_mapping(pg: str, mariadb: str) -> None:
    t, rest = parse_type(pg + " NOT NULL")
    assert map_type(t, "11.4", {}).sql == mariadb
    assert rest.strip() == "NOT NULL"


def test_serial_is_auto_increment() -> None:
    t, _ = parse_type("bigserial")
    mapped = map_type(t, "11.4", {})
    assert mapped.sql == "BIGINT" and mapped.auto_increment


def test_vector_depends_on_target() -> None:
    t, _ = parse_type("vector(768)")
    assert map_type(t, "11.8", {}).sql == "VECTOR(768)"
    assert map_type(t, "11.4", {}).error


def test_unknown_type_is_error() -> None:
    t, _ = parse_type("geometry(Point,4326)")
    assert map_type(t, "11.4", {}).error


def test_fixture_translation() -> None:
    ddl, findings = translate((FIXTURES / "postgres_schema.sql").read_text())
    assert "`id` BIGINT NOT NULL AUTO_INCREMENT" in ddl
    assert "`email` VARCHAR(768) NOT NULL" in ddl
    assert "`status` ENUM('new', 'paid', 'shipped') NOT NULL DEFAULT 'new'" in ddl
    assert "`created_at` DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)" in ddl
    assert "`ext_id` UUID NOT NULL DEFAULT (UUID())" in ddl
    assert "`tags` JSON NULL DEFAULT ('[]')" in ddl
    assert "PRIMARY KEY (`id`)" in ddl
    assert "UNIQUE KEY `customers_email_key` (`email`)" in ddl
    assert "CHECK ((status IN ('new', 'paid', 'shipped')))" in ddl
    assert "CREATE INDEX `orders_status_idx` ON `orders` (`status`, `id` DESC);" in ddl
    assert (
        "ALTER TABLE `orders` ADD CONSTRAINT `orders_customer_id_fkey` FOREIGN KEY "
        "(`customer_id`) REFERENCES `customers` (`id`) ON DELETE CASCADE;"
    ) in ddl
    assert "customers_lower_email" not in ddl
    assert "public." not in ddl and "::" not in ddl
    codes = {f.code for f in findings}
    assert {"expression-index", "index-method", "text-key", "skipped", "type"} <= codes
    assert not [f for f in findings if f.severity is Severity.ERROR]


def test_vector_fixture_on_118() -> None:
    ddl, findings = translate((FIXTURES / "postgres_vector.sql").read_text(), "11.8")
    assert "`embedding` VECTOR(3) NOT NULL" in ddl
    assert (
        "CREATE VECTOR INDEX `docs_embedding_idx` ON `docs` (`embedding`) DISTANCE=cosine;" in ddl
    )
    assert any(f.code == "vector-not-null" for f in findings)


def test_vector_fixture_on_114_reports_errors() -> None:
    _, findings = translate((FIXTURES / "postgres_vector.sql").read_text(), "11.4")
    assert {f.code for f in findings if f.severity is Severity.ERROR} == {"type", "vector-index"}


def test_auto_increment_without_key_gets_key() -> None:
    ddl, findings = translate("CREATE TABLE t (n serial, name text);")
    assert "KEY `t_n_ai` (`n`)" in ddl
    assert any(f.code == "auto-increment-key" for f in findings)


def test_partial_unique_index_skipped() -> None:
    ddl, findings = translate(
        "CREATE TABLE t (id int PRIMARY KEY, email text);"
        "CREATE UNIQUE INDEX t_email ON t (email) WHERE (email IS NOT NULL);"
    )
    assert "t_email" not in ddl
    assert any(f.code == "partial-index" for f in findings)


def test_quoted_identifiers_and_table_level_constraints() -> None:
    ddl, _ = translate(
        'CREATE TABLE "Users" ("Id" integer NOT NULL, "Name" varchar(10),'
        ' CONSTRAINT "Users_pk" PRIMARY KEY ("Id"), CONSTRAINT name_chk CHECK ("Name" <> \'\'));'
    )
    assert "CREATE TABLE `Users`" in ddl
    assert "PRIMARY KEY (`Id`)" in ddl
    assert "CHECK (`Name` <> '')" in ddl


def test_invalid_target() -> None:
    with pytest.raises(ValueError):
        Translator("12.0")
