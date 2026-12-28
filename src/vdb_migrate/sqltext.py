"""Small, dependency-free helpers for scanning SQL text.

These are not full SQL parsers: they understand quotes, comments and parentheses,
which is enough for schema dumps produced by mysqldump and pg_dump.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

_QUOTES = {"'", '"', "`"}
_DOLLAR = re.compile(r"\$[A-Za-z_]*\$")


def strip_comments(sql: str) -> str:
    """Remove ``--`` and ``/* */`` comments, keeping MySQL ``/*!NNNNN ... */`` bodies."""
    out: list[str] = []
    i, n = 0, len(sql)
    quote: str | None = None
    while i < n:
        ch = sql[i]
        if quote:
            out.append(ch)
            if ch == "\\" and quote == "'" and i + 1 < n:
                out.append(sql[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
        elif ch in _QUOTES:
            quote = ch
            out.append(ch)
            i += 1
        elif (sql.startswith("--", i) and (i + 2 >= n or sql[i + 2] in " \t\r\n")) or ch == "#":
            i = _line_end(sql, i)
        elif sql.startswith("/*!", i):
            end = sql.find("*/", i)
            body = sql[i + 3 : end if end >= 0 else n]
            out.append(body.lstrip("0123456789"))
            i = n if end < 0 else end + 2
        elif sql.startswith("/*", i):
            end = sql.find("*/", i)
            i = n if end < 0 else end + 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _line_end(sql: str, i: int) -> int:
    end = sql.find("\n", i)
    return len(sql) if end < 0 else end


def split_statements(sql: str) -> list[str]:
    """Split a script into statements on ``;`` outside quotes (comments removed)."""
    text = strip_comments(sql)
    parts: list[str] = []
    buf: list[str] = []
    for ch, depth, quoted in _walk(text):
        if ch == ";" and not quoted and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return [p.strip() for p in parts if p.strip()]


def split_top_level(text: str, sep: str = ",") -> list[str]:
    """Split on ``sep`` outside quotes and parentheses."""
    parts: list[str] = []
    buf: list[str] = []
    for ch, depth, quoted in _walk(text):
        if ch == sep and not quoted and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def outer_parens(text: str) -> tuple[str, str, str] | None:
    """Return (before, inside, after) for the first balanced ``( ... )`` group."""
    start = None
    for idx, (ch, depth, quoted) in enumerate(_walk(text)):
        if quoted:
            continue
        if ch == "(" and depth == 1 and start is None:
            start = idx
        elif ch == ")" and depth == 0 and start is not None:
            return text[:start], text[start + 1 : idx], text[idx + 1 :]
    return None


def _walk(text: str) -> Iterator[tuple[str, int, bool]]:
    """Yield (char, paren depth after char, inside-quotes) for each character.

    Understands '...', "...", `...` and PostgreSQL dollar quotes ($$...$$, $tag$...$tag$).
    """
    depth = 0
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in _QUOTES:
            end = _quote_end(text, i, ch)
            for j in range(i, end):
                yield text[j], depth, j != end - 1
            i = end
            continue
        if ch == "$":
            m = _DOLLAR.match(text, i)
            if m:
                tag = m.group(0)
                close = text.find(tag, m.end())
                end = n if close < 0 else close + len(tag)
                for j in range(i, end):
                    yield text[j], depth, True
                i = end
                continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        yield ch, depth, False
        i += 1


def _quote_end(text: str, i: int, quote: str) -> int:
    """Index just after the closing quote of the literal starting at ``i``."""
    j = i + 1
    while j < len(text):
        if text[j] == "\\" and quote == "'":
            j += 2
            continue
        if text[j] == quote:
            return j + 1
        j += 1
    return len(text)


def unquote_ident(name: str) -> str:
    """Strip schema qualifier and quoting from ``"public"."t"`` / ```db`.`t``` / ``t``."""
    last = split_top_level(name, ".")[-1] if name else name
    if len(last) >= 2 and last[0] == last[-1] and last[0] in {'"', "`"}:
        return last[1:-1]
    return last


def bq(name: str) -> str:
    """Backtick-quote an identifier for MariaDB."""
    return "`" + name.replace("`", "``") + "`"
