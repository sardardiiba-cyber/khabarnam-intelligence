#!/usr/bin/env python3
"""Idempotently initialize/upgrade the Khabarnam Intelligence D1 database."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from collector import d1_query, query_rows  # noqa: E402


def statements(path: Path):
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("--"):
            continue
        lines.append(line)
    return [part.strip() for part in "\n".join(lines).split(";") if part.strip()]


def apply_file(path: Path):
    applied = 0
    for sql in statements(path):
        upper = sql.upper()
        if upper.startswith("PRAGMA FOREIGN_KEYS"):
            continue
        # Make additive column migrations safe when the base schema or a prior
        # manual deployment already created the column.
        import re
        alter = re.match(
            r"ALTER\s+TABLE\s+([A-Za-z_][A-Za-z0-9_]*)\s+ADD\s+COLUMN\s+([A-Za-z_][A-Za-z0-9_]*)",
            sql, re.IGNORECASE,
        )
        if alter:
            table, column = alter.groups()
            columns = {row["name"] for row in query_rows(f"SELECT name FROM pragma_table_info('{table}')")}
            if column in columns:
                print(f"SKIP existing column {table}.{column} ({path.name})")
                continue
        d1_query(sql)
        applied += 1
    print(f"Applied {applied} statements from {path.relative_to(ROOT)}")


def main():
    required = ("CF_ACCOUNT_ID", "CF_D1_DATABASE_ID", "CF_D1_API_TOKEN")
    missing = [key for key in required if not os.environ.get(key)]
    if missing:
        print("Missing environment variables: " + ", ".join(missing), file=sys.stderr)
        return 2

    try:
        apply_file(ROOT / "schema" / "d1.sql")
        for path in sorted((ROOT / "migrations").glob("*.sql")):
            apply_file(path)
    except RuntimeError as exc:
        # Cloudflare blocks D1 row reads after the free daily quota is exhausted.
        # The Worker can still be deployed when its code is schema-compatible;
        # the next manual/deploy run will apply pending additive indexes after reset.
        if "exceeded D1's free tier daily row read limit" in str(exc):
            print("WARNING: D1 daily read quota is exhausted; schema migration deferred until the quota resets.")
            return 0
        raise
    print("D1 schema and migrations are up to date.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
