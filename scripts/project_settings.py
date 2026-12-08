"""Settings shared by the scripts: warehouse file, schema names and business-rule parameters.

Nothing here hard-codes a business rule:
- the reporting date is read from the mart (the date dbt evaluated every flag against);
- thresholds and owner roles are read from the mart's `meta` in target/manifest.json, which
  dbt renders from the project vars at parse time.

Schema names default to what dbt-duckdb creates locally (<database>_<custom schema>); override
them with env vars for another target, e.g. DBT_MART_SCHEMA=analytics_marts.
"""

import json
import os
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
_db = Path(os.environ.get("DBT_DUCKDB_PATH", "sales_pipeline.duckdb"))
DB_PATH = _db if _db.is_absolute() else ROOT / _db
MART_SCHEMA = os.environ.get("DBT_MART_SCHEMA", "main_marts")
STAGING_SCHEMA = os.environ.get("DBT_STAGING_SCHEMA", "main_staging")
MART = f"{MART_SCHEMA}.fct_sales_pipeline_health"
MANIFEST = ROOT / "target" / "manifest.json"
MART_NODE = "model.sales_pipeline.fct_sales_pipeline_health"


def connect() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DB_PATH), read_only=True)


def rule_params(con: duckdb.DuckDBPyConnection) -> dict:
    """Reporting date from the mart, thresholds and owner roles from the dbt manifest."""
    meta = json.loads(MANIFEST.read_text(encoding="utf-8"))["nodes"][MART_NODE]["config"]["meta"]
    dates = con.sql(f"select distinct reporting_date from {MART}").fetchall()
    if len(dates) != 1:
        raise SystemExit(f"expected one reporting_date in {MART}, found {dates}")
    return {
        "reporting_date": dates[0][0],
        "stale_threshold_days": int(meta["stale_threshold_days"]),
        "recent_follow_up_window_days": int(meta["recent_follow_up_window_days"]),
        "eligible_owner_roles": set(meta["eligible_owner_roles"].split("|")),
    }
