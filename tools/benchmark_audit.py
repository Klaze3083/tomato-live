"""Read-only production evidence for a simulator run at a unique pickup point."""

import argparse
import json
import os
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg.rows import dict_row


def number(value):
    if isinstance(value, Decimal):
        return int(value) if value == int(value) else float(value)
    raise TypeError(type(value).__name__)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--center", type=float, nargs=2, required=True, metavar=("LAT", "LNG"))
    parser.add_argument("--orders", type=int, required=True)
    args = parser.parse_args()
    lat, lng = args.center
    sql = (Path(__file__).resolve().parents[1] / "sql/benchmark.sql").read_text()
    try:
        with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=10,
                             prepare_threshold=None, row_factory=dict_row) as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            report = conn.execute(sql, (lng, lat)).fetchone()
    except psycopg.Error as error:
        raise SystemExit(f"Audit failed ({type(error).__name__}). Check connectivity and schema.") from None
    print(json.dumps(report, default=number, indent=2))
    complete = ("orders", "paid", "ready", "offered", "accepted", "delivered")
    violations = ("multiple_accepts", "slot_overlaps", "order_overlaps", "live", "overdue_jobs")
    if any(report[k] != args.orders for k in complete) or any(report[k] for k in violations):
        raise SystemExit("Incomplete run or audit violation. Inspect the counts above.")


if __name__ == "__main__":
    main()
