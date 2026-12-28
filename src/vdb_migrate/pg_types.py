"""PostgreSQL -> MariaDB column type mapping."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

# Longest-first patterns for multi-word PostgreSQL types; group "p" is an optional precision.
_TYPE_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"timestamp\s*(?:\((?P<p>\d+)\))?\s+with\s+time\s+zone", "timestamptz"),
    (r"timestamp\s*(?:\((?P<p>\d+)\))?\s+without\s+time\s+zone", "timestamp"),
    (r"time\s*(?:\((?P<p>\d+)\))?\s+with\s+time\s+zone", "timetz"),
    (r"time\s*(?:\((?P<p>\d+)\))?\s+without\s+time\s+zone", "time"),
    (r"double\s+precision", "float8"),
    (r"character\s+varying", "varchar"),
    (r"bit\s+varying", "varbit"),
)

_ALIASES = {
    "int": "int4", "integer": "int4", "int2": "int2", "smallint": "int2", "int4": "int4",
    "int8": "int8", "bigint": "int8", "serial": "serial4", "serial4": "serial4",
    "bigserial": "serial8", "serial8": "serial8", "smallserial": "serial2",
    "serial2": "serial2", "real": "float4", "float4": "float4", "float8": "float8",
    "float": "float8", "decimal": "numeric", "numeric": "numeric", "bool": "boolean",
    "boolean": "boolean", "character": "char", "char": "char", "bpchar": "char",
    "varchar": "varchar", "text": "text", "citext": "text", "name": "varchar63",
    "timestamptz": "timestamptz", "timestamp": "timestamp", "date": "date",
    "time": "time", "timetz": "timetz", "interval": "interval", "json": "json",
    "jsonb": "jsonb", "uuid": "uuid", "bytea": "bytea", "inet": "inet", "cidr": "cidr",
    "macaddr": "macaddr", "macaddr8": "macaddr8", "money": "money", "tsvector": "tsvector",
    "xml": "xml", "bit": "bit", "varbit": "varbit", "oid": "int8", "vector": "vector",
}  # fmt: skip


@dataclass(frozen=True)
class PgType:
    base: str  # canonical PostgreSQL name (see _ALIASES values) or user type name
    args: tuple[int, ...]
    is_array: bool
    raw: str


@dataclass(frozen=True)
class Mapped:
    sql: str
    auto_increment: bool = False
    warning: str = ""
    error: str = ""


def parse_type(text: str) -> tuple[PgType, str]:
    """Parse the type at the start of ``text``; return (type, remaining text)."""
    s = text.strip()
    for pattern, base in _TYPE_PATTERNS:
        m = re.match(pattern, s, re.I)
        if m:
            p = m.groupdict().get("p")
            rest = s[m.end() :]
            args, rest = _args(rest)
            if p is not None:
                args = (int(p),)
            return _finish(base, args, rest, s)
    m = re.match(r'("[^"]+"|[\w.]+)', s)
    if not m:
        raise ValueError(f"cannot parse type in: {text!r}")
    name = m.group(1).strip('"').split(".")[-1].lower()
    args, rest = _args(s[m.end() :])
    return _finish(_ALIASES.get(name, name), args, rest, s)


def _args(rest: str) -> tuple[tuple[int, ...], str]:
    m = re.match(r"\s*\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\)", rest)
    if not m:
        return (), rest
    return tuple(int(g) for g in m.groups() if g is not None), rest[m.end() :]


def _finish(base: str, args: tuple[int, ...], rest: str, raw: str) -> tuple[PgType, str]:
    m = re.match(r"(\s*\[\s*\d*\s*\])+", rest)
    is_array = bool(m)
    if m:
        rest = rest[m.end() :]
    elif re.match(r"\s+ARRAY\b", rest, re.I):
        is_array, rest = True, re.sub(r"^\s+ARRAY(\s*\[\s*\d*\s*\])?", "", rest, flags=re.I)
    consumed = raw[: len(raw) - len(rest)].strip()
    return PgType(base, args, is_array, consumed), rest


def map_type(t: PgType, target: str, enums: dict[str, list[str]]) -> Mapped:
    """Map a parsed PostgreSQL type to a MariaDB column type."""
    if t.is_array:
        return Mapped("JSON", warning=f"array type {t.raw} stored as a JSON array")
    if t.base in enums:
        return Mapped("ENUM(" + ", ".join(enums[t.base]) + ")")
    return _SIMPLE.get(t.base, _complex)(t, target)


Mapper = Callable[[PgType, str], Mapped]


def _fixed(sql: str, warning: str = "") -> Mapper:
    return lambda t, target: Mapped(sql, warning=warning)


def _serial(sql: str) -> Mapper:
    return lambda t, target: Mapped(sql, auto_increment=True)


def _numeric(t: PgType, target: str) -> Mapped:
    if not t.args:
        return Mapped("DECIMAL(65,30)", warning="numeric without precision -> DECIMAL(65,30)")
    if t.args[0] > 65:
        return Mapped("DECIMAL(65,30)", warning=f"numeric{t.args} exceeds MariaDB DECIMAL(65)")
    return Mapped(f"DECIMAL({','.join(map(str, t.args))})")


def _varchar(t: PgType, target: str) -> Mapped:
    if not t.args:
        return Mapped("LONGTEXT")
    return Mapped(f"VARCHAR({t.args[0]})")


def _char(t: PgType, target: str) -> Mapped:
    n = t.args[0] if t.args else 1
    return Mapped(f"CHAR({n})" if n <= 255 else f"VARCHAR({n})")


def _precision(t: PgType) -> int:
    return min(t.args[0], 6) if t.args else 6


def _timestamp(t: PgType, target: str) -> Mapped:
    return Mapped(f"DATETIME({_precision(t)})")


def _timestamptz(t: PgType, target: str) -> Mapped:
    return Mapped(
        f"DATETIME({_precision(t)})",
        warning="timestamptz has no MariaDB equivalent; stored as DATETIME — keep values in UTC "
        "(SET time_zone = '+00:00' in the application session)",
    )


def _time(t: PgType, target: str) -> Mapped:
    warning = "time with time zone loses the offset" if t.base == "timetz" else ""
    return Mapped(f"TIME({_precision(t)})", warning=warning)


def _vector(t: PgType, target: str) -> Mapped:
    dims = t.args[0] if t.args else 0
    if target != "11.8":
        return Mapped(
            "JSON",
            error="pgvector vector needs MariaDB Vector (MariaDB 11.8); stored as JSON — "
            "re-run with --target 11.8",
        )
    if not dims:
        return Mapped("JSON", error="vector without dimensions cannot be mapped to VECTOR(n)")
    return Mapped(f"VECTOR({dims})")


def _complex(t: PgType, target: str) -> Mapped:
    return Mapped("LONGTEXT", error=f"unknown type {t.raw!r}; stored as LONGTEXT — review")


_SIMPLE: dict[str, Mapper] = {
    "int2": _fixed("SMALLINT"),
    "int4": _fixed("INT"),
    "int8": _fixed("BIGINT"),
    "serial2": _serial("SMALLINT"),
    "serial4": _serial("INT"),
    "serial8": _serial("BIGINT"),
    "float4": _fixed("FLOAT"),
    "float8": _fixed("DOUBLE"),
    "numeric": _numeric,
    "money": _fixed("DECIMAL(19,2)", "money -> DECIMAL(19,2); currency formatting is lost"),
    "boolean": _fixed("BOOLEAN"),
    "varchar": _varchar,
    "varchar63": _fixed("VARCHAR(63)"),
    "char": _char,
    "text": _fixed("LONGTEXT"),
    "timestamp": _timestamp,
    "timestamptz": _timestamptz,
    "date": _fixed("DATE"),
    "time": _time,
    "timetz": _time,
    "interval": _fixed("VARCHAR(64)", "interval stored as text; convert in the application"),
    "json": _fixed("JSON"),
    "jsonb": _fixed(
        "JSON", "jsonb -> JSON (text with JSON_VALID); GIN indexes are not carried over"
    ),
    "uuid": _fixed("UUID"),
    "bytea": _fixed("LONGBLOB"),
    "inet": _fixed("INET6", "inet -> INET6 (IPv4 stored as IPv4-mapped IPv6); netmask is lost"),
    "cidr": _fixed("VARCHAR(43)", "cidr stored as text"),
    "macaddr": _fixed("VARCHAR(17)"),
    "macaddr8": _fixed("VARCHAR(23)"),
    "tsvector": _fixed(
        "LONGTEXT", "tsvector stored as text; use a FULLTEXT index on the source columns"
    ),
    "xml": _fixed("LONGTEXT", "xml stored as LONGTEXT"),
    "bit": lambda t, target: Mapped(f"BIT({t.args[0] if t.args else 1})"),
    "varbit": _fixed("VARCHAR(64)", "bit varying stored as text"),
    "vector": _vector,
}
