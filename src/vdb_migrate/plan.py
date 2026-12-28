"""Print a step-by-step migration runbook to HiTechCloud vDB MariaDB."""

from __future__ import annotations

from dataclasses import dataclass

PRODUCT_PAGE = "https://hitechcloud.vn/en/vdb-mariadb/"
PORTAL = "https://my.hitechcloud.vn"


@dataclass(frozen=True)
class PlanInput:
    source: str  # "mysql" | "postgres" | "mariadb"
    size_gb: float
    max_downtime_min: int
    target: str = "11.4"
    schemas: str = "app"


def runbook(p: PlanInput) -> str:
    """Return the runbook as Markdown."""
    sections = [
        _header(p),
        _order(p),
        _prepare(p),
        _schema(p),
        _data(p),
        _cutover(p),
        _rollback(p),
    ]
    return "\n".join(sections).rstrip() + "\n"


def _strategy(p: PlanInput) -> str:
    if p.source == "postgres":
        return "dump-and-load"
    hours = _load_hours(p.size_gb)
    return "replication" if hours * 60 > p.max_downtime_min else "dump-and-load"


def _load_hours(size_gb: float) -> float:
    """Very rough logical load estimate: ~20 GB/hour over the network, plus index builds."""
    return max(size_gb / 20.0, 0.1)


def _header(p: PlanInput) -> str:
    return (
        f"# Migration runbook: {p.source} -> vDB MariaDB {p.target}\n\n"
        f"* Data size: ~{p.size_gb:g} GB; downtime budget: {p.max_downtime_min} min\n"
        f"* Strategy: **{_strategy(p)}** (estimated logical load "
        f"~{_load_hours(p.size_gb):.1f} h — measure with a rehearsal)\n"
        f"* Schemas: `{p.schemas}`\n\n"
        "Placeholders: `<source-host>`, `<your-vdb-host>` (from the customer portal), "
        "`<admin-user>`. Never put passwords on the command line — use option files "
        "(`--defaults-extra-file`) or prompts.\n"
    )


def _order(p: PlanInput) -> str:
    target_note = (
        "  * MariaDB 11.8 LTS: choose it in the customer portal or ask support (the API/"
        "Terraform order form currently lists 11.4 and 10.11 only).\n"
        if p.target == "11.8"
        else f"  * `db_engine_version`: MariaDB {p.target} LTS\n"
    )
    return (
        "\n## 1. Order the target\n\n"
        f"Order vDB MariaDB in {PORTAL} (or with "
        "https://github.com/hitechcloudvn/vdb-mariadb-terraform). Prices: see the product "
        f"page {PRODUCT_PAGE}.\n\n"
        "* Plan: RAM should hold the hot working set; storage >= 2x the dump size "
        "during the import (`extra_storage_gb`).\n"
        f"{target_note}"
        "  * `high_availability`: primary + replica for production.\n"
        "  * `backup_retention`: 14 or 30 days during the migration month.\n"
        "  * `allow_ips`: the migration host and application servers only; "
        "`private_network` (VPC) if they run in HiTechCloud.\n"
        "  * `db_name`: the first schema to create.\n"
    )


def _prepare(p: PlanInput) -> str:
    check = {
        "mysql": "vdb-migrate check-mysql --live --schema " + p.schemas.split(",")[0],
        "postgres": "pg_dump --schema-only --no-owner --no-privileges -h <source-host> "
        "-U <admin-user> -d <db> -f schema.pg.sql",
        "mariadb": "mariadb --version   # same engine: check versions only",
    }[p.source]
    return (
        "\n## 2. Prepare (days before)\n\n"
        f"1. Assess compatibility:\n\n   ```sh\n   {check}\n   ```\n"
        "2. Fix every ERROR finding in the source repository (collations, functional "
        "indexes, auth plugins) or in the translated DDL.\n"
        "3. Create application accounts on vDB with least privilege, `REQUIRE SSL`, and "
        "the CA certificate from the portal.\n"
        "4. Rehearse the whole runbook on a copy and record timings.\n"
    )


def _schema(p: PlanInput) -> str:
    if p.source == "postgres":
        body = (
            "```sh\n"
            f"vdb-migrate pg-ddl schema.pg.sql --target {p.target} -o schema.mariadb.sql\n"
            "mariadb --host=<your-vdb-host> --user=<admin-user> -p --ssl-ca=vdb-ca.pem "
            "--ssl-verify-server-cert <db> < schema.mariadb.sql\n```\n"
            "Review every warning: types (timestamptz, arrays, jsonb), skipped indexes, "
            "functions/triggers/views to port by hand.\n"
        )
    else:
        body = (
            "```sh\n"
            "mysqldump --no-data --routines --triggers --events --set-gtid-purged=OFF "
            f"-h <source-host> -u <admin-user> -p --databases {p.schemas} > schema.sql\n"
            "vdb-migrate check-mysql --ddl schema.sql\n```\n"
            "Fix collations (`utf8mb4_0900_*` -> `utf8mb4_uca1400_*`) before loading.\n"
        )
    return "\n## 3. Schema\n\n" + body


def _data(p: PlanInput) -> str:
    if p.source == "postgres":
        body = (
            "Export each table as CSV and load it (tables in FK order or with "
            "`SET FOREIGN_KEY_CHECKS=0`):\n\n```sh\n"
            "psql -h <source-host> -U <admin-user> -d <db> -c "
            "\"\\copy public.customers TO 'customers.csv' WITH (FORMAT csv)\"\n"
            "mariadb --host=<your-vdb-host> --user=<admin-user> -p --ssl-ca=vdb-ca.pem "
            "--local-infile=1 <db> -e \"LOAD DATA LOCAL INFILE 'customers.csv' INTO TABLE "
            "customers FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '\\\"'\"\n```\n"
            "Convert booleans (`t`/`f` -> 1/0), arrays (to JSON) and timestamptz (to UTC) "
            "during export, e.g. with a `SELECT` instead of the table name in `\\copy`.\n"
        )
    else:
        body = (
            "```sh\n"
            "mysqldump --single-transaction --quick --routines --triggers --events "
            "--hex-blob --set-gtid-purged=OFF --source-data=2 "
            "--default-character-set=utf8mb4 "
            f"-h <source-host> -u <admin-user> -p --databases {p.schemas} | gzip > data.sql.gz\n"
            "gunzip -c data.sql.gz | mariadb --host=<your-vdb-host> --user=<admin-user> -p "
            "--ssl-ca=vdb-ca.pem --ssl-verify-server-cert\n```\n"
            "`--source-data=2` (MySQL 8.0.26+; `--master-data=2` before) records the binlog "
            "position used for catch-up replication. Apply the same collation fixes "
            "to the data dump (`sed 's/utf8mb4_0900_ai_ci/utf8mb4_uca1400_ai_ci/g'`).\n"
        )
    return "\n## 4. Initial data load\n\n" + body


def _cutover(p: PlanInput) -> str:
    if _strategy(p) == "replication":
        body = (
            "Downtime budget is shorter than the load time, so keep vDB in sync before the "
            "switch:\n\n"
            "1. Load the dump taken with `--source-data=2` (above).\n"
            "2. Ask HiTechCloud support whether inbound replication from your source can be "
            "configured on your service (it needs replication privileges on the managed "
            "server). If yes: replicate from the recorded binlog file/position over TLS, "
            "with `binlog_format=ROW` on the source; MariaDB can replicate from MySQL 8 "
            "only for features both support.\n"
            "3. Watch `Seconds_Behind_Master` until it stays at 0.\n"
            "4. Cutover: make the source read-only (`SET GLOBAL read_only=ON`), wait for 0 "
            "lag, compare row counts / checksums, stop replication, switch the "
            "application DSN to `<your-vdb-host>` with TLS.\n"
            "5. If inbound replication is not possible, plan a maintenance window that fits "
            "the rehearsed load time (or reduce it with parallel dump/load tools).\n"
        )
    else:
        body = (
            "1. Announce the maintenance window.\n"
            "2. Stop writes (application maintenance mode; `SET GLOBAL read_only=ON` on "
            "MySQL/MariaDB sources).\n"
            "3. Take the final dump and load it (step 4).\n"
            "4. Verify: row counts per table, `CHECKSUM TABLE` on critical tables (same "
            "engine) or application smoke tests.\n"
            "5. Switch the application DSN to `<your-vdb-host>` with TLS and re-enable writes.\n"
        )
    return "\n## 5. Cutover\n\n" + body


def _rollback(p: PlanInput) -> str:
    return (
        "\n## 6. Rollback and after\n\n"
        "* Keep the source read-only but running until the new system has run cleanly "
        "for an agreed period; rollback = point the DSN back to the source.\n"
        "* Writes made on vDB after cutover are not on the source: decide in advance how "
        "they would be exported back (logical dump of changed tables).\n"
        "* After go-live: check slow queries, `EXPLAIN` critical paths (11.x optimizer "
        "differs from MySQL 8), confirm managed backups and retention in the portal, "
        "and do a restore drill.\n\n"
        "### Checklist\n\n"
        "- [ ] compatibility findings fixed\n- [ ] rehearsal done, timings recorded\n"
        "- [ ] accounts with least privilege + TLS\n- [ ] allow list / VPC configured\n"
        "- [ ] final verification (counts, checksums, smoke tests)\n"
        "- [ ] DSN switched, source kept read-only\n- [ ] backups confirmed on vDB\n"
    )
