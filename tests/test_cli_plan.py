from pathlib import Path

import pytest

from vdb_migrate.cli import main
from vdb_migrate.plan import PlanInput, runbook

FIXTURES = Path(__file__).parent / "fixtures"


def test_check_mysql_file_mode_exit_code(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check-mysql", "--ddl", str(FIXTURES / "mysql_schema.sql")]) == 1
    assert "functional-index" in capsys.readouterr().out


def test_check_mysql_json(capsys: pytest.CaptureFixture[str]) -> None:
    main(
        [
            "check-mysql",
            "--ddl",
            str(FIXTURES / "mysql_schema.sql"),
            "--format",
            "json",
            "--sql-mode",
            "ONLY_FULL_GROUP_BY",
        ]
    )
    out = capsys.readouterr().out
    assert '"code": "sql-mode"' in out


def test_pg_ddl_to_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "schema.sql"
    assert main(["pg-ddl", str(FIXTURES / "postgres_schema.sql"), "-o", str(out)]) == 0
    assert "CREATE TABLE `customers`" in out.read_text()
    assert "warning(s)" in capsys.readouterr().err


def test_pg_ddl_strict(capsys: pytest.CaptureFixture[str]) -> None:
    args = ["pg-ddl", str(FIXTURES / "postgres_vector.sql"), "--target", "10.11", "--strict"]
    assert main(args) == 1


def test_plan_mysql_large_uses_replication() -> None:
    text = runbook(PlanInput("mysql", 500, 30, "11.4", "shop"))
    assert "Strategy: **replication**" in text
    assert "--source-data=2" in text
    assert "Ask HiTechCloud support whether inbound replication" in text


def test_plan_small_postgres_dump_and_load() -> None:
    text = runbook(PlanInput("postgres", 2, 120, "11.8"))
    assert "Strategy: **dump-and-load**" in text
    assert "vdb-migrate pg-ddl schema.pg.sql --target 11.8" in text
    assert "MariaDB 11.8 LTS\n    (selectable in the order form and API" in text


def test_plan_cli(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["plan", "--source", "mysql", "--size-gb", "5"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Migration runbook: mysql -> vDB MariaDB 11.4")
    assert "https://hitechcloud.vn/en/vdb-mariadb/" in out
