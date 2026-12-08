# Sales Pipeline Follow-up: dbt project summary

**Candidate:** Fahim Hasnain Fahad. **Stack:** dbt Core 1.12.8, dbt-duckdb 1.11.1, MetricFlow 0.214 (dbt-metricflow 0.16), Python 3.12.
I had no Redshift access, so DuckDB is the local warehouse. The model SQL is written to run on Redshift too (see "Redshift portability").

**Dashboard:** `dashboard/dashboard.png` and `dashboard/dashboard.pdf` (one page). The live HTML is `dashboard/index.html`, built by `scripts/build_dashboard.py`.

---

## 1. Model design and grain

```
seeds/raw (CSV landed as text)      seeds/reference
  src_crm_opportunities ──► stg_crm__opportunities ───────────────────────────┐
  src_sales_people ───────► stg_crm__sales_people ────────────────────────────┤
  src_opportunity_stage_history ─► stg_crm__opportunity_stage_history ─► int_opportunity_current_stage ─┤
        stage_pipeline_category_map ──┘                                       │
  src_crm_tasks ──────────► stg_crm__tasks ─► int_opportunity_task_activity ──┤
                                                                              ▼
                                                   fct_sales_pipeline_health (table)
                                                     ├─ semantic model + 7 metrics (v2 YAML)
                                                     └─ exposure: sales_pipeline_follow_up_dashboard
```

| Layer | Model | Grain | Job |
|---|---|---|---|
| staging (view) | `stg_crm__opportunities` | 1 row / opportunity | Cast types, trim, upper-case ids, text to boolean. A blank amount stays null. |
| | `stg_crm__tasks` | 1 row / task | Adds `is_open` (status is not Completed), `is_completed`, `is_orphan_task`. |
| | `stg_crm__opportunity_stage_history` | 1 row / stage event | Matches stage names to the governed map (case and whitespace do not matter). Unmapped stages get `unknown`. |
| | `stg_crm__sales_people` | 1 row / employee | Adds `is_pipeline_owner_role`. The allowed roles come from the var `eligible_owner_roles`. |
| intermediate (view) | `int_opportunity_current_stage` | 1 row / opportunity with history | Latest stage. A timestamp tie goes to the higher `stage_event_id`. |
| | `int_opportunity_task_activity` | 1 row / opportunity with tasks | Open, overdue and completed counts, and the follow-up activity date. |
| mart (table) | **`fct_sales_pipeline_health`** | **1 row per CRM opportunity (all 20)** | Ownership, stage, amount, eligibility (with an exclusion reason), stale flag, task flags, follow-up flag, reason and status. |
| utility | `metricflow_time_spine` | 1 row / day | Time spine that MetricFlow needs. |

The mart keeps every opportunity, including test, closed and ineligible ones. Flags do the filtering. This way the mart reconciles 1:1 to the CRM and every exclusion can be checked (`eligibility_exclusion_reason`).

The mart has all the columns the brief asks for. It also adds: `eligibility_exclusion_reason`, `follow_up_reason` (every trigger, e.g. `stale_stage, overdue_tasks`), `follow_up_status` (`requires_follow_up` / `on_track` / `not_eligible`), `has_overdue_tasks`, `is_amount_missing`, `is_owner_on_roster`, `has_stage_timestamp_tie`, `last_task_activity_type` and `reporting_date`.

Seeds or external sources: I used **seeds landed as varchar**. `dbt seed` works the same on Redshift. No DuckDB-only `read_csv` gets into the models. Staging does all type casting, as it would for a raw schema loaded with COPY. In production these would be `sources:` with freshness checks.

## 2. Assumptions

1. **Reporting date = 2026-08-21**, set by the var `reporting_date`. This is the day after the latest recorded activity (a task completed 2026-08-20 10:30). Every run gives the same result. Override it with `--vars '{reporting_date: "YYYY-MM-DD"}'`.
2. Day counts use **whole calendar days** (`dbt.datediff` on dates). "More than 14 days" means `> 14`, so exactly 14 days is not stale. "In the last 14 days" means `<= 14` days ago, both ends included. Both thresholds are vars.
3. **Overdue** means `due_date < reporting_date`, strictly. A task due on the reporting date is not overdue. A null due date is never overdue.
4. **Recent follow-up basis** is the latest completed task. If the opportunity has no completed task, the basis is the latest task creation. If it has no tasks at all, it has no recent follow-up, so an eligible opportunity with no tasks requires follow-up.
5. **Owner not on the roster** (OPP-013, owner `E404`) counts as not active, so the opportunity is not eligible. Owner name, role and team lead stay null.
6. **Missing amount** (OPP-010) stays null. The opportunity is still eligible and counted, but adds $0 to amount metrics.
7. **Unmapped stage** `Discovery` (OPP-019) maps to `unknown`, as the brief says, so it is not eligible.
8. **Same-timestamp stage changes** (OPP-020 Proposal and Negotiation at 2026-08-04 09:30) resolve to the higher event id, which is Negotiation.
9. **Orphan tasks** (T025, T026, no opportunity_id) are left out of task aggregation.
10. **Stale pipeline rate is weighted by amount**: stale amount / eligible amount. A count-based rate would be 7 / 10 = 70%.
11. **Default time dimension = `created_date`**. It is the only stable date for each opportunity. All metrics are a snapshot as of the reporting date. The time dimension lets you slice by creation cohort.
12. Task status matching ignores case (`completed`). A null status counts as open.

## 3. Data-quality findings (from `scripts/profile_sources.py`, see `validation/01_profile_sources.txt`)

| Finding | Rows | Handling | Test |
|---|---|---|---|
| Test record | OPP-015 | Kept in the mart, excluded from eligibility (`test_record`) | unit test |
| Owner not on sales roster | OPP-013 (`E404`) | Ineligible (`owner_not_on_roster`) | `relationships` (warn, 1) |
| Inactive owners | OPP-007, OPP-012 | Ineligible (`owner_inactive`) | unit test |
| Owner roles not allowed to own pipeline | OPP-008 (SDR), OPP-009 (Account Executive) | Ineligible (`owner_role_not_eligible`) | unit test |
| Null amount | OPP-010 | Null, counts as $0 in sums, flagged `is_amount_missing` | `not_null` (warn, 1) in staging and mart |
| Stage not in business map | OPP-019 `Discovery` | `unknown` category | `accepted_values` (warn, 1) |
| Two stage events at the same timestamp | OPP-020 | Higher event id wins, `has_stage_timestamp_tie` | `unique_combination_of_columns` (warn, 1), unit test |
| Tasks with no opportunity | T025, T026 | Excluded from aggregation | `not_null` (warn, 2) |
| Task with null due date | T014 | Never overdue | unit test |
| Tasks completed after the due date | T001, T017, T027, T028 | No effect: they are closed, so not overdue | none |
| Duplicate rows, padded whitespace, mixed date formats, opportunities without history | none found | Handled anyway (trim, case-insensitive matching, `unknown` when there is no history) | `unique` on every primary key |

The 6 warnings in the build are these real source issues. Each one has `severity: warn` and a comment in the YAML. I did not loosen any test to make the build pass.

## 4. Semantic layer and metrics

dbt 1.12 supports the **v2 semantic-layer YAML**. In this spec the semantic model is declared on the model itself (`semantic_model: enabled: true`, `agg_time_dimension`, and `entity:` / `dimension:` on columns). Metrics sit under the model and carry their own `agg` and `expr`, with no separate `measures:` block. See `models/marts/sales/_sales__models.yml`.

- Primary entity `opportunity` (`opportunity_id`). Foreign entity `owner` (`owner_id`).
- Default time dimension `created_date` (day).
- Dimensions: `team_lead`, `owner_name`, `owner_role`, `owner_is_active`, `latest_stage`, `pipeline_category`, `is_eligible_active`, `eligibility_exclusion_reason`, `is_stale`, `has_overdue_tasks`, `has_recent_follow_up`, `requires_follow_up`, `follow_up_reason`, `follow_up_status`, `opportunity_name`.

| Metric | Type | Definition and filter | Value (2026-08-21) |
|---|---|---|---|
| `eligible_active_pipeline_amount` | simple, sum(amount) | `is_eligible_active = true` | **$1,070,000** |
| `stale_pipeline_amount` | simple, sum(amount) | `is_stale = true` (stale implies eligible) | **$849,000** |
| `stale_opportunity_count` | simple, count(opportunity_id) | `is_stale = true` | **7** |
| `stale_pipeline_rate` | ratio | `stale_pipeline_amount / eligible_active_pipeline_amount` | **79.3%** |
| `pipeline_requiring_follow_up_amount` (task metric) | simple, sum(amount) | `requires_follow_up = true` | **$849,000** |
| `overdue_task_opportunity_count` (2nd task metric) | simple, count | `is_eligible_active = true` and `has_overdue_tasks = true` | **4** |
| `eligible_opportunity_count` (helper) | simple, count | `is_eligible_active = true` | 10 |

Exposure: `sales_pipeline_follow_up_dashboard` (type dashboard). It depends on the mart and on the 6 metrics the dashboard shows.

## 5. Validation (commands and results)

All of these run from `scripts/run_all.sh`. The full output of each command is in `validation/NN_*.txt`.

| # | Command | Result |
|---|---|---|
| 00 | `dbt clean` | OK |
| 01 | `python scripts/profile_sources.py` | Findings in section 3 |
| 02 | `dbt deps` | dbt_utils 1.4.2 installed |
| 03 | `dbt parse --no-partial-parse` | OK, no warnings |
| 04 | `dbt seed` | `PASS=5 WARN=0 ERROR=0` (20 / 28 / 41 / 13 / 7 rows) |
| 05 | `dbt build` | `PASS=87 WARN=6 ERROR=0 SKIP=0 NO-OP=1 TOTAL=94`: 8 models, 5 seeds, **77 data tests (71 pass, 6 warn on known source issues)**, **3 unit tests pass** |
| 06 | `dbt docs generate` | Catalog written |
| 07 | `mf validate-configs` | Parse, semantic and warehouse checks: **ERRORS 0, FUTURE_ERRORS 0, WARNINGS 0** |
| 08-10 | `mf query --metrics ... [--group-by opportunity__team_lead]` | Values in section 4. By team lead in section 6. |
| 11 | `mf query --metrics stale_pipeline_rate --explain` | Generated SQL saved |
| 12 | `python scripts/reconcile_metrics.py` | **ALL MATCH**: pandas from the raw CSVs = MetricFlow = dashboard SQL, for 6 KPIs and 9 team-lead values |
| 15 | Mutation check (`>` changed to `>=` in the stale rule) | Unit test **fails** as expected, then the change was reverted |

```
$ dbt build
Found 8 models, 77 data tests, 5 seeds, 1 exposure, 7 metrics, 633 macros, 1 semantic model, 3 unit tests
PASS int_opportunity_task_activity::test_task_activity_overdue_and_follow_up_basis
PASS int_opportunity_current_stage::test_current_stage_tie_break_and_unmapped_stage
PASS fct_sales_pipeline_health::test_pipeline_health_eligibility_staleness_and_follow_up
PASS assert_mart_rows_reconcile_to_source_opportunities
PASS assert_eligible_pipeline_amount_reconciles_to_staging
WARN 2 not_null_stg_crm__tasks_opportunity_id
WARN 1 not_null_stg_crm__opportunities_amount
WARN 1 relationships_stg_crm__opportunities_owner_id__employee_id__ref_stg_crm__sales_people_
WARN 1 accepted_values_stg_crm__opportunity_stage_history_stage_name__New__Qualified__...
WARN 1 dbt_utils_unique_combination_of_columns_stg_crm__opportunity_stage_history_opportunity_id__changed_at
WARN 1 not_null_fct_sales_pipeline_health_amount
Done. PASS=87 WARN=6 ERROR=0 SKIP=0 NO-OP=1 REUSED=0 TOTAL=94

$ mf validate-configs
Successfully validated the semantics of built manifest (ERRORS: 0, FUTURE_ERRORS: 0, WARNINGS: 0)
Successfully validated semantic models / dimensions / entities / measures / metrics against data warehouse (ERRORS: 0 ...)

$ python scripts/reconcile_metrics.py
                             metric  pandas_from_raw_csv     metricflow  dashboard_sql match
    eligible_active_pipeline_amount       1,070,000.0000 1,070,000.0000 1,070,000.0000    OK
              stale_pipeline_amount         849,000.0000   849,000.0000   849,000.0000    OK
                stale_pipeline_rate               0.7935         0.7935         0.7935    OK
            stale_opportunity_count               7.0000         7.0000         7.0000    OK
pipeline_requiring_follow_up_amount         849,000.0000   849,000.0000   849,000.0000    OK
     overdue_task_opportunity_count               4.0000         4.0000         4.0000    OK
RESULT: ALL MATCH
```

What the tests cover:
- **Grain:** `unique` + `not_null` on every primary key. A singular test checks that mart rows = distinct source opportunities, with no drops and no fan-out.
- **Business logic:** 7 model-level `expression_is_true` rules. Examples: stale implies eligible and more than 14 days; follow-up implies eligible; a reason exists exactly when follow-up is required; overdue <= open <= total tasks; eligible implies an active category, an active owner and not a test record.
- **Unit tests (dbt 1.8+)** with mocked inputs. They test the 14 / 15-day boundary, the inclusive 14-day recent window, each exclusion reason, the reason order, the timestamp tie-break, the unmapped stage, the overdue edge cases (null due date, due on the reporting date) and the fallback to creation date.
- **Independent reconciliation:** a singular test recomputes the eligible amount straight from staging. `reconcile_metrics.py` recomputes every KPI from the raw CSVs in pandas, with no shared code.
- **Accepted values** on `pipeline_category`, `follow_up_status`, `eligibility_exclusion_reason`, task status and stage names.
- **Relationships:** tasks and stage history link to opportunities, and opportunities link to the roster.

## 6. Results and observations

| Team lead | Eligible | Stale | Stale rate | Requires follow-up | Opps with overdue tasks |
|---|---|---|---|---|---|
| Morgan Lee | $458K | $335K | 73% | $335K | 2 |
| Jordan Smith | $443K | $345K | 78% | $345K | 1 |
| Casey Nguyen | $169K | $169K | 100% (1 deal has no amount) | $169K | 1 |

**Pattern / risk.** 79% of the eligible active pipeline is stale: $849K of $1.07M, 7 of 10 deals. Two deals hold 60% of the stale value: Wide World Importers ($300K, 52 days in Proposal) and Fabrikam platform ($210K, 51 days in Negotiation). Both have overdue tasks. There is also a governance gap. Five more deals in active stages, worth **$435K**, are outside the eligible pipeline because of their owners: two owners are inactive, one is not on the roster, one is an Account Executive and one is an SDR. So no follow-up queue covers them, and 3 of them have overdue tasks.

**Recommended action.** Start each weekly pipeline review from the follow-up queue. First clear the 4 deals with overdue tasks ($694K). Then re-assign the 5 orphaned active-stage deals to active Sales Representatives or Managers, so the stale checks apply to them. Ask the CRM owner to fill in the amount for OPP-010.

Note: in this data the follow-up set is the same as the stale set (every stale deal requires follow-up, and every follow-up deal is stale). So pipeline requiring follow-up equals stale amount. That is why I also show **opportunities with overdue tasks** (4) as a second, independent task metric.

## 7. Limitations and follow-up work

- **The mart is a current-state snapshot, not a replay of history.** Setting `reporting_date` earlier than the extract does not rebuild past task status. A warn test (`assert_no_activity_after_reporting_date`) flags this case. Next step: add dbt snapshots of opportunities, roster and tasks, plus a daily `fct_sales_pipeline_health_daily`, to show the stale rate as a trend.
- **Not run on Redshift.** The SQL uses only portable constructs (below), but I did not run it on a Redshift cluster. I would run `dbt build --target redshift` in CI before merging.
- Ownership is current-state only. A roster with history (SCD2) would show who owned a deal while it went stale.
- Days are calendar days, not business days. If Sales Ops wants working days, a holiday calendar can be joined to the time spine.
- The dashboard reads the mart with the same filters as the metrics, and the two are reconciled. In production it should query the dbt Semantic Layer API directly.
- Policy questions for Sales Ops: Should Account Executives own pipeline? Is `Discovery` a real active stage? Both change eligibility, and both are one-line changes: the var `eligible_owner_roles` and the seed `stage_pipeline_category_map`.
- The time spine covers 2025-01-01 to 2027-12-31. Extend it as needed.
- dbt 1.12.8 partial parsing once reported the v2 ratio metric twice ("two metrics with the name stale_pipeline_rate"). A full parse is clean, so `run_all.sh` runs `dbt clean` and `dbt parse --no-partial-parse` first. I would report this upstream.
- dbt prints a notice that dbt v2 exists. The project uses dbt Core 1.12 (v1 line), which is what I installed and validated.

## 8. Redshift portability

- All casts are ANSI: `cast(x as timestamp | date | decimal(18,2) | integer)`.
- Date math uses dbt's cross-database macros: `dbt.datediff` (wrapped in the `days_between` macro) and `dbt.date_spine`. There is no `date_diff` or `::` syntax.
- String functions are `trim`, `upper`, `lower`, `nullif`, `rtrim(str, chars)` and `||`. All of them work in Redshift. I avoided `concat_ws`, `initcap` and `string_agg`.
- Window functions (`row_number`, `count(*) over`) and boolean expressions in the select list work in Redshift.
- Seeds load as varchar on both warehouses. The only DuckDB-specific code is in the dashboard script (`median`), which is outside dbt.
- For Redshift I would add `dist: all` and a `sort: opportunity_id` config on the mart, and a `redshift` output in `profiles.yml`.

## 9. How to run

```bash
# from F:/Jobs-Tasks/intus-analytics-engineer
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe dbt-core dbt-duckdb dbt-metricflow pandas duckdb
cd sales_pipeline_dbt
bash scripts/run_all.sh          # deps, parse, seed, build, docs, mf validate/query, reconcile, dashboard, PNG/PDF
# or step by step (profiles.yml is in the project root):
dbt deps && dbt build && mf validate-configs
mf query --metrics stale_pipeline_rate,stale_pipeline_amount --group-by opportunity__team_lead
python scripts/build_dashboard.py
```
On Windows, set `PYTHONUTF8=1` before running `mf`. Without it, its spinner output fails on the console code page with "cannot use a string pattern on a bytes-like object". `run_all.sh` sets it for you.
