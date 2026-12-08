"""Three-way metric reconciliation.

1. Independent pandas implementation of the business rules, straight from the raw CSVs
   (shares no code with the dbt models).
2. The dbt Semantic Layer (MetricFlow) results exported by `mf query --csv`.
3. The dashboard's own SQL over fct_sales_pipeline_health (scripts/dashboard_queries.py).

Exits non-zero if any value differs. Run after `dbt build` and the `mf query` exports:
    python scripts/reconcile_metrics.py
"""

import sys
from pathlib import Path

import duckdb
import pandas as pd

from dashboard_queries import KPI_SQL, TEAM_LEAD_SQL

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "seeds" / "raw"
VALIDATION = ROOT / "validation"
REPORTING_DATE = pd.Timestamp("2026-08-21")
STALE_DAYS = 14
RECENT_DAYS = 14
ACTIVE_STAGES = {"new", "qualified", "proposal", "negotiation"}
OWNER_ROLES = {"sales representative", "sales manager"}
METRICS = [
    "eligible_active_pipeline_amount",
    "stale_pipeline_amount",
    "stale_pipeline_rate",
    "stale_opportunity_count",
    "pipeline_requiring_follow_up_amount",
    "overdue_task_opportunity_count",
]


def days_ago(ts: pd.Series) -> pd.Series:
    return (REPORTING_DATE - ts.dt.normalize()).dt.days


def independent_from_raw() -> pd.DataFrame:
    opps = pd.read_csv(RAW / "src_crm_opportunities.csv", parse_dates=["created_at"])
    people = pd.read_csv(RAW / "src_sales_people.csv")
    hist = pd.read_csv(RAW / "src_opportunity_stage_history.csv", parse_dates=["changed_at"])
    tasks = pd.read_csv(RAW / "src_crm_tasks.csv", parse_dates=["created_at", "due_date", "completed_at"])

    # Latest stage per opportunity: latest timestamp, ties -> higher event id.
    latest = (hist.sort_values(["opportunity_id", "changed_at", "stage_event_id"])
                  .groupby("opportunity_id").tail(1)
                  .set_index("opportunity_id"))
    df = opps.set_index("opportunity_id").join(latest[["stage_name", "changed_at"]])
    df = df.join(people.set_index("employee_id"), on="owner_id")

    test = df.is_test_record.astype(str).str.lower().eq("true")
    active_owner = df.is_active.astype(str).str.lower().eq("true")
    role_ok = df.role.fillna("").str.lower().isin(OWNER_ROLES)
    active_stage = df.stage_name.fillna("").str.strip().str.lower().isin(ACTIVE_STAGES)
    df["eligible"] = ~test & active_owner & role_ok & active_stage
    df["stale"] = df.eligible & (days_ago(df.changed_at) > STALE_DAYS)

    t = tasks.dropna(subset=["opportunity_id"]).copy()
    t["open"] = t.task_status != "Completed"
    t["overdue"] = t.open & t.due_date.notna() & (t.due_date < REPORTING_DATE)
    g = t.groupby("opportunity_id")
    df["overdue_tasks"] = g.overdue.sum().reindex(df.index).fillna(0)
    last_done = t[~t.open].groupby("opportunity_id").completed_at.max()
    last_created = g.created_at.max()
    basis = last_done.reindex(df.index).fillna(last_created.reindex(df.index))
    df["recent"] = (days_ago(basis) <= RECENT_DAYS).fillna(False)
    df["follow_up"] = df.eligible & (df.stale | (df.overdue_tasks > 0) | ~df.recent)
    return df


def summarise(df: pd.DataFrame) -> dict:
    eligible_amt = df.loc[df.eligible, "amount"].sum()
    stale_amt = df.loc[df.stale, "amount"].sum()
    return {
        "eligible_active_pipeline_amount": eligible_amt,
        "stale_pipeline_amount": stale_amt,
        "stale_pipeline_rate": stale_amt / eligible_amt,
        "stale_opportunity_count": int(df.stale.sum()),
        "pipeline_requiring_follow_up_amount": df.loc[df.follow_up, "amount"].sum(),
        "overdue_task_opportunity_count": int((df.eligible & (df.overdue_tasks > 0)).sum()),
    }


def main() -> int:
    pd.options.display.float_format = "{:,.4f}".format
    raw = independent_from_raw()
    pandas_kpis = summarise(raw)

    mf = pd.read_csv(VALIDATION / "mf_query_kpis.csv").iloc[0]
    con = duckdb.connect(str(ROOT / "sales_pipeline.duckdb"), read_only=True)
    dash = con.sql(KPI_SQL).df().iloc[0]

    rows, ok = [], True
    for m in METRICS:
        a, b, c = float(pandas_kpis[m]), float(mf[m]), float(dash[m])
        match = abs(a - b) < 1e-6 and abs(a - c) < 1e-6
        ok &= match
        rows.append({"metric": m, "pandas_from_raw_csv": a, "metricflow": b, "dashboard_sql": c,
                     "match": "OK" if match else "MISMATCH"})
    print("KPI reconciliation (reporting_date 2026-08-21)")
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
            a, b, c = float(by_lead.at[lead, m]), float(mf_lead.at[lead, m]), float(dash_lead.at[lead, m])
            match = abs(a - b) < 1e-6 and abs(a - c) < 1e-6
            ok &= match
            lead_rows.append({"team_lead": lead, "metric": m, "pandas": a, "metricflow": b,
                              "dashboard_sql": c, "match": "OK" if match else "MISMATCH"})
    print("\nTeam-lead reconciliation")
    print(pd.DataFrame(lead_rows).to_string(index=False))
    print("\nRESULT:", "ALL MATCH" if ok else "MISMATCH FOUND")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
