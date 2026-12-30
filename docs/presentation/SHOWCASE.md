<p align="center"><img src="images/banner-en.png" alt="Migrate to MariaDB from MySQL or PostgreSQL"></p>

# Migrate to MariaDB from MySQL or PostgreSQL: showcase

**English** · [Tiếng Việt](SHOWCASE.vi.md) · [Back to README](../../README.md)

Check a MySQL schema, translate PostgreSQL DDL and print a runbook for moving to MariaDB.

Download: [PowerPoint](vdb-mariadb-migrate-en.pptx) · [PDF](vdb-mariadb-migrate-en.pdf)

## Find the problems before the migration night

| Before | With this project |
| --- | --- |
| The import stops at an unknown collation | check-mysql lists MySQL 8 collations and the MariaDB collation to use instead |
| PostgreSQL tables are rewritten by hand | pg-ddl translates tables, keys, sequences, enums and simple indexes |
| Cutover steps live in one person's head | plan prints dump, load, cutover, rollback and a checklist |

## Three commands

<img src="images/features-en.png" alt="MySQL checks; Vietnamese collation; PostgreSQL DDL; Migration runbook; Dump file or live server; Usable in CI">

## How a migration goes

<img src="images/flow-en.png" alt="Export the schema → Check or translate → Fix the schema → Plan → Move">

## Inside the tool

| Part | What it does |
| --- | --- |
| mysql_check.py, live.py | MySQL rules for dump files and live servers |
| pg_ddl.py, pg_types.py | PostgreSQL parser and type mapping |
| plan.py | Runbook generator |
| report.py | Text and JSON output |
| tests/ | Unit tests, and integration tests on real containers |

## Check your schema now

1. Export the schema only, no data
2. Run check-mysql or pg-ddl and read every ERROR line
3. Run plan with your data size and allowed downtime

```bash
pipx install \
  git+https://github.com/hitechcloudvn/vdb-mariadb-migrate

# MySQL: find incompatible schema items
vdb-migrate check-mysql --ddl schema.sql

# PostgreSQL: translate the schema
vdb-migrate pg-ddl schema.pg.sql --target 11.4 -o out.sql

# print a runbook for your size and downtime
vdb-migrate plan --source mysql --size-gb 120 \
  --downtime-min 30 --target 11.4 --schemas shop
```

## What you still do by hand

- **Data is not moved.** The tool checks, translates and plans. Dump and load are yours to run
- **Part of PostgreSQL only.** Functions, triggers, views, policies and GIN/GiST indexes are reported and skipped
- **Vectors need 11.8.** pgvector columns convert to VECTOR only with --target 11.8

## Deck preview

[<img src="images/deck-en.png" alt="Deck preview">](vdb-mariadb-migrate-en.pdf)
