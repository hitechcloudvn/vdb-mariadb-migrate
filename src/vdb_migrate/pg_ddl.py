"""Translate PostgreSQL schema DDL (a pg_dump --schema-only subset) to MariaDB DDL."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .pg_types import map_type, parse_type
from .report import Finding, Severity
from .sqltext import bq, outer_parens, split_statements, split_top_level, unquote_ident

TARGETS = ("10.11", "11.4", "11.8")
INDEXABLE_TEXT = "VARCHAR(768)"  # 768 * 4 bytes = InnoDB's 3072-byte key limit
_KEYWORDS = {"NOT", "NULL", "DEFAULT", "PRIMARY", "UNIQUE", "REFERENCES", "CHECK",
             "CONSTRAINT", "GENERATED", "COLLATE"}  # fmt: skip
_IGNORED = re.compile(
    r"^(SET|SELECT\s+pg_catalog|CREATE\s+SEQUENCE|ALTER\s+SEQUENCE|COMMENT\s+ON|"
    r"CREATE\s+EXTENSION|CREATE\s+SCHEMA|GRANT|REVOKE|ALTER\s+\w+(\s+\w+)?\s+.*\s+OWNER\s+TO|"
    r"ALTER\s+DEFAULT\s+PRIVILEGES|SELECT\s+setval)\b",
    re.I | re.S,
)
_CAST = re.compile(
    r"::\s*\"?[A-Za-z_][\w.]*\"?"
    r"(?:\s+(?:varying|precision|with(?:out)?\s+time\s+zone))?"
    r"(?:\s*\(\d+(?:\s*,\s*\d+)?\))?(?:\[\])*",
    re.I,
)


@dataclass
class Column:
    name: str
    sql_type: str
    nullable: bool = True
    default: str | None = None
    auto_increment: bool = False
    generated: str | None = None


@dataclass
class ForeignKey:
    name: str
    table: str
    columns: list[str]
    ref_table: str
    ref_columns: list[str]
    actions: str = ""


@dataclass
class Table:
    name: str
    columns: dict[str, Column] = field(default_factory=dict)
    primary_key: list[str] = field(default_factory=list)
    uniques: list[tuple[str, list[str]]] = field(default_factory=list)
    checks: list[tuple[str, str]] = field(default_factory=list)
    keys: list[tuple[str, list[str]]] = field(default_factory=list)


@dataclass
class Index:
    name: str
    table: str
    columns: list[str]
    unique: bool = False
    vector_distance: str | None = None


class Translator:
    """Collect PostgreSQL DDL with :meth:`feed`, then :meth:`render` MariaDB DDL."""

    def __init__(self, target: str = "11.4", collation: str = "utf8mb4_uca1400_ai_ci") -> None:
        if target not in TARGETS:
            raise ValueError(f"target must be one of {TARGETS}")
        self.target = target
        self.collation = collation
        self.tables: dict[str, Table] = {}
        self.enums: dict[str, list[str]] = {}
        self.indexes: list[Index] = []
        self.fks: list[ForeignKey] = []
        self.findings: list[Finding] = []

    # ----------------------------------------------------------------- input
    def feed(self, sql: str) -> None:
        sql = "\n".join(ln for ln in sql.splitlines() if not ln.lstrip().startswith("\\"))
        for stmt in split_statements(sql):
            self._statement(" ".join(stmt.split()))

    def _statement(self, s: str) -> None:
        if _IGNORED.match(s):
            return
        handlers = (
            (r"CREATE\s+TYPE\s+(\S+)\s+AS\s+ENUM\s*\((.*)\)$", self._enum),
            (r"CREATE\s+(?:UNLOGGED\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?", self._create_table),
            (r"ALTER\s+TABLE\s+(?:ONLY\s+)?(?:IF\s+EXISTS\s+)?(\S+)\s+(.*)$", self._alter_table),
            (r"CREATE\s+(UNIQUE\s+)?INDEX\s+", self._create_index),
        )
        for pattern, handler in handlers:
            m = re.match(pattern, s, re.I)
            if m:
                handler(s, m)
                return
        self._warn(
            "skipped",
            " ".join(s.split()[:3]),
            "statement not translated (functions, triggers, views, policies need manual porting)",
        )

    def _enum(self, s: str, m: re.Match[str]) -> None:
        self.enums[unquote_ident(m.group(1)).lower()] = split_top_level(m.group(2))

    def _create_table(self, s: str, m: re.Match[str]) -> None:
        parts = outer_parens(s)
        if parts is None:
            self._warn("skipped", s[:40], "CREATE TABLE without column list")
            return
        before, body, after = parts
        name = unquote_ident(before.split()[-1])
        if re.search(r"\b(INHERITS|PARTITION\s+BY)\b", after, re.I):
            self._warn("partitioning", name, "INHERITS/PARTITION BY not translated")
        table = self.tables.setdefault(name, Table(name))
        for item in split_top_level(body):
            if re.match(r"(CONSTRAINT|PRIMARY|UNIQUE|FOREIGN|CHECK|EXCLUDE)\b", item, re.I):
                self._table_constraint(table, item)
            elif not re.match(r"LIKE\b", item, re.I):
                self._column(table, item)

    def _alter_table(self, s: str, m: re.Match[str]) -> None:
        table = self.tables.get(unquote_ident(m.group(1)))
        action = m.group(2)
        if table is None:
            self._warn("skipped", m.group(1), "ALTER TABLE for unknown table")
            return
        add = re.match(
            r"ADD\s+(CONSTRAINT\s+.*|PRIMARY\s+KEY.*|UNIQUE.*|FOREIGN\s+KEY.*)$", action, re.I
        )
        if add:
            self._table_constraint(table, add.group(1))
            return
        col = re.match(r"ALTER\s+(?:COLUMN\s+)?(\S+)\s+(.*)$", action, re.I)
        if col and unquote_ident(col.group(1)) in table.columns:
            column = table.columns[unquote_ident(col.group(1))]
            rest = col.group(2)
            if re.match(r"SET\s+DEFAULT\s+nextval\(", rest, re.I) or re.match(
                r"ADD\s+GENERATED\s+.*AS\s+IDENTITY", rest, re.I
            ):
                column.auto_increment = True
                column.default = None
                return
            if re.match(r"SET\s+DEFAULT\s+", rest, re.I):
                column.default = self._default(table.name, column, rest[len("SET DEFAULT ") :])
                return
        self._warn("skipped", table.name, f"ALTER TABLE action not translated: {action[:60]}")

    def _create_index(self, s: str, m: re.Match[str]) -> None:
        im = re.match(
            r"CREATE\s+(UNIQUE\s+)?INDEX\s+(?:CONCURRENTLY\s+)?(?:IF\s+NOT\s+EXISTS\s+)?(\S+)\s+"
            r"ON\s+(?:ONLY\s+)?(\S+)\s*(?:USING\s+(\w+)\s*)?(\(.*)$",
            s,
            re.I,
        )
        if not im:
            self._warn("skipped", s[:40], "index syntax not recognised")
            return
        unique, name, table, method = bool(im.group(1)), im.group(2), im.group(3), im.group(4)
        name, table = unquote_ident(name), unquote_ident(table)
        parts = outer_parens(im.group(5))
        if parts is None:
            return
        _, keys, tail = parts
        obj = f"{table}.{name}"
        method = (method or "btree").lower()
        if method in {"hnsw", "ivfflat"}:
            self._vector_index(obj, name, table, keys)
            return
        if method not in {"btree", "hash"}:
            self._warn(
                "index-method",
                obj,
                f"{method.upper()} index not translated",
                "Use FULLTEXT for text search or a generated column + index",
            )
            return
        if re.search(r"\bWHERE\b", tail, re.I):
            if unique:
                self._warn(
                    "partial-index",
                    obj,
                    "partial UNIQUE index skipped (would change semantics)",
                    "Enforce in the application or with a generated column",
                )
                return
            self._warn("partial-index", obj, "partial index created without its WHERE clause")
        if re.search(r"\bINCLUDE\b", tail, re.I):
            self._warn("index-include", obj, "INCLUDE columns dropped")
        columns = self._key_columns(obj, keys)
        if columns is not None:
            self.indexes.append(Index(name, table, columns, unique))

    def _vector_index(self, obj: str, name: str, table: str, keys: str) -> None:
        if self.target != "11.8":
            self._error("vector-index", obj, "vector index needs MariaDB 11.8 (--target 11.8)")
            return
        m = re.match(r'\s*("?[\w]+"?)\s*(\w+)?', keys)
        if not m:
            return
        column = unquote_ident(m.group(1))
        ops = (m.group(2) or "").lower()
        distance = "cosine" if "cosine" in ops else "euclidean"
        if "ip_ops" in ops:
            self._warn("vector-distance", obj, "inner-product index mapped to euclidean")
        tbl = self.tables.get(table)
        if tbl and column in tbl.columns and tbl.columns[column].nullable:
            tbl.columns[column].nullable = False
            self._warn(
                "vector-not-null",
                f"{table}.{column}",
                "VECTOR INDEX requires NOT NULL; column made NOT NULL",
            )
        self.indexes.append(Index(name, table, [bq(column)], vector_distance=distance))

    def _key_columns(self, obj: str, keys: str) -> list[str] | None:
        columns: list[str] = []
        for part in split_top_level(keys):
            m = re.match(
                r'("[^"]+"|\w+)(\s+\w+_ops)?(\s+(ASC|DESC))?(\s+NULLS\s+\w+)?$', part.strip(), re.I
            )
            if not m:
                self._warn(
                    "expression-index",
                    obj,
                    f"expression key part {part!r} skipped",
                    "Add a generated column for the expression and index it",
                )
                return None
            col = bq(unquote_ident(m.group(1)))
            columns.append(col + (" DESC" if (m.group(4) or "").upper() == "DESC" else ""))
        return columns

    # --------------------------------------------------------------- columns
    def _column(self, table: Table, item: str) -> None:
        m = re.match(r'("[^"]+"|[\w$]+)\s+(.*)$', item, re.S)
        if not m:
            self._warn("skipped", table.name, f"column not recognised: {item[:40]}")
            return
        name = unquote_ident(m.group(1))
        obj = f"{table.name}.{name}"
        pg_type, rest = parse_type(m.group(2))
        mapped = map_type(pg_type, self.target, self.enums)
        if mapped.warning:
            self._warn("type", obj, mapped.warning)
        if mapped.error:
            self._error("type", obj, mapped.error)
        column = Column(name, mapped.sql, auto_increment=mapped.auto_increment)
        if column.auto_increment:
            column.nullable = False
        table.columns[name] = column
        self._column_constraints(table, column, pg_type.is_array, rest)

    def _column_constraints(self, table: Table, col: Column, is_array: bool, rest: str) -> None:
        tokens = _tokens(rest)
        obj = f"{table.name}.{col.name}"
        i = 0
        while i < len(tokens):
            word = tokens[i].upper()
            nxt = tokens[i + 1].upper() if i + 1 < len(tokens) else ""
            if word == "NOT" and nxt == "NULL":
                col.nullable, i = False, i + 2
            elif word == "NULL":
                i += 1
            elif word == "DEFAULT":
                j = _until_keyword(tokens, i + 1)
                expr = " ".join(tokens[i + 1 : j])
                col.default = self._default(table.name, col, expr, is_array)
                i = j
            elif word == "PRIMARY":
                table.primary_key, i = [col.name], i + 2
            elif word == "UNIQUE":
                table.uniques.append((f"{table.name}_{col.name}_key", [col.name]))
                i += 1
            elif word == "REFERENCES":
                i = self._inline_fk(table, col, tokens, i + 1)
            elif word == "CHECK":
                self._add_check(table, f"{table.name}_{col.name}_check", tokens[i + 1])
                i += 2
            elif word == "CONSTRAINT":
                i += 2
            elif word == "GENERATED":
                i = self._generated(table, col, tokens, i)
            elif word == "COLLATE":
                self._warn("collation", obj, f"column collation {tokens[i + 1]} dropped")
                i += 2
            else:
                self._warn("column-option", obj, f"option {tokens[i]!r} ignored")
                i += 1

    def _generated(self, table: Table, col: Column, tokens: list[str], i: int) -> int:
        j = _until_keyword(tokens, i + 1)
        clause = " ".join(tokens[i:j])
        if re.search(r"AS\s+IDENTITY", clause, re.I):
            col.auto_increment, col.nullable = True, False
            return j
        m = re.search(r"AS\s*(\(.*\))\s*STORED", clause, re.I | re.S)
        if m:
            col.generated = _expr(m.group(1))
            self._warn(
                "generated-column",
                f"{table.name}.{col.name}",
                "generated column expression copied; review functions/operators",
            )
        return j

    def _inline_fk(self, table: Table, col: Column, tokens: list[str], i: int) -> int:
        target = tokens[i]
        ref_cols: list[str] = []
        parts = outer_parens(target)
        if parts:
            target, ref_cols = parts[0], [unquote_ident(c) for c in split_top_level(parts[1])]
        elif i + 1 < len(tokens) and tokens[i + 1].startswith("("):
            i += 1
            ref_cols = [unquote_ident(c) for c in split_top_level(tokens[i][1:-1])]
        j = _until_keyword(tokens, i + 1)
        actions = " ".join(tokens[i + 1 : j])
        self._add_fk(
            table,
            f"{table.name}_{col.name}_fkey",
            [col.name],
            unquote_ident(target.strip()),
            ref_cols or [col.name],
            actions,
        )
        return j

    def _default(self, table: str, col: Column, expr: str, is_array: bool = False) -> str | None:
        e = _expr(expr).strip()
        low = e.lower()
        obj = f"{table}.{col.name}"
        if low.startswith("nextval("):
            col.auto_increment, col.nullable = True, False
            return None
        if low in {
            "now()",
            "current_timestamp",
            "transaction_timestamp()",
            "statement_timestamp()",
            "localtimestamp",
            "clock_timestamp()",
        }:
            m = re.search(r"\((\d)\)", col.sql_type)
            return f"CURRENT_TIMESTAMP({m.group(1)})" if m else "CURRENT_TIMESTAMP"
        if low in {"current_date", "('now'::text)::date"}:
            return "(CURRENT_DATE)"
        if low in {"gen_random_uuid()", "uuid_generate_v4()"}:
            return "(UUID())"
        if is_array:
            if e in {"'{}'", "ARRAY[]"}:
                return "('[]')"
            self._warn("default", obj, f"array default {expr!r} dropped")
            return None
        if re.fullmatch(r"'(?:[^']|'')*'|-?\d+(\.\d+)?|true|false|null", e, re.I):
            if col.sql_type in {"JSON", "LONGTEXT", "LONGBLOB"} and e.startswith("'"):
                return f"({e})"
            return e.upper() if low in {"true", "false", "null"} else e
        self._warn("default", obj, f"default expression {expr!r} copied; review it")
        return f"({e})"

    # ----------------------------------------------------------- constraints
    def _table_constraint(self, table: Table, item: str) -> None:
        name = None
        m = re.match(r'CONSTRAINT\s+("[^"]+"|\S+)\s+(.*)$', item, re.I | re.S)
        if m:
            name, item = unquote_ident(m.group(1)), m.group(2)
        upper = item.upper()
        if upper.startswith("PRIMARY KEY"):
            table.primary_key = _cols(item)
        elif upper.startswith("UNIQUE"):
            table.uniques.append((name or f"{table.name}_key{len(table.uniques)}", _cols(item)))
        elif upper.startswith("FOREIGN KEY"):
            fm = re.match(
                r"FOREIGN\s+KEY\s*\((.*?)\)\s*REFERENCES\s+(\S+?)\s*\((.*?)\)\s*(.*)$",
                item,
                re.I | re.S,
            )
            if fm:
                self._add_fk(
                    table,
                    name or f"{table.name}_fkey{len(self.fks)}",
                    [unquote_ident(c) for c in split_top_level(fm.group(1))],
                    unquote_ident(fm.group(2)),
                    [unquote_ident(c) for c in split_top_level(fm.group(3))],
                    fm.group(4),
                )
        elif upper.startswith("CHECK"):
            self._add_check(
                table,
                name or f"{table.name}_check{len(table.checks)}",
                item[len("CHECK") :].strip(),
            )
        else:
            self._warn("constraint", table.name, f"constraint not translated: {item[:50]}")

    def _add_fk(
        self, table: Table, name: str, cols: list[str], ref: str, ref_cols: list[str], actions: str
    ) -> None:
        acts = re.findall(
            r"ON\s+(?:DELETE|UPDATE)\s+(?:SET\s+NULL|SET\s+DEFAULT|NO\s+ACTION|"
            r"CASCADE|RESTRICT)",
            actions,
            re.I,
        )
        if re.search(r"DEFERRABLE|MATCH\s+FULL", actions, re.I):
            self._warn("fk-option", f"{table.name}.{name}", "DEFERRABLE/MATCH FULL dropped")
        used = {fk.name for fk in self.fks}
        if name in used:
            name = f"{table.name}_{name}"[:64]
        self.fks.append(ForeignKey(name, table.name, cols, ref, ref_cols, " ".join(acts).upper()))

    def _add_check(self, table: Table, name: str, expr: str) -> None:
        e = _any_array_to_in(_expr(expr))
        if re.search(r"::|ARRAY\[|~|\bILIKE\b|\bSIMILAR\b", e, re.I):
            self._warn("check", f"{table.name}.{name}", f"CHECK {expr} not translated")
            return
        table.checks.append((name, e))

    # ----------------------------------------------------------------- output
    def render(self) -> str:
        self._fix_indexed_text()
        out = [
            f"-- Generated by vdb-migrate pg-ddl for MariaDB {self.target}. Review before use.",
            "SET NAMES utf8mb4;",
            "SET FOREIGN_KEY_CHECKS = 0;",
            "",
        ]
        for table in self.tables.values():
            out.append(self._render_table(table))
        for idx in self.indexes:
            out.append(self._render_index(idx))
        for fk in self.fks:
            out.append(
                f"ALTER TABLE {bq(fk.table)} ADD CONSTRAINT {bq(fk.name[:64])} FOREIGN KEY "
                f"({_join(fk.columns)}) REFERENCES {bq(fk.ref_table)} ({_join(fk.ref_columns)})"
                + (f" {fk.actions}" if fk.actions else "")
                + ";"
            )
        out += ["", "SET FOREIGN_KEY_CHECKS = 1;", ""]
        return "\n".join(out)

    def _render_table(self, table: Table) -> str:
        lines = [f"  {_render_column(c)}" for c in table.columns.values()]
        if table.primary_key:
            lines.append(f"  PRIMARY KEY ({_join(table.primary_key)})")
        for name, cols in table.uniques:
            lines.append(f"  UNIQUE KEY {bq(name[:64])} ({_join(cols)})")
        for name, cols in table.keys:
            lines.append(f"  KEY {bq(name[:64])} ({_join(cols)})")
        for name, expr in table.checks:
            lines.append(f"  CONSTRAINT {bq(name[:64])} CHECK {expr}")
        return (
            f"CREATE TABLE {bq(table.name)} (\n" + ",\n".join(lines) + "\n) ENGINE=InnoDB "
            f"DEFAULT CHARSET=utf8mb4 COLLATE={self.collation};\n"
        )

    @staticmethod
    def _render_index(idx: Index) -> str:
        if idx.vector_distance:
            return (
                f"CREATE VECTOR INDEX {bq(idx.name)} ON {bq(idx.table)} "
                f"({', '.join(idx.columns)}) DISTANCE={idx.vector_distance};"
            )
        kind = "UNIQUE INDEX" if idx.unique else "INDEX"
        return f"CREATE {kind} {bq(idx.name)} ON {bq(idx.table)} ({', '.join(idx.columns)});"

    def _fix_indexed_text(self) -> None:
        """LONGTEXT cannot be a key; shrink key columns to VARCHAR(768) and keep AI keyed."""
        keyed: set[tuple[str, str]] = set()
        for t in self.tables.values():
            keyed |= {(t.name, c) for c in t.primary_key}
            keyed |= {(t.name, c) for _, cols in t.uniques for c in cols}
        for idx in self.indexes:
            keyed |= {(idx.table, c.split()[0].strip("`")) for c in idx.columns}
        for fk in self.fks:
            keyed |= {(fk.table, c) for c in fk.columns}
            keyed |= {(fk.ref_table, c) for c in fk.ref_columns}
        for tname, cname in sorted(keyed):
            col = self.tables.get(tname, Table(tname)).columns.get(cname)
            if col and col.sql_type == "LONGTEXT":
                col.sql_type = INDEXABLE_TEXT
                self._warn(
                    "text-key", f"{tname}.{cname}", f"text column used in a key -> {INDEXABLE_TEXT}"
                )
        for t in self.tables.values():
            for col in t.columns.values():
                if col.auto_increment and not _leads_key(t, col.name):
                    t.keys.append((f"{t.name}_{col.name}_ai", [col.name]))
                    self._warn(
                        "auto-increment-key",
                        f"{t.name}.{col.name}",
                        "AUTO_INCREMENT column needs a key; KEY added",
                    )

    # ---------------------------------------------------------------- report
    def _warn(self, code: str, obj: str, msg: str, suggestion: str = "") -> None:
        self.findings.append(Finding(Severity.WARNING, code, obj, msg, suggestion))

    def _error(self, code: str, obj: str, msg: str, suggestion: str = "") -> None:
        self.findings.append(Finding(Severity.ERROR, code, obj, msg, suggestion))


def translate(sql: str, target: str = "11.4") -> tuple[str, list[Finding]]:
    """Translate a PostgreSQL schema script; return (MariaDB DDL, findings)."""
    tr = Translator(target)
    tr.feed(sql)
    return tr.render(), tr.findings


def _render_column(c: Column) -> str:
    parts = [bq(c.name), c.sql_type]
    if c.generated:
        return " ".join([*parts, f"AS {c.generated} STORED"])
    parts.append("NULL" if c.nullable else "NOT NULL")
    if c.default is not None:
        parts.append(f"DEFAULT {c.default}")
    if c.auto_increment:
        parts.append("AUTO_INCREMENT")
    return " ".join(parts)


def _leads_key(t: Table, col: str) -> bool:
    keys = [t.primary_key, *(c for _, c in t.uniques), *(c for _, c in t.keys)]
    return any(k and k[0] == col for k in keys)


def _tokens(text: str) -> list[str]:
    """Whitespace tokens, keeping parenthesised groups and quoted strings intact."""
    return [t for t in split_top_level(" ".join(text.split()), " ") if t]


def _until_keyword(tokens: list[str], i: int) -> int:
    while i < len(tokens) and tokens[i].upper() not in _KEYWORDS:
        i += 1
    return i


def _cols(item: str) -> list[str]:
    parts = outer_parens(item)
    return [unquote_ident(c) for c in split_top_level(parts[1])] if parts else []


def _join(cols: list[str]) -> str:
    return ", ".join(bq(c) for c in cols)


def _expr(expr: str) -> str:
    """Strip PostgreSQL casts and turn "quoted identifiers" into `quoted identifiers`."""
    out: list[str] = []
    in_str = False
    for ch in _CAST.sub("", expr):
        if ch == "'":
            in_str = not in_str
        out.append("`" if ch == '"' and not in_str else ch)
    return "".join(out)


def _any_array_to_in(expr: str) -> str:
    expr = re.sub(r"=\s*ANY\s*\(\s*\(\s*ARRAY\[(.*?)\]\s*\)\s*\)", r"IN (\1)", expr, flags=re.I)
    return re.sub(r"=\s*ANY\s*\(\s*ARRAY\[(.*?)\]\s*\)", r"IN (\1)", expr, flags=re.I)
