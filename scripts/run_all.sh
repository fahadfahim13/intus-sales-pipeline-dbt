#!/usr/bin/env bash
# End-to-end build + validation. Logs every command's output to validation/NN_*.txt and
# exits 1 if any step fails (including the mutation check not catching the mutation).
# Usage (from anywhere; VENV defaults to ../.venv next to the project):
#   bash scripts/run_all.sh
set -uo pipefail
cd "$(dirname "$0")/.."
VENV="${VENV:-../.venv}"
BIN="$VENV/Scripts"; [ -d "$BIN" ] || BIN="$VENV/bin"
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8 DBT_SEND_ANONYMOUS_USAGE_STATS=False
mkdir -p validation
FAILED=()

clean() { sed 's/\x1b\[[0-9;]*m//g' | tr '\r' '\n' | grep -v '^[-\|/] ' | grep -v '^\s*$'; }
run() {  # run <log-name> <cmd...>
  local name="$1" log="validation/$1.txt"; shift
  echo "\$ $*" > "$log"
  "$@" 2>&1 | clean >> "$log"; local rc=${PIPESTATUS[0]}
  echo "[exit code: $rc]" >> "$log"
  printf '%-30s exit=%s\n' "$name" "$rc"
  [ "$rc" -eq 0 ] || FAILED+=("$name")
}

# Mutation check: weaken the stale rule (> to >=) in the mart, run the unit tests, and
# require them to FAIL. The original file is restored on every path (trap + explicit copy).
MART_SQL=models/marts/sales/fct_sales_pipeline_health.sql
mutation_check() {
  local backup; backup="$(mktemp)"
  cp "$MART_SQL" "$backup"
  trap 'cp "$backup" "$MART_SQL"' EXIT INT TERM
  sed 's/days_in_current_stage > {{ stale_days }}/days_in_current_stage >= {{ stale_days }}/' \
    "$backup" > "$MART_SQL"
  if ! grep -q 'days_in_current_stage >= {{ stale_days }}' "$MART_SQL"; then
    echo "ERROR: mutation was not applied"; cp "$backup" "$MART_SQL"; trap - EXIT INT TERM; return 2
  fi
  echo "mutation applied: days_in_current_stage > {{ stale_days }}  ->  >= {{ stale_days }}"
  "$BIN/dbt" test --select test_type:unit
  local rc=$?
  cp "$backup" "$MART_SQL"; trap - EXIT INT TERM
  if cmp -s "$backup" "$MART_SQL"; then echo "original model restored"; else echo "ERROR: restore failed"; return 3; fi
  rm -f "$backup"
  if [ "$rc" -ne 0 ]; then
    echo "MUTATION CHECK PASSED: unit tests failed on the mutated rule (dbt exit $rc), as expected"
    return 0
  fi
  echo "MUTATION CHECK FAILED: unit tests still pass with the mutated rule"
  return 1
}

METRICS=eligible_active_pipeline_amount,stale_pipeline_amount,stale_pipeline_rate,stale_opportunity_count,pipeline_requiring_follow_up_amount,overdue_task_opportunity_count,overdue_task_pipeline_amount

rm -f "${DBT_DUCKDB_PATH:-sales_pipeline.duckdb}"
# Partial parsing is off in dbt_project.yml (flags.partial_parse: false): with it on,
# dbt-core 1.12.8 raised a duplicate "stale_pipeline_rate" metric after the mart SQL changed.
run 00_dbt_clean             "$BIN/dbt" clean
run 01_profile_sources       "$BIN/python" scripts/profile_sources.py
run 02_dbt_deps              "$BIN/dbt" deps
run 03_dbt_parse             "$BIN/dbt" parse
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
run 15_mutation_check        mutation_check

if [ "${#FAILED[@]}" -gt 0 ]; then
  echo "FAILED steps: ${FAILED[*]}"
  exit 1
fi
echo "ALL STEPS PASSED"
