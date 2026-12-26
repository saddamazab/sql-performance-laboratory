# Why is the last page slow?

[![Build and test](https://github.com/saddamazab/sql-performance-laboratory/actions/workflows/ci.yml/badge.svg)](https://github.com/saddamazab/sql-performance-laboratory/actions/workflows/ci.yml)

A support agent needs 40 quote summaries. The grid also fetches the full provider response for every row, even though that field is visible only after opening a quote. How much can the application fix before adding an index?

This is a reproducible experiment on synthetic data. A Python standard-library harness measures SQLite, and a separate [SQL Server batch](sqlserver.sql) lets you inspect the equivalent plans in SSMS.

## Run the experiment

```sh
python lab.py
python lab.py --rows 12000 --width 4096 --size 40 --repeats 7 --json
python -m unittest -v
```

Use Python 3.12 or later. The file-backed database lives in a temporary directory for one run. Each run seeds its own dataset. The default workload needs roughly 50 MB of free temporary space. For a container run, use `docker build -t grid-lab .` followed by `docker run --rm grid-lab --rows 5000`.

## What changes at each step?

```mermaid
flowchart TD
  A[Wide query with offset] -->|Defer response JSON| B[Summary columns only]
  B -->|Add covering index| C[Ordered index with offset]
  C -->|Use previous row as cursor| D[Ordered range scan]
  D --> E{Same ordered IDs and values?}
  E -->|Yes| F[Compare work and bytes]
  E -->|No| G[Fail the experiment]
```

One local run with Python 3.12.16 and SQLite 3.55.0 used 30,000 records, 1,024 filler bytes per document and 12,000 matching rows. The page starts after 11,960 matches. Each timestamp is shared by multiple records.

| Query | Median fetch, ms | JSON bytes | Approx. VM steps |
| --- | ---: | ---: | ---: |
| Wide offset | 1180.4412 | 43,757 | 240,200 |
| Narrow offset | 107.0365 | 877 | 228,200 |
| Indexed offset | 1.0206 | 877 | 36,300 |
| Indexed seek | 0.0459 | 877 | 600 |

These are measurements of this one scratch database. Timings vary by machine, cache, temp storage and SQLite version. Run all four on your own machine and compare the plans. The code checks equality of the page even when timing results are noisy.

- **Projection** removes 42,880 bytes from one serialized page. It can also reduce the size of rows held in a sort. Opening one detail fetches its JSON by ID and tenant.
- **Index** puts tenant and status first for equality filters, then timestamp and ID for a stable sort. Including the premium lets a summary read stay inside the index. This increased file size by 847,872 bytes in the sample run. Maintaining it adds write work.
- **Cursor** uses the timestamp and ID from the preceding page. Starting at a known boundary avoids traversing earlier matches. Keep offset for random page jumps, or build a separate bookmark system.

## What the numbers mean

[lab.py](lab.py) warms each query once, then times execution through fetching all rows seven times. JSON encoding, the one-time cursor lookup, seeding, creating the index and network time are excluded. Compact JSON array size is measured separately. An independent execution counts SQLite progress callbacks in increments of 100 instructions. VM steps are an estimate, not disk reads.

Try changing `--width` first, then `--size`. A larger response should mostly affect the wide query's byte count. Check which plans build a temporary sort and which use a covering index. To see why ordering by timestamp alone fails, inspect the tied-row and concurrent-insert tests in [test_lab.py](test_lab.py). The cursor does not freeze a snapshot if sort keys can be edited.

## Repeat in SQL Server

In a fresh SQL Server 2019+ session, enable **Include Actual Execution Plan**, then run [sqlserver.sql](sqlserver.sql) as one batch. It creates and removes a session-local temporary table. Compare logical reads, rows read versus returned, sort memory and spills. SQL Server uses an included column for the premium and a two-part predicate for the cursor. Its optimizer can choose different plans. SQLite results above do not predict SQL Server timings. The automated suite covers SQLite only.
