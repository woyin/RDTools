# Core project-management performance baseline

Run date: 2026-10-01. This is an engineering baseline, not a measurement of an actual team deployment or a 50,000-item stress run. Raw results are in [JSON](2026-10-01-core-performance.json).

## Environment and workload

- Host: macOS 27.0.1, Apple Silicon arm64, 10 logical CPUs, 24 GiB RAM.
- Database: PostgreSQL 17.10 in the local test container.
- Synthetic data: 5 projects, 5,000 WorkItems, 20 sprints and 5,000 time logs. Each project has 1,000 items; the measured project has 500 active sprint cards, 100 planned cards and 400 backlog cards.
- Concurrency: 1. Each operation has one first-hit sample and 20 warm samples. First-hit is not a forced cold database cache. Warm samples expire ORM state and use PostgreSQL's normal caches.
- Measurement calls the FastAPI handlers directly, includes response model construction/serialization and SQL query counts, and excludes HTTP network and browser rendering. Seed and rank writes run in one transaction and are rolled back.
- Team size and expected one-year data volume were not provided, so they remain unknown. The 5,000-item dataset is the planned engineering test tier only.

## Results

| Operation | Rows returned | First hit ms | Warm P50 ms | Warm P95 ms | Queries (median / max) | P95 target | Result |
|---|---:|---:|---:|---:|---:|---:|---|
| RQL search | 25 | 19.20 | 8.21 | 10.97 | 8 / 8 | <500 ms | Pass |
| Active sprint board | 500 | 50.33 | 45.22 | 56.63 | 15 / 15 | <800 ms | Pass |
| Backlog | 400 | 33.89 | 42.23 | 81.53 | 12 / 12 | <800 ms | Pass |
| WorkItem detail | 1 | 10.91 | 7.36 | 10.34 | 8 / 8 | <300 ms | Pass |
| Rank placement | 1 | 41.03 | 22.79 | 28.86 | 23 / 23 | <150 ms | Pass |
| People workload | 1 report | 71.34 | 60.19 | 115.40 | 19 / 19 | <800 ms | Pass |
| Management report | 1 report | 136.86 | 117.13 | 168.61 | 32 / 32 | <800 ms | Pass |

All seven measured P95 values met the initial engineering targets. No optimization was required for this run. These numbers are local single-concurrency handler measurements; they do not establish production capacity, multi-user behavior, browser latency or performance at 50,000 WorkItems. Re-run with a representative environment and the team's expected one-year data volume before pilot acceptance.

## Reproduction

Use a dedicated disposable PostgreSQL database with the schema migrated to head. The benchmark rolls back its synthetic fixture and rank changes; it does not commit benchmark rows.

```bash
cd backend
RDTOOLS_DATABASE__URL='postgresql+asyncpg://…' uv run python scripts/benchmark_core.py \
  --projects 5 --items 5000 --sprints 20 --iterations 20 \
  --output ../docs/verification/2026-10-01-core-performance.json
```
