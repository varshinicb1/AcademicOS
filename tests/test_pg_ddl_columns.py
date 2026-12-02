"""Every table the stores create must translate to Postgres DDL that Postgres can parse.

A column named like a type (`text TEXT`) was rewritten to `TEXT COLLATE "C" TEXT` and the Postgres run failed
while the SQLite suite passed (HPC-1). This reads every operations and curriculum schema string and refuses a
translated statement with a type word where a column name belongs. No Postgres is needed."""
import re

from academicos.storage.pg_sqlite import translate


def _schemas():
    import importlib
    import pkgutil

    import academicos.curriculum as cur
    import academicos.operations as ops
    for pkg in (ops, cur):
        for m in pkgutil.iter_modules(pkg.__path__):
            mod = importlib.import_module(f"{pkg.__name__}.{m.name}")
            for name, value in vars(mod).items():
                if name.endswith("SCHEMA") and isinstance(value, str):
                    yield f"{mod.__name__}.{name}", value


def _statements(sql: str):
    return [s.strip() for s in sql.split(";\n") if s.strip().upper().startswith("CREATE TABLE")]


def test_no_translated_create_table_has_a_type_word_for_a_column_name():
    bad = []
    for where, sql in _schemas():
        for stmt in _statements(sql):
            out = translate(stmt + ";").sql
            if re.search(r'COLLATE\s+"C"\s+(TEXT|INTEGER|BIGINT|REAL|BOOLEAN)\b', out, re.I):
                bad.append(f"{where}: {stmt.splitlines()[0]}")
    assert not bad, bad
