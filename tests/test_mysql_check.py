from pathlib import Path

import pytest

from vdb_migrate.mysql_check import (
    check_accounts,
    check_ddl,
    check_plugins,
    check_sql_mode,
    suggest_collation,
)
from vdb_migrate.report import Severity, to_json, to_text

FIXTURE = Path(__file__).parent / "fixtures" / "mysql_schema.sql"


@pytest.mark.parametrize(
    ("mysql", "mariadb"),
    [
        ("utf8mb4_0900_ai_ci", "utf8mb4_uca1400_ai_ci"),
        ("utf8mb4_0900_as_cs", "utf8mb4_uca1400_as_cs"),
        ("utf8mb4_0900_bin", "utf8mb4_bin"),
        ("utf8mb4_vi_0900_ai_ci", "utf8mb4_uca1400_vietnamese_ai_ci"),
        ("utf8mb4_de_pb_0900_ai_ci", "utf8mb4_uca1400_german2_ai_ci"),
        ("utf8mb4_general_ci", None),
    ],
)
def test_suggest_collation(mysql: str, mariadb: str | None) -> None:
    assert suggest_collation(mysql) == mariadb


def codes() -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for f in check_ddl(FIXTURE.read_text()):
        result.setdefault(f.code, set()).add(f.obj)
    return result


def test_fixture_findings() -> None:
    found = codes()
    assert found["collation-0900"] == {"customers"}
    assert found["functional-index"] == {"customers.idx_email_lower"}
    assert found["invisible-index"] == {"customers.idx_name"}
    assert found["generated-not-null"] == {"customers.email_domain"}
    assert found["srid-attribute"] == {"customers.location"}
    assert found["invisible-column"] == {"customers.secret_note"}
    assert found["reserved-word"] == {"customers.general"}
    assert found["json-type"] == {"customers.profile"}
    assert "json-arrow" in found
    assert found["auth-plugin"] == {"'legacy_app'@'localhost'"}
    assert "orders" not in {o for objs in found.values() for o in objs}


def test_collation_suggestions_in_text() -> None:
    text = to_text(check_ddl(FIXTURE.read_text()))
    assert "utf8mb4_uca1400_vietnamese_ai_ci" in text
    assert "error(s)" in text


def test_clean_schema() -> None:
    clean = "CREATE TABLE t (id INT PRIMARY KEY) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;"
    assert check_ddl(clean) == []
    assert to_text([]) == "No compatibility issues found.\n"


def test_engine_and_encryption() -> None:
    found = check_ddl("CREATE TABLE t (id INT) ENGINE=ndbcluster ENCRYPTION='Y';")
    assert {f.code for f in found} == {"engine", "table-encryption"}


def test_group_replication_and_json_table() -> None:
    found = check_ddl(
        "SET GLOBAL group_replication_bootstrap_group=ON;"
        "SELECT * FROM JSON_TABLE('[]', '$[*]' COLUMNS (a INT PATH '$')) jt;"
    )
    assert {f.code for f in found} == {"group-replication", "json-table"}


def test_sql_mode() -> None:
    [f] = check_sql_mode("ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,NO_ZERO_DATE")
    assert f.severity is Severity.WARNING and "ONLY_FULL_GROUP_BY" in f.message
    assert check_sql_mode("STRICT_TRANS_TABLES") == []


def test_accounts_and_plugins() -> None:
    rows = [("app", "%", "caching_sha2_password"), ("old", "%", "mysql_native_password")]
    assert [f.obj for f in check_accounts(rows)] == ["'app'@'%'"]
    assert check_plugins(["InnoDB", "group_replication"])[0].code == "group-replication"


def test_json_output_sorted_errors_first() -> None:
    out = to_json(check_ddl(FIXTURE.read_text()))
    assert out.index('"error"') < out.index('"info"')
