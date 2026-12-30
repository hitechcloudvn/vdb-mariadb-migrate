<p align="center"><img src="docs/presentation/images/banner-en.png" alt="Migrate to MariaDB from MySQL or PostgreSQL: Check a MySQL schema, translate PostgreSQL DDL and print a runbook for moving to MariaDB"></p>

# Migrate to MariaDB from MySQL or PostgreSQL

**English** · [Tiếng Việt](README.vi.md)

A command line tool for developers and administrators who plan to move a database to MariaDB, in particular to HiTechCloud vDB MariaDB (11.8, 11.4 or 10.11 LTS). `vdb-migrate` reads a schema, lists what will not work with a suggested fix, and prints the steps for the move. It does not copy your data: you run the dump and load yourself. Python 3.10 or later.

> Independent project by HiTechCloud. Not an official product of, and not endorsed by, the MariaDB Foundation or MariaDB plc. MariaDB is a trademark of MariaDB plc / MariaDB Foundation.

**Showcase**: [features, flow, components](docs/presentation/SHOWCASE.md) · **Overview deck**: [PowerPoint](docs/presentation/vdb-mariadb-migrate-en.pptx), [PDF](docs/presentation/vdb-mariadb-migrate-en.pdf)

<p align="center"><img src="docs/presentation/images/features-en.png" alt="Three commands: MySQL checks; Vietnamese collation; PostgreSQL DDL; Migration runbook; Dump file or live server; Usable in CI"></p>

## How it works

<p align="center"><img src="docs/presentation/images/flow-en.png" alt="Export the schema → Check or translate → Fix the schema → Plan → Move"></p>

## Commands

| Command | What it does |
|---|---|
| `check-mysql` | Scans a MySQL schema (dump file or live server) for MariaDB compatibility issues |
| `pg-ddl` | Translates PostgreSQL DDL (`pg_dump --schema-only`) into MariaDB DDL, with warnings |
| `plan` | Prints a step-by-step migration runbook (dump options, cutover, rollback, checklist) |

## Install

```sh
pipx install git+https://github.com/hitechcloudvn/vdb-mariadb-migrate
# or download the wheel from the GitHub Releases page: pip install vdb_mariadb_migrate-0.1.0-py3-none-any.whl
```

## Quick start

### MySQL → MariaDB

```sh
# from a dump file
mysqldump --no-data --routines --triggers --events --set-gtid-purged=OFF -h <source-host> -u <user> -p --databases shop > schema.sql
vdb-migrate check-mysql --ddl schema.sql

# or directly from the server (credentials from environment variables, never arguments)
export MYSQL_HOST=<source-host> MYSQL_USER=<user> MYSQL_SSL_CA=ca.pem
read -rs MYSQL_PASSWORD && export MYSQL_PASSWORD
vdb-migrate check-mysql --live --schema shop
```

Example output:

```text
ERROR   collation-0900         customers: Collation utf8mb4_vi_0900_ai_ci does not exist in MariaDB
        -> Use utf8mb4_uca1400_vietnamese_ai_ci
ERROR   functional-index       customers.idx_email_lower: Functional key parts ((expr)) are MySQL 8 syntax; MariaDB does not support them
        -> Add a generated column for the expression and index that column
WARNING sql-mode               @@sql_mode: Source uses ONLY_FULL_GROUP_BY, NO_ZERO_IN_DATE, NO_ZERO_DATE; MariaDB does not enable them by default
```

The exit code is `1` when there are errors (useful in CI). `--format json` for tooling.

What is checked:

* `utf8mb4_0900_*` collations → suggested `utf8mb4_uca1400_*` equivalents (incl. Vietnamese)
* `JSON` columns (LONGTEXT alias in MariaDB) and `->` / `->>` operators (not in MariaDB)
* `caching_sha2_password` / `sha256_password` accounts (live: `mysql.user`; file: `CREATE USER`)
* generated columns with `NOT NULL`, `SRID` attributes, invisible columns and indexes
* functional index key parts `((expr))`, `JSON_TABLE` differences, Group Replication
* MariaDB-only reserved words used as identifiers, non-InnoDB engines, `ENCRYPTION='Y'`
* `sql_mode` (`ONLY_FULL_GROUP_BY`, `NO_ZERO_DATE`, ... are MySQL 8 defaults)

### PostgreSQL → MariaDB

```sh
pg_dump --schema-only --no-owner --no-privileges -h <source-host> -U <user> -d app -f schema.pg.sql
vdb-migrate pg-ddl schema.pg.sql --target 11.4 -o schema.mariadb.sql
```

Supported subset: `CREATE TABLE` (columns, defaults, `NOT NULL`, inline and table
constraints), `ALTER TABLE ... ADD CONSTRAINT` (PK/UNIQUE/FK/CHECK), sequences behind
`serial`/`nextval`/identity columns → `AUTO_INCREMENT`, `CREATE [UNIQUE] INDEX`,
`CREATE TYPE ... AS ENUM` → `ENUM(...)`, pgvector `vector(n)` + HNSW/IVFFlat index →
`VECTOR(n)` + `VECTOR INDEX` (with `--target 11.8`).

| PostgreSQL | MariaDB |
|---|---|
| `serial` / `bigserial` / identity | `INT` / `BIGINT ... AUTO_INCREMENT` |
| `text`, `varchar` (no length) | `LONGTEXT` (`VARCHAR(768)` when used in a key) |
| `jsonb`, `json` | `JSON` |
| `uuid` | `UUID` (native type, MariaDB 10.7+) |
| `boolean` | `BOOLEAN` |
| `timestamptz` / `timestamp` | `DATETIME(6)` (store UTC) |
| `bytea` | `LONGBLOB` |
| `inet` | `INET6` |
| arrays (`text[]`) | `JSON` (reported) |
| `vector(n)` (pgvector) | `VECTOR(n)` on 11.8; error on 10.11/11.4 |

Functions, triggers, views, policies, GIN/GiST indexes, expression and partial unique
indexes are reported and skipped; port them by hand. Warnings go to stderr; with
`--strict` the command exits `1` on errors.

### Runbook

```sh
vdb-migrate plan --source mysql --size-gb 120 --downtime-min 30 --target 11.4 --schemas shop
```

Prints Markdown: which vDB order options to pick, compatibility checks, schema + data
steps (`mysqldump --single-transaction --source-data=2`, or CSV export for PostgreSQL),
the cutover (dump-and-load, or replication-based catch-up when the downtime budget is
shorter than the load: ask support whether inbound replication can be configured on
your service), verification, rollback and a checklist.

## vDB MariaDB notes

* Order and connection details: customer portal https://my.hitechcloud.vn; prices on the
  [product page](https://hitechcloud.vn/en/vdb-mariadb/).
* vDB MariaDB offers 11.8 LTS, 11.4 LTS and 10.11 LTS; MariaDB Vector needs 11.8.
  11.8 LTS is selectable in the order form and API.
* Always connect with TLS and the CA certificate from the portal.

## Development

[![CI](https://github.com/hitechcloudvn/vdb-mariadb-migrate/actions/workflows/ci.yml/badge.svg)](https://github.com/hitechcloudvn/vdb-mariadb-migrate/actions/workflows/ci.yml)

```sh
pip install -e '.[dev]'
ruff check . && ruff format --check . && mypy && pytest
```

CI also runs integration tests: the generated PostgreSQL translation is applied to
MariaDB **10.11, 11.4 and 11.8** containers (FK, CHECK, UNIQUE, defaults, vector search on
11.8) and `check-mysql --live` scans a real **MySQL 8.0** container.

## License

Apache-2.0, see [LICENSE](LICENSE).

## Project documents

[License](LICENSE) · [Notices](NOTICE) · [Security policy](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Support](SUPPORT.md) · [Changelog](CHANGELOG.md)
