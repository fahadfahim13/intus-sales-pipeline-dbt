#!/usr/bin/env bash
# End-to-end build + validation. Logs every command's output to validation/.
# Usage (from the project root, venv active or VENV pointing at it):
#   bash scripts/run_all.sh
set -uo pipefail
cd "$(dirname "$0")/.."
VENV="${VENV:-../.venv}"
BIN="$VENV/Scripts"; [ -d "$BIN" ] || BIN="$VENV/bin"
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8 DBT_SEND_ANONYMOUS_USAGE_STATS=False
mkdir -p validation
clean() { sed 's/\x1b\[[0-9;]*m//g' | tr '\r' '\n' | grep -v '^[-\|/] ' | grep -v '^\s*$'; }
run() {  # run <log-name> <cmd...>
  local log="validation/$1.txt"; shift
  echo "\$ $*" > "$log"
  "$@" 2>&1 | clean >> "$log"; local rc=${PIPESTATUS[0]}
  echo "[exit code: $rc]" >> "$log"
  printf '%-34s exit=%s\n' "$(basename "$log")" "$rc"
}
METRICS=eligible_active_pipeline_amount,stale_pipeline_amount,stale_pipeline_rate,stale_opportunity_count,pipeline_requiring_follow_up_amount,overdue_task_opportunity_count

rm -f sales_pipeline.duckdb
# Full re-parse every run: dbt 1.12.8 partial parsing duplicated the v2 ratio metric
# ("two metrics with the name stale_pipeline_rate") after an earlier --no-partial-parse run.
run 00_dbt_clean             "$BIN/dbt" clean
run 01_profile_sources       "$BIN/python" scripts/profile_sources.py
run 02_dbt_deps              "$BIN/dbt" deps
run 03_dbt_parse             "$BIN/dbt" parse --no-partial-parse
run 04_dbt_seed              "$BIN/dbt" seed
run 05_dbt_build             "$BIN/dbt" build
run 06_dbt_docs_generate     "$BIN/dbt" docs generate
run 07_mf_validate_configs   "$BIN/mf" validate-configs
run 08_mf_query_kpis         "$BIN/mf" query --metrics "$METRICS,eligible_opportunity_count" --decimals 4 --csv validation/mf_query_kpis.csv
run 09_mf_query_team_lead    "$BIN/mf" query --metrics eligible_active_pipeline_amount,stale_pipeline_amount,stale_pipeline_rate,pipeline_requiring_follow_up_amount --group-by opportunity__team_lead --order opportunity__team_lead --decimals 4 --csv validation/mf_query_team_lead.csv
run 10_mf_query_display      "$BIN/mf" query --metrics "$METRICS" --group-by opportunity__team_lead --order opportunity__team_lead --decimals 4
run 11_mf_query_explain      "$BIN/mf" query --metrics stale_pipeline_rate --explain
run 12_reconcile_metrics     "$BIN/python" scripts/reconcile_metrics.py
run 13_build_dashboard       "$BIN/python" scripts/build_dashboard.py
run 14_render_dashboard      bash scripts/render_dashboard.sh
