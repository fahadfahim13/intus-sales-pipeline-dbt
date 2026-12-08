"""Three-way metric reconciliation.

1. Independent pandas implementation of the business rules, straight from the raw CSVs
   (shares no code with the dbt models).
2. The dbt Semantic Layer (MetricFlow) results exported by `mf query --csv`.
3. The dashboard's own SQL over fct_sales_pipeline_health (scripts/dashboard_queries.py).

It also checks the per-opportunity task-activity columns (follow-up basis, true latest
activity, recent-follow-up flag) of the mart against pandas.

The reporting date comes from the mart and the thresholds / owner roles from the dbt
manifest (see project_settings.py), so this script follows any change to the dbt vars.
Exits non-zero if any value differs. Run after `dbt build` and the `mf query` exports:
    python scripts/reconcile_metrics.py
"""

import sys

import pandas as pd

from dashboard_queries import KPI_SQL, TEAM_LEAD_SQL
from project_settings import MART, ROOT, connect, rule_params

RAW = ROOT / "seeds" / "raw"
REFERENCE = ROOT / "seeds" / "reference"
VALIDATION = ROOT / "validation"
METRICS = [
    "eligible_active_pipeline_amount",
    "stale_pipeline_amount",
    "stale_pipeline_rate",
    "stale_opportunity_count",
    "pipeline_requiring_follow_up_amount",
    "overdue_task_opportunity_count",
    "overdue_task_pipeline_amount",
]


def independent_from_raw(params: dict) -> pd.DataFrame:
    reporting_date = pd.Timestamp(params["reporting_date"])

    def days_ago(ts: pd.Series) -> pd.Series:
        return (reporting_date - ts.dt.normalize()).dt.days

    opps = pd.read_csv(RAW / "src_crm_opportunities.csv", parse_dates=["created_at"])
    people = pd.read_csv(RAW / "src_sales_people.csv")
    hist = pd.read_csv(RAW / "src_opportunity_stage_history.csv", parse_dates=["changed_at"])
    tasks = pd.read_csv(RAW / "src_crm_tasks.csv", parse_dates=["created_at", "due_date", "completed_at"])
    stage_map = pd.read_csv(REFERENCE / "stage_pipeline_category_map.csv")
    active_stages = set(stage_map.loc[stage_map.pipeline_category == "active", "stage_name"].str.lower())

    # Latest stage per opportunity: latest timestamp, ties -> higher event id.
    latest = (hist.sort_values(["opportunity_id", "changed_at", "stage_event_id"])
                  .groupby("opportunity_id").tail(1)
                  .set_index("opportunity_id"))
    df = opps.set_index("opportunity_id").join(latest[["stage_name", "changed_at"]])
    df = df.join(people.set_index("employee_id"), on="owner_id")

    test = df.is_test_record.astype(str).str.lower().eq("true")
    active_owner = df.is_active.astype(str).str.lower().eq("true")
    role_ok = df.role.fillna("").str.lower().isin(params["eligible_owner_roles"])
    active_stage = df.stage_name.fillna("").str.strip().str.lower().isin(active_stages)
    df["eligible"] = ~test & active_owner & role_ok & active_stage
    df["stale"] = df.eligible & (days_ago(df.changed_at) > params["stale_threshold_days"])

    t = tasks.dropna(subset=["opportunity_id"]).copy()
    t["open"] = t.task_status != "Completed"
    t["overdue"] = t.open & t.due_date.notna() & (t.due_date < reporting_date)
    g = t.groupby("opportunity_id")
    df["overdue_tasks"] = g.overdue.sum().reindex(df.index).fillna(0)
    last_done = t[~t.open].groupby("opportunity_id").completed_at.max().reindex(df.index)
    last_created = g.created_at.max().reindex(df.index)
    basis = last_done.fillna(last_created)
    latest_activity = pd.concat([last_done, last_created], axis=1).max(axis=1)
    df["days_since_follow_up_basis"] = days_ago(basis)
    df["days_since_last_task_activity"] = days_ago(latest_activity)
    df["recent"] = (df.days_since_follow_up_basis <= params["recent_follow_up_window_days"]).fillna(False)
    df["follow_up"] = df.eligible & (df.stale | (df.overdue_tasks > 0) | ~df.recent)
    return df


def summarise(df: pd.DataFrame) -> dict:
    eligible_amt = df.loc[df.eligible, "amount"].sum()
    stale_amt = df.loc[df.stale, "amount"].sum()
    overdue = df.eligible & (df.overdue_tasks > 0)
    return {
        "eligible_active_pipeline_amount": eligible_amt,
        "stale_pipeline_amount": stale_amt,
        "stale_pipeline_rate": stale_amt / eligible_amt,
        "stale_opportunity_count": int(df.stale.sum()),
        "pipeline_requiring_follow_up_amount": df.loc[df.follow_up, "amount"].sum(),
        "overdue_task_opportunity_count": int(overdue.sum()),
        "overdue_task_pipeline_amount": df.loc[overdue, "amount"].sum(),
    }


def same(a, b) -> bool:
    if pd.isna(a) or pd.isna(b):
        return pd.isna(a) and pd.isna(b)
    return abs(float(a) - float(b)) < 1e-6


def main() -> int:
    pd.options.display.float_format = "{:,.4f}".format
    con = connect()
    params = rule_params(con)
    print("Rule parameters (reporting date from the mart, the rest from the dbt manifest):")
    for key, value in params.items():
        print(f"  {key}: {sorted(value) if isinstance(value, set) else value}")

    raw = independent_from_raw(params)
    pandas_kpis = summarise(raw)
    mf = pd.read_csv(VALIDATION / "mf_query_kpis.csv").iloc[0]
    dash = con.sql(KPI_SQL).df().iloc[0]

    rows, ok = [], True
    for m in METRICS:
        a, b, c = float(pandas_kpis[m]), float(mf[m]), float(dash[m])
        match = same(a, b) and same(a, c)
        ok &= match
        rows.append({"metric": m, "pandas_from_raw_csv": a, "metricflow": b, "dashboard_sql": c,
                     "match": "OK" if match else "MISMATCH"})
    print(f"\nKPI reconciliation (reporting_date {params['reporting_date']})")
    print(pd.DataFrame(rows).to_string(index=False))

    # Team-lead level: pandas vs MetricFlow vs dashboard.
    by_lead = (raw[raw.eligible].groupby("team_lead")
               .apply(lambda d: pd.Series({
                   "eligible_active_pipeline_amount": d.amount.sum(),
                   "stale_pipeline_amount": d.loc[d.stale, "amount"].sum(),
                   "pipeline_requiring_follow_up_amount": d.loc[d.follow_up, "amount"].sum(),
               }), include_groups=False))
    mf_lead = pd.read_csv(VALIDATION / "mf_query_team_lead.csv").set_index("opportunity__team_lead")
    dash_lead = con.sql(TEAM_LEAD_SQL).df().set_index("team_lead")
    lead_rows = []
    for lead in by_lead.index:
        for m in by_lead.columns:
            a, b, c = by_lead.at[lead, m], mf_lead.at[lead, m], dash_lead.at[lead, m]
            match = same(a, b) and same(a, c)
            ok &= match
            lead_rows.append({"team_lead": lead, "metric": m, "pandas": float(a), "metricflow": float(b),
                              "dashboard_sql": float(c), "match": "OK" if match else "MISMATCH"})
    print("\nTeam-lead reconciliation")
    print(pd.DataFrame(lead_rows).to_string(index=False))

    # Per-opportunity task activity: pandas vs mart.
    cols = ["days_since_follow_up_basis", "days_since_last_task_activity", "has_recent_follow_up"]
    mart = con.sql(f"select opportunity_id, {', '.join(cols)} from {MART}").df().set_index("opportunity_id")
    pandas_cols = raw[["days_since_follow_up_basis", "days_since_last_task_activity", "recent"]]
    pandas_cols.columns = cols
    diffs = [(opp, c, pandas_cols.at[opp, c], mart.at[opp, c])
             for opp in raw.index for c in cols if not same(pandas_cols.at[opp, c], mart.at[opp, c])]
    ok &= not diffs
    differs = int((mart.days_since_follow_up_basis.fillna(-1)
                   != mart.days_since_last_task_activity.fillna(-1)).sum())
    print(f"\nPer-opportunity task activity ({len(raw)} opportunities x {len(cols)} columns): "
          f"{'OK' if not diffs else f'{len(diffs)} MISMATCHES {diffs}'}; "
          f"follow-up basis differs from the true latest activity on {differs} opportunities")

    print("\nRESULT:", "ALL MATCH" if ok else "MISMATCH FOUND")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
