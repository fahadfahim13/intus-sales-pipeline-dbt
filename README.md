# sales_pipeline_dbt

dbt project for the Sales Pipeline Follow-up exercise. Read `SUMMARY.md` first; this file
covers how to run it, the source data-quality findings and the Redshift notes.

## Layout

| Path | Content |
|---|---|
| `seeds/raw/`, `seeds/reference/` | The four CRM extracts (landed as text) and the governed stage-to-category map |
| `models/staging`, `models/intermediate`, `models/marts/sales` | Models, YAML docs, tests, unit tests, semantic model, metrics, exposure |
| `tests/singular/` | Grain and reconciliation tests |
| `scripts/` | `run_all.sh` (full build + validation), `profile_sources.py`, `reconcile_metrics.py`, `build_dashboard.py`, `render_dashboard.sh`, `make_zip.py` |
| `dashboard/` | `index.html` (self-contained), `dashboard.png`, `dashboard.pdf` |
| `validation/` | Captured output of every step of the last `run_all.sh` run |

## Run it

Python 3.12. The venv sits next to the project folder (`../.venv`), which is where
`scripts/run_all.sh` looks for it (override with `VENV=/path/to/venv`). `profiles.yml` is in the
project root, so no `~/.dbt` setup is needed.

**Windows (PowerShell)**

```powershell
cd <folder that contains sales_pipeline_dbt>
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r sales_pipeline_dbt\requirements.txt
cd sales_pipeline_dbt
$env:PYTHONUTF8 = "1"        # mf's console output fails on the Windows code page without it
..\.venv\Scripts\dbt.exe deps
..\.venv\Scripts\dbt.exe build
..\.venv\Scripts\mf.exe validate-configs
..\.venv\Scripts\mf.exe query --metrics stale_pipeline_rate,stale_pipeline_amount --group-by opportunity__team_lead
..\.venv\Scripts\python.exe scripts\build_dashboard.py
# Full pipeline incl. reconciliation, PNG/PDF render and mutation check (needs Git Bash):
bash scripts/run_all.sh
```

**macOS / Linux**

```bash
cd <folder that contains sales_pipeline_dbt>
python3.12 -m venv .venv
.venv/bin/pip install -r sales_pipeline_dbt/requirements.txt
cd sales_pipeline_dbt
bash scripts/run_all.sh
```

`run_all.sh` runs: `dbt clean`, source profiling, `dbt deps`, `dbt parse`, `dbt seed`, `dbt build`,
`dbt docs generate`, `mf validate-configs`, the `mf query` exports, `reconcile_metrics.py`,
`build_dashboard.py`, the Chrome render (skipped with a message when Chrome/Chromium is not found;
set `CHROME=` to point at it) and the mutation check. It writes each step's output to
`validation/NN_*.txt` and exits 1 if any step fails.

Other ways to run:

- Another snapshot date: `dbt build --vars '{reporting_date: "2026-09-01"}'`. The scripts read the
  reporting date from the mart and the thresholds from the dbt manifest, so they follow.
- Env vars (all optional): `DBT_DUCKDB_PATH` (DuckDB file, default `sales_pipeline.duckdb`),
  `DBT_MART_SCHEMA` (default `main_marts`), `DBT_STAGING_SCHEMA` (default `main_staging`).
- Submission zip, after the final commit: `python scripts/make_zip.py`.

## Data-quality findings (`scripts/profile_sources.py`, `validation/01_profile_sources.txt`)

| Finding | Rows | Handling | Test |
|---|---|---|---|
| Test record | OPP-015 | Kept in the mart, not eligible (`test_record`) | unit test |
| Owner not on the roster | OPP-013 (`E404`) | Not eligible (`owner_not_on_roster`) | `relationships`, warn at 1 / error above 1 |
| Inactive owners | OPP-007, OPP-012 | Not eligible (`owner_inactive`) | unit test |
| Owner role cannot own pipeline | OPP-008 (SDR), OPP-009 (Account Executive) | Not eligible (`owner_role_not_eligible`) | unit test |
| Null amount | OPP-010 | Null, adds $0 to sums, `is_amount_missing` | `not_null` on staging, warn at 1 / error above 1 |
| Stage not in the business map | OPP-019 `Discovery` | Category `unknown` | `accepted_values`, warn at 1 / error above 1 |
| Two stage events in the same second | OPP-020 | Higher event id wins, `has_stage_timestamp_tie` | `unique_combination_of_columns`, warn at 1 / error above 1; unit test |
| Tasks with no opportunity | T025, T026 | Excluded from task counts | `not_null`, warn at 2 / error above 2 |
| Task with null due date | T014 | Never overdue | unit test |
| Tasks completed after the due date | T001, T017, T027, T028 | Closed, so not overdue | none |
| Duplicates, padded whitespace, mixed date formats, deals without history | none found | Handled anyway (trim, case-insensitive matching, `unknown` with no history) | `unique` on every key |

Known-defect tests keep severity `error` with `warn_if: ">0"` and `error_if: ">N"` (N = today's
count), so a new defect fails the build. dbt ignores `error_if` when severity is `warn`, which is
why severity is not set to `warn`. The one exception is `assert_no_activity_after_reporting_date`:
it is warn-only on purpose, because a backfill with an earlier `reporting_date` always trips it.

## Redshift notes

The target warehouse is Amazon Redshift; DuckDB was used locally because there was no cluster.

- **Profile:** `profiles.yml` has a commented `redshift` output that reads host, user, password and
  database from env vars (`env_var()`; the password uses the `DBT_ENV_SECRET_` prefix so dbt
  scrubs it from logs). Un-comment it and run `dbt build --target redshift`.
- **Portable SQL:** ANSI `cast(...)` only (no `::`), date math through `dbt.datediff` (wrapped in
  the `days_between` macro) and `dbt.date_spine`, `greatest` fed no nulls, string functions that
  Redshift supports (`trim`, `upper`, `lower`, `nullif`, `rtrim(str, chars)`, `||`), and window
  functions. Seeds load as varchar on both warehouses; staging owns every cast, as it would for a
  raw schema loaded with `COPY`.
- **`median`:** the dashboard's stage query uses `median`, which Redshift also has, so the
  query runs unchanged there.
- **Physical design:** for the mart, `dist: auto` (it is small; Redshift picks ALL or EVEN) with
  `sort: [team_lead, pipeline_category]`, the columns the dashboard filters on. For a daily
  snapshot table (`fct_sales_pipeline_health_daily`), sort on `reporting_date` instead, so each
  day's slice is a range scan.
- **Schema names:** dbt's default `generate_schema_name` prefixes the custom schema with the
  target schema (`main_marts` locally, `analytics_marts` on Redshift with `schema: analytics`).
  A production project usually overrides `generate_schema_name` so prod builds land in plain
  `marts`. The scripts read schema names from `DBT_MART_SCHEMA` / `DBT_STAGING_SCHEMA`.
- **Contract:** the mart has `contract: enforced: true` with a `data_type` per column. The types
  (`varchar`, `boolean`, `integer`, `bigint`, `timestamp`, `date`, `decimal(18,2)`) exist on
  Redshift too.
- **Sources:** in production the raw tables would be `sources:` with freshness checks instead of
  seeds.
