"""Repeatable SQLite query-shape experiment. All data stays in a scratch file."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import sqlite3
import statistics
import tempfile
import time

SCHEMA = """
CREATE TABLE quotes (
    id INTEGER PRIMARY KEY,
    tenant_id INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_s INTEGER NOT NULL,
    premium_cents INTEGER NOT NULL,
    response_json TEXT NOT NULL
);
"""
INDEX = """CREATE INDEX ix_grid ON quotes (
    tenant_id, status, created_s DESC, id DESC, premium_cents
)"""
FIELDS = "id, created_s, premium_cents"
BASE = """ FROM quotes WHERE tenant_id = :tenant AND status = :status"""
ORDER = " ORDER BY created_s DESC, id DESC LIMIT :size"
NARROW = "SELECT " + FIELDS + BASE + ORDER + " OFFSET :skip"
WIDE = "SELECT " + FIELDS + ", response_json" + BASE + ORDER + " OFFSET :skip"
SEEK = "SELECT " + FIELDS + BASE + " AND (created_s, id) < (:stamp, :last)" + ORDER
DETAIL = "SELECT response_json FROM quotes WHERE tenant_id=:tenant AND id=:id"


def seed(db, rows, width):
    # The busiest account has half the records. Sixteen events share a timestamp.
    db.executescript(SCHEMA)

    def records():
        filler = "x" * width
        for i in range(1, rows + 1):
            owner = 1 if i % 2 else 2 + (i // 2) % 7
            status = "declined" if i % 5 == 0 else "issued"
            body = f'{{"reference":"Q{i:08d}","detail":"{filler}"}}'
            yield i, owner, status, 1_700_000_000 + i // 16, 50000 + i % 7000, body

    with db:
        db.executemany("INSERT INTO quotes VALUES (?,?,?,?,?,?)", records())


def plan(db, query, args):
    return [r[3] for r in db.execute("EXPLAIN QUERY PLAN " + query, args)]


def payload(rows):
    return len(json.dumps(rows, separators=(",", ":")).encode("utf-8"))


def median_ms(samples):
    return round(statistics.median(samples) / 1_000_000, 4)


@dataclass(frozen=True)
class Reading:
    label: str
    fetch_ms: float
    json_bytes: int
    vm_steps_estimate: int
    plan: list[str]


def sample(db, label, query, args, repeats):
    expected = db.execute(query, args).fetchall()  # warm page cache
    times = []
    for _ in range(repeats):
        start = time.perf_counter_ns()
        batch = db.execute(query, args).fetchall()
        times.append(time.perf_counter_ns() - start)
        if batch != expected:
            raise AssertionError("Unstable page")
    # Count work on a separate execution so callbacks do not bias the timer.
    ticks = Counter()

    def progress():
        ticks["vm"] += 100
        return 0

    db.set_progress_handler(progress, 100)
    try:
        db.execute(query, args).fetchall()
    finally:
        db.set_progress_handler(None, 0)
    return Reading(label, median_ms(times), payload(expected), ticks["vm"],
                   plan(db, query, args)), [r[:3] for r in expected]


def experiment(db, rows=30000, width=1024, size=40, repeats=7):
    seed(db, rows, width)
    args = dict(tenant=1, status="issued", size=size, skip=0)
    count = db.execute("SELECT count(*)" + BASE, args).fetchone()[0]
    if count < size * 3:
        raise ValueError("Use enough rows for at least three full pages")
    skip = (count // size - 1) * size
    cursor = db.execute(NARROW, {**args, "size": 1, "skip": skip-1}).fetchone()
    args.update(skip=skip, last=cursor[0], stamp=cursor[1])
    readings = []

    def take(label, query):
        reading, page = sample(db, label, query, args, repeats)
        readings.append(reading)
        return page

    baseline = take("wide offset", WIDE)
    narrow = take("narrow offset", NARROW)
    before = db.execute("PRAGMA page_count").fetchone()[0]
    db.execute(INDEX)
    extra = db.execute("PRAGMA page_count").fetchone()[0] - before
    db.execute("ANALYZE")
    indexed = take("indexed offset", NARROW)
    seek = take("indexed seek", SEEK)
    if len(seek) != size or not (baseline == narrow == indexed == seek):
        raise AssertionError("Page content or order changed")
    detail = db.execute(DETAIL, {"tenant": args["tenant"], "id": seek[0][0]}).fetchone()
    return dict(sqlite=sqlite3.sqlite_version, rows=rows, page_size=size, skip=skip,
                width=width, repeats=repeats, matching=count, identical=True,
                extra_file_bytes=extra * db.execute("PRAGMA page_size").fetchone()[0],
                detail_bytes=len(detail[0].encode()), readings=[asdict(r) for r in readings])


def report(data):
    print(f"SQLite {data['sqlite']}   {data['matching']:,} matching rows   "
          f"skip {data['skip']:,}   take {data['page_size']}   {data['repeats']} runs")
    print(f"{'Query':18} {'median ms':>10} {'JSON bytes':>12} {'~VM steps':>12}")
    for r in data["readings"]:
        print(f"{r['label']:18} {r['fetch_ms']:>10.4f} {r['json_bytes']:>12,} "
              f"{r['vm_steps_estimate']:>12,}")
        for step in r["plan"]:
            print("   ", step)
    print(f"Same ordered page. Index file growth {data['extra_file_bytes']:,} bytes. "
          f"One detail {data['detail_bytes']:,} bytes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=30000)
    parser.add_argument("--width", type=int, default=1024, help="Filler bytes in each synthetic JSON")
    parser.add_argument("--size", type=int, default=40)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--json", action="store_true")
    p = parser.parse_args()
    if not (1 <= p.width <= 16384 and 1 <= p.rows <= 500000 and p.rows * p.width <= 500_000_000
            and 1 <= p.size <= 200 and 1 <= p.repeats <= 100 and p.rows >= p.size * 8):
        parser.error("Use 8×page size to 500k rows, 1–16384 bytes (≤500 MB total), "
                     "1–200 rows per page and 1–100 repeats")
    with tempfile.TemporaryDirectory() as work:
        con = sqlite3.connect(Path(work) / "lab.sqlite")
        try:
            result = experiment(con, p.rows, p.width, p.size, p.repeats)
            print(json.dumps(result, indent=2)) if p.json else report(result)
        finally:
            con.close()
