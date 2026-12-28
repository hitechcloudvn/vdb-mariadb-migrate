from vdb_migrate.sqltext import (
    bq,
    outer_parens,
    split_statements,
    split_top_level,
    strip_comments,
    unquote_ident,
)


def test_split_statements_respects_quotes_and_dollar_quotes() -> None:
    sql = "CREATE FUNCTION f() AS $$ BEGIN; END $$; SELECT 'a;b'; -- c;\nSELECT 2"
    assert split_statements(sql) == [
        "CREATE FUNCTION f() AS $$ BEGIN; END $$",
        "SELECT 'a;b'",
        "SELECT 2",
    ]


def test_versioned_comments_are_kept() -> None:
    assert strip_comments("a /*!80003 SRID 4326 */ b /* x */ c").split() == [
        "a", "SRID", "4326", "b", "c"
    ]  # fmt: skip


def test_split_top_level() -> None:
    assert split_top_level("a numeric(10,2), b text DEFAULT 'x,y', CHECK (a IN (1,2))") == [
        "a numeric(10,2)",
        "b text DEFAULT 'x,y'",
        "CHECK (a IN (1,2))",
    ]


def test_outer_parens() -> None:
    assert outer_parens("T (a int, b char(2)) X") == ("T ", "a int, b char(2)", " X")
    assert outer_parens("no parens") is None


def test_identifiers() -> None:
    assert unquote_ident('public."Order"') == "Order"
    assert unquote_ident("`db`.`t`") == "t"
    assert bq("we`ird") == "`we``ird`"
