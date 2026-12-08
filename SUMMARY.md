# Sales Pipeline Follow-up: summary

**Fahim Hasnain Fahad.** dbt Core 1.12.8 + dbt-duckdb 1.11.1 (DuckDB stands in for Redshift; no warehouse access), MetricFlow 0.214.
**Dashboard:** `dashboard/dashboard.png` / `dashboard/dashboard.pdf` (one page), built from the mart by `scripts/build_dashboard.py`.
**How to run, data-quality findings, Redshift notes:** `README.md`. One command rebuilds and re-validates everything: `bash scripts/run_all.sh`.

## 1. Model design and grain

```
seeds/raw (CSV landed as text)              seeds/reference
  src_crm_opportunities ──► stg_crm__opportunities ─────────────────────────────┐
  src_sales_people ───────► stg_crm__sales_people ──────────────────────────────┤
  src_opportunity_stage_history ─► stg_..._stage_history ─► int_opportunity_current_stage ─┤
        stage_pipeline_category_map ──┘                                         │
  src_crm_tasks ──────────► stg_crm__tasks ─► int_opportunity_task_activity ────┤
                                                                                ▼
                                fct_sales_pipeline_health (table, contract enforced)
                                  ├─ semantic model + 8 metrics (v2 YAML)
                                  └─ exposure: sales_pipeline_follow_up_dashboard
```

| Layer | Model | Grain | Job |
|---|---|---|---|
| staging (view) | `stg_crm__*` (4) | 1 row / source row | Casts, trims, upper-cases ids, text to boolean, stage-map lookup, `is_open` / `is_orphan_task`. |
| intermediate (view) | `int_opportunity_current_stage` | 1 row / opportunity with history | Latest stage; a same-second tie goes to the higher `stage_event_id`. |
| | `int_opportunity_task_activity` | 1 row / opportunity with tasks | Open / overdue / completed counts, follow-up basis, true latest task activity. |
| mart (table) | **`fct_sales_pipeline_health`** | **1 row per CRM opportunity (all 20)** | Owner, stage, amount, eligibility + exclusion reason, stale, task and follow-up flags. |

The mart keeps test, closed and ineligible opportunities; flags do the filtering, so it reconciles 1:1 to the CRM and every exclusion is auditable (`eligibility_exclusion_reason`). Two task-activity columns are kept apart on purpose: `last_task_activity_at` / `days_since_last_task_activity` (true latest task created or completed, as the brief asks) and `follow_up_basis_at` / `days_since_follow_up_basis` (what the recent-follow-up rule uses). They differ on 3 deals.

## 2. Key assumptions

1. **Reporting date = 2026-08-21** (var `reporting_date`), the day after the last recorded activity, so every run gives the same numbers. In production the default would be `current_date`; the var stays for backfills and tests.
2. **Whole calendar days.** Stale = `> 14` days in stage (14 is not stale). Recent = `<= 14` days ago. Overdue = `due_date < reporting_date`; a null due date is never overdue.
3. **Recent follow-up** follows the brief: latest completed task, else latest task creation. No tasks = no recent follow-up. Example: OPP-011 had a task created 14 days ago but its last completion was 36 days ago, so it has no recent follow-up.
4. **Owner not on the roster** (OPP-013, `E404`) counts as not active, so the deal is not eligible.
5. **Missing amount** (OPP-010) stays null: the deal is eligible and counted, but adds $0.
6. **Unmapped stage** `Discovery` (OPP-019) is `unknown`, so not eligible.
7. **Orphan tasks** (T025, T026) are excluded from task counts.
8. **Stale pipeline rate is amount-weighted** (stale amount / eligible amount). By count it is 7 / 10.

## 3. Metrics (semantic model on the mart; values as of 2026-08-21)

| Metric | Definition | Value |
|---|---|---|
| `eligible_active_pipeline_amount` | sum(amount) where `is_eligible_active` | $1,070,000 |
| `stale_pipeline_amount` | sum(amount) where `is_stale` (stale implies eligible) | $849,000 |
| `stale_opportunity_count` | count where `is_stale` | 7 |
| `stale_pipeline_rate` | ratio: stale amount / eligible amount | 79.3% |
| `overdue_task_opportunity_count` (task metric) | count where eligible and `has_overdue_tasks` | 4 |
| `overdue_task_pipeline_amount` | sum(amount), same filter | $694,000 |
| `pipeline_requiring_follow_up_amount` | sum(amount) where `requires_follow_up` | $849,000 |

Primary entity `opportunity`, default time dimension `created_date`, dimensions for team lead, owner, stage, pipeline category, eligibility and follow-up status (v2 YAML: semantic model and metrics declared on the model). The dashboard SQL uses the same filters as these metrics and is reconciled against them; the exposure lists the metrics it shows.

## 4. Validation (`bash scripts/run_all.sh`, from `dbt clean`; full logs in `validation/`)

| Step | Result |
|---|---|
| `dbt parse` (partial parsing off, see 6) | OK |
| `dbt seed` | PASS=5 |
| `dbt build` | **PASS=89 WARN=5 ERROR=0** (8 models, 5 seeds, 78 data tests, 3 unit tests) |
| Warnings | 5 known source defects. Each test warns at the known count and fails if it grows (`error_if`). |
| `mf validate-configs` | ERRORS 0, FUTURE_ERRORS 0, WARNINGS 0 |
| `scripts/reconcile_metrics.py` | **ALL MATCH**: pandas on raw CSVs = MetricFlow = dashboard SQL (7 KPIs, 9 team-lead values), plus per-deal activity columns |
| Mutation check (stale `>` changed to `>=`) | Mart unit test **fails** as required; model restored automatically |

Tests cover grain (unique / not_null, mart rows = source opportunities), 8 business-rule expressions on the mart, unit tests for every boundary (14/15 days, inclusive window, overdue edge cases, tie-break, rule uses the follow-up basis), accepted values and relationships. The mart contract enforces every column's type.

## 5. Observations

**Pattern / risk.** Deals stall at Proposal: $535K, half the eligible pipeline, is all stale (median 32 days in stage). Two deals, Wide World Importers ($300K) and Fabrikam platform ($210K), hold 60% of the stale value, and both have overdue tasks.

**Recommended action.** Clear the 4 deals with overdue tasks ($694K) this week. Re-assign the 3 deals whose owner is inactive or not on the roster ($232K: OPP-007, OPP-012, OPP-013). Get a Sales Ops ruling on whether AE/SDR-owned deals ($203K) belong in the pipeline.

## 6. Limitations and follow-up

- **Current-state snapshot.** An earlier `reporting_date` does not replay task or owner history (a warn test flags events after the date). Next: dbt snapshots plus a daily `fct_sales_pipeline_health_daily` to trend the stale rate.
- **Not run on Redshift.** The SQL uses dbt cross-database macros and ANSI casts only; `profiles.yml` has a commented Redshift target. Run `dbt build --target redshift` in CI before merging.
- **Partial parsing is off** (`flags: partial_parse: false`). With it on, editing the mart SQL and then running a plain `dbt parse` / `dbt build` raised a duplicate metric `stale_pipeline_rate` (dbt-core 1.12.8, v2 semantic YAML).
- Calendar days, not business days; current owner only (no roster history).
- Policy questions for Sales Ops: should Account Executives own pipeline, and is `Discovery` an active stage? Each is a one-line change (var `eligible_owner_roles`, seed `stage_pipeline_category_map`).
- The dashboard reads the mart with the metric filters; in production it should query the Semantic Layer API.
