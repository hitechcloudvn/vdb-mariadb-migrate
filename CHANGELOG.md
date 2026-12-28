# Changelog

All notable changes to this project are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed
- Runbook and README: MariaDB 11.8 LTS is selectable in the vDB order form and API.

## [0.1.0] - 2026-12-29

### Added
- `vdb-migrate check-mysql` (dump file or live MySQL) with collation, JSON, auth plugin,
  generated column, SRID, invisible column/index, functional index, JSON_TABLE,
  Group Replication, reserved word, engine and sql_mode checks; text and JSON output.
- `vdb-migrate pg-ddl`: PostgreSQL schema subset to MariaDB DDL (types, defaults, keys,
  enums, indexes, pgvector to MariaDB Vector on 11.8) with findings.
- `vdb-migrate plan`: migration runbook for vDB MariaDB.
- CI with integration tests on MariaDB 10.11, 11.4, 11.8 and MySQL 8.0.
