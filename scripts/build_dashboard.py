"""Build the one-page Sales Pipeline Follow-up dashboard (dashboard/index.html).

Reads fct_sales_pipeline_health from the local DuckDB file produced by `dbt build` and
writes a single self-contained HTML file (inline CSS + inline SVG, no network calls).
Run: python scripts/build_dashboard.py
"""

import html
from pathlib import Path

import duckdb

from dashboard_queries import DQ_SQL, EXCLUDED_ACTIVE_SQL, KPI_SQL, QUEUE_SQL, STAGE_SQL, TEAM_LEAD_SQL

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dashboard" / "index.html"
STALE_DAYS = 14

BLUE = "#257de0"     # categorical slot 1: fresh (not stale) eligible pipeline
ORANGE = "#f47230"   # categorical slot 2: stale pipeline
RED = "#c62828"      # status: critical (overdue)


def money(v) -> str:
    if v is None:
        return "n/a"
    v = float(v)
    if abs(v) >= 1_000_000:
        return f"${v / 1_000_000:.2f}M"
    if abs(v) >= 1_000:
        return f"${v / 1_000:,.0f}K"
    return f"${v:,.0f}"


def esc(v) -> str:
    return html.escape("" if v is None else str(v))


def records(con, sql):
    rel = con.sql(sql)
    cols = rel.columns
    return [dict(zip(cols, row)) for row in rel.fetchall()]


def kpi_tile(label, value, sub, accent=None):
    bar = f'<span class="kpi-accent" style="background:{accent}"></span>' if accent else ""
    return (f'<div class="kpi">{bar}<div class="kpi-label">{esc(label)}</div>'
            f'<div class="kpi-value">{value}</div><div class="kpi-sub">{sub}</div></div>')


def team_lead_svg(leads):
    width, row_h, left, right = 560, 66, 130, 150
    plot_w = width - left - right
    vmax = max(float(r["eligible_active_pipeline_amount"]) for r in leads)
    height = row_h * len(leads) + 30
    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
             f'aria-label="Eligible and stale pipeline amount by team lead">']
    for i, r in enumerate(leads):
        y = 10 + i * row_h
        elig = float(r["eligible_active_pipeline_amount"])
        stale = float(r["stale_pipeline_amount"])
        w_e = plot_w * elig / vmax
        w_s = plot_w * stale / vmax
        missing = (f'{r["missing_amount_count"]} deal has no amount'
                   if r["missing_amount_count"] else "")
        parts.append(f'<text x="0" y="{y + 18}" class="axis-label strong">{esc(r["team_lead"])}</text>')
        parts.append(f'<text x="0" y="{y + 36}" class="axis-label">{r["eligible_opportunity_count"]} eligible opps</text>')
        if missing:
            parts.append(f'<text x="0" y="{y + 52}" class="axis-label missing-note">{missing}</text>')
        parts.append(f'<g><title>{esc(r["team_lead"])}: eligible {money(elig)}</title>'
                     f'<rect x="{left}" y="{y + 4}" width="{w_e:.1f}" height="18" rx="4" fill="{BLUE}"/></g>')
        parts.append(f'<g><title>{esc(r["team_lead"])}: stale {money(stale)}</title>'
                     f'<rect x="{left}" y="{y + 26}" width="{max(w_s, 1):.1f}" height="18" rx="4" fill="{ORANGE}"/></g>')
        parts.append(f'<text x="{left + w_e + 6:.1f}" y="{y + 18}" class="val">{money(elig)}</text>')
        parts.append(f'<text x="{left + w_s + 6:.1f}" y="{y + 40}" class="val">{money(stale)}</text>')
        parts.append(f'<text x="{width}" y="{y + 30}" text-anchor="end" class="rate">'
                     f'{float(r["stale_pipeline_rate"]):.0%}</text>')
        parts.append(f'<text x="{width}" y="{y + 46}" text-anchor="end" class="axis-label">stale rate</text>')
    parts.append("</svg>")
    return "".join(parts)


def stage_svg(stages):
    width, row_h, label_w = 560, 52, 100
    amt_w, gap = 230, 30
    day_x0 = label_w + amt_w + gap + 60
    day_w = width - day_x0 - 40
    amax = max(float(s["pipeline_amount"]) for s in stages)
    dmax = max(max(float(s["max_days_in_stage"]) for s in stages), STALE_DAYS) * 1.05
    height = row_h * len(stages) + 44
    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
             f'aria-label="Eligible pipeline by current stage with days in stage">']
    parts.append(f'<text x="{label_w}" y="12" class="axis-label">Pipeline amount (stale part in orange)</text>')
    parts.append(f'<text x="{day_x0 - 40}" y="12" class="axis-label">Median days (bar) · max (tick)</text>')
    thr_x = day_x0 + day_w * STALE_DAYS / dmax
    top, bottom = 22, 22 + row_h * len(stages)
    parts.append(f'<line x1="{thr_x:.1f}" x2="{thr_x:.1f}" y1="{top}" y2="{bottom}" class="threshold"/>')
    parts.append(f'<text x="{thr_x:.1f}" y="{bottom + 14}" text-anchor="middle" class="axis-label">{STALE_DAYS}-day stale line</text>')
    for i, s in enumerate(stages):
        y = top + i * row_h
        amt, stale = float(s["pipeline_amount"]), float(s["stale_amount"])
        fresh = amt - stale
        w_f = amt_w * fresh / amax
        w_s = amt_w * stale / amax
        med, mx = float(s["median_days_in_stage"]), float(s["max_days_in_stage"])
        parts.append(f'<text x="0" y="{y + 18}" class="axis-label strong">{esc(s["stage"])}</text>')
        parts.append(f'<text x="0" y="{y + 34}" class="axis-label">{s["opportunity_count"]} opps</text>')
        if w_f > 0:
            parts.append(f'<g><title>{esc(s["stage"])}: not stale {money(fresh)}</title>'
                         f'<rect x="{label_w}" y="{y + 8}" width="{w_f:.1f}" height="22" rx="4" fill="{BLUE}"/></g>')
        if w_s > 0:
            xs = label_w + w_f + (2 if w_f > 0 else 0)
            parts.append(f'<g><title>{esc(s["stage"])}: stale {money(stale)}</title>'
                         f'<rect x="{xs:.1f}" y="{y + 8}" width="{w_s:.1f}" height="22" rx="4" fill="{ORANGE}"/></g>')
        parts.append(f'<text x="{label_w + w_f + w_s + 6:.1f}" y="{y + 24}" class="val">{money(amt)}</text>')
        w_med = day_w * med / dmax
        x_max = day_x0 + day_w * mx / dmax
        colour = ORANGE if med > STALE_DAYS else BLUE
        parts.append(f'<g><title>{esc(s["stage"])}: median {med:.0f} d, avg {float(s["avg_days_in_stage"]):.0f} d, max {mx:.0f} d</title>'
                     f'<rect x="{day_x0}" y="{y + 12}" width="{w_med:.1f}" height="14" rx="4" fill="{colour}"/>'
                     f'<line x1="{x_max:.1f}" x2="{x_max:.1f}" y1="{y + 8}" y2="{y + 30}" class="maxtick"/></g>')
        parts.append(f'<text x="{day_x0 - 8}" y="{y + 24}" text-anchor="end" class="val">{med:.0f} d</text>')
    parts.append("</svg>")
    return "".join(parts)


def reason_chips(reason):
    labels = {"stale_stage": "Stale stage", "overdue_tasks": "Overdue tasks",
              "no_recent_follow_up": "No recent follow-up"}
    return "".join(f'<span class="chip chip-{r.strip()}">{labels.get(r.strip(), esc(r))}</span>'
                   for r in (reason or "").split(","))


def main() -> None:
    con = duckdb.connect(str(ROOT / "sales_pipeline.duckdb"), read_only=True)
    k = records(con, KPI_SQL)[0]
    leads = records(con, TEAM_LEAD_SQL)
    stages = records(con, STAGE_SQL)
    queue = records(con, QUEUE_SQL)
    excluded = records(con, EXCLUDED_ACTIVE_SQL)
    dq = records(con, DQ_SQL)[0]

    # ---- observations, computed from the data ----
    stale_sorted = sorted([q for q in queue if q["follow_up_reason"] and "stale_stage" in q["follow_up_reason"]],
                          key=lambda q: -(float(q["amount"] or 0)))
    top2 = stale_sorted[:2]
    top2_amt = sum(float(q["amount"]) for q in top2)
    stale_amt = float(k["stale_pipeline_amount"])
    overdue_rows = [q for q in queue if q["overdue_task_count"] > 0]
    overdue_amt = sum(float(q["amount"] or 0) for q in overdue_rows)
    excl_amt = sum(float(e["amount"] or 0) for e in excluded)
    excl_overdue = sum(1 for e in excluded if e["overdue_task_count"] > 0)

    obs_risk = (
        f'<b>{float(k["stale_pipeline_rate"]):.0%} of eligible active pipeline is stale</b> '
        f'({money(stale_amt)} of {money(k["eligible_active_pipeline_amount"])}, '
        f'{k["stale_opportunity_count"]} of {k["eligible_opportunity_count"]} deals). '
        f'The risk is concentrated: {esc(top2[0]["opportunity_name"])} ({money(top2[0]["amount"])}, '
        f'{top2[0]["days_in_current_stage"]} days in {esc(top2[0]["latest_stage"])}) and '
        f'{esc(top2[1]["opportunity_name"])} ({money(top2[1]["amount"])}, {top2[1]["days_in_current_stage"]} days in '
        f'{esc(top2[1]["latest_stage"])}) hold {top2_amt / stale_amt:.0%} of the stale value, and both have overdue tasks. '
        f'Outside the governed pipeline, {len(excluded)} more active-stage deals worth {money(excl_amt)} sit with owners '
        f'who are inactive, not on the roster, or not in a pipeline-owning role, so no queue chases them.'
    )
    obs_action = (
        f'<b>Start each weekly pipeline review from the follow-up queue.</b> First clear the '
        f'{len(overdue_rows)} deals with overdue tasks ({money(overdue_amt)}). Then re-assign the '
        f'{len(excluded)} active-stage deals ({money(excl_amt)}, {excl_overdue} with overdue tasks) to active '
        f'Sales Representatives or Managers, so they enter the eligible pipeline and its stale checks. '
        f'Also ask the CRM owner to fill in the missing amount on {dq["eligible_missing_amount"]} eligible deal, '
        f'which today counts as $0.'
    )

    kpis = "".join([
        kpi_tile("Eligible active pipeline", money(k["eligible_active_pipeline_amount"]),
                 f'{k["eligible_opportunity_count"]} opportunities', BLUE),
        kpi_tile("Stale pipeline amount", money(k["stale_pipeline_amount"]),
                 f"no stage change for &gt;{STALE_DAYS} days", ORANGE),
        kpi_tile("Stale pipeline rate", f'{float(k["stale_pipeline_rate"]):.1%}',
                 "stale amount / eligible amount", ORANGE),
        kpi_tile("Stale opportunities", f'{k["stale_opportunity_count"]}',
                 f'of {k["eligible_opportunity_count"]} eligible', ORANGE),
        kpi_tile("Pipeline requiring follow-up", money(k["pipeline_requiring_follow_up_amount"]),
                 f'{k["follow_up_opportunity_count"]} opportunities', RED),
        kpi_tile("Opps with overdue tasks", f'{k["overdue_task_opportunity_count"]}',
                 "open task past due date", RED),
    ])

    queue_rows = "".join(
        f'<tr><td><div class="opp">{esc(q["opportunity_name"])}</div><div class="muted">{esc(q["opportunity_id"])}</div></td>'
        f'<td class="nw">{esc(q["owner_name"])}</td><td class="nw">{esc(q["team_lead"])}</td><td>{esc(q["latest_stage"])}</td>'
        f'<td class="num">{money(q["amount"]) if q["amount"] is not None else "<span class=missing>missing</span>"}</td>'
        f'<td class="num{" hot" if q["days_in_current_stage"] > STALE_DAYS else ""}">{q["days_in_current_stage"]}</td>'
        f'<td class="num">{q["open_task_count"]}</td>'
        f'<td class="num{" hot" if q["overdue_task_count"] else ""}">{q["overdue_task_count"]}</td>'
        f'<td class="num">{"" if q["days_since_last_task_activity"] is None else q["days_since_last_task_activity"]}</td>'
        f'<td>{reason_chips(q["follow_up_reason"])}</td></tr>'
        for q in queue)

    excluded_rows = "".join(
        f'<tr><td>{esc(e["opportunity_name"])} <span class="muted">{esc(e["opportunity_id"])}</span></td>'
        f'<td>{esc(e["owner"])}</td><td>{esc(e["owner_role"] or "n/a")}</td><td>{esc(e["latest_stage"])}</td>'
        f'<td class="num">{money(e["amount"])}</td><td class="num">{e["days_in_current_stage"]}</td>'
        f'<td>{esc(e["eligibility_exclusion_reason"]).replace("_", " ")}</td></tr>'
        for e in excluded)

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sales Pipeline Follow-up Dashboard</title>
<style>
  :root {{
    --surface: #ffffff; --page: #f4f5f7; --text: #191919; --text-2: #5f6368; --rule: #e3e5e8;
    --blue: {BLUE}; --orange: {ORANGE}; --red: {RED};
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--page); color: var(--text);
         font: 13px/1.45 "Segoe UI", system-ui, -apple-system, Roboto, Arial, sans-serif; }}
  .wrap {{ max-width: 1240px; margin: 0 auto; padding: 22px 24px 28px; }}
  header {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 14px; }}
  h1 {{ font-size: 22px; margin: 0; letter-spacing: -0.2px; }}
  .meta {{ color: var(--text-2); font-size: 12px; text-align: right; }}
  .kpis {{ display: grid; grid-template-columns: repeat(6, 1fr); gap: 10px; margin-bottom: 12px; }}
  .kpi {{ position: relative; background: var(--surface); border: 1px solid var(--rule); border-radius: 8px;
          padding: 12px 14px 12px 18px; }}
  .kpi-accent {{ position: absolute; left: 0; top: 10px; bottom: 10px; width: 4px; border-radius: 0 4px 4px 0; }}
  .kpi-label {{ color: var(--text-2); font-size: 12px; font-weight: 600; }}
  .kpi-value {{ font-size: 26px; font-weight: 700; margin: 2px 0; font-variant-numeric: tabular-nums; }}
  .kpi-sub {{ color: var(--text-2); font-size: 11.5px; }}
  .grid2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 12px; }}
  .panel {{ background: var(--surface); border: 1px solid var(--rule); border-radius: 8px; padding: 14px 16px; }}
  .panel h2 {{ font-size: 14px; margin: 0 0 2px; }}
  .panel .desc {{ color: var(--text-2); font-size: 12px; margin: 0 0 10px; }}
  .legend {{ display: flex; gap: 14px; font-size: 12px; color: var(--text-2); margin-bottom: 6px; }}
  .sw {{ display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 5px; vertical-align: -1px; }}
  svg text {{ font-family: inherit; }}
  .axis-label {{ font-size: 11.5px; fill: var(--text-2); }}
  .axis-label.strong {{ fill: var(--text); font-weight: 600; font-size: 12.5px; }}
  .val {{ font-size: 12px; fill: var(--text); font-variant-numeric: tabular-nums; }}
  .rate {{ font-size: 18px; font-weight: 700; fill: var(--text); }}
  .threshold {{ stroke: var(--text-2); stroke-dasharray: 3 3; stroke-width: 1; }}
  .maxtick {{ stroke: var(--text); stroke-width: 2; }}
  table {{ width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }}
  th {{ text-align: left; font-size: 11.5px; color: var(--text-2); font-weight: 600; padding: 6px 8px;
        border-bottom: 1px solid var(--rule); white-space: nowrap; }}
  td {{ padding: 7px 8px; border-bottom: 1px solid var(--rule); vertical-align: middle; }}
  tr:last-child td {{ border-bottom: 0; }}
  th.num, td.num {{ text-align: right; }}
  td.hot {{ color: var(--red); font-weight: 700; }}
  .opp {{ font-weight: 600; }}
  .muted {{ color: var(--text-2); font-size: 11.5px; }}
  .missing {{ color: var(--red); font-style: italic; }}
  .missing-note {{ fill: var(--red); }}
  td.nw {{ white-space: nowrap; }}
  .chip {{ display: inline-block; font-size: 11px; padding: 1px 7px; border-radius: 10px; margin: 1px 4px 1px 0;
           border: 1px solid; white-space: nowrap; }}
  .chip-stale_stage {{ color: #9a3d0c; border-color: var(--orange); background: #fff3ec; }}
  .chip-overdue_tasks {{ color: var(--red); border-color: var(--red); background: #fdecec; }}
  .chip-no_recent_follow_up {{ color: #3d4650; border-color: #9aa3ad; background: #f1f3f5; }}
  .obs {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 12px; }}
  .obs .panel {{ border-left: 4px solid var(--orange); }}
  .obs .panel.action {{ border-left-color: var(--blue); }}
  .obs p {{ margin: 4px 0 0; font-size: 13px; }}
  footer {{ color: var(--text-2); font-size: 11.5px; margin-top: 10px; }}
  /* One-page PDF: page sized to the dashboard so it prints as a single sheet. */
  @page {{ size: 1300px 1660px; margin: 0; }}
  @media print {{ body {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }} }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>Sales Pipeline Follow-up</h1>
      <div class="muted">Active opportunities that need a follow-up, by team lead, stage and owner</div>
    </div>
    <div class="meta">Reporting date <b>{k["reporting_date"]}</b><br>
      Source: dbt model <code>fct_sales_pipeline_health</code> · KPIs = dbt Semantic Layer metric definitions</div>
  </header>

  <section class="kpis">{kpis}</section>

  <section class="obs">
    <div class="panel"><h2>Pattern / risk</h2><p>{obs_risk}</p></div>
    <div class="panel action"><h2>Recommended action for Sales Operations</h2><p>{obs_action}</p></div>
  </section>

  <section class="grid2">
    <div class="panel">
      <h2>Team-lead comparison</h2>
      <p class="desc">Eligible active pipeline vs stale pipeline amount, and stale pipeline rate</p>
      <div class="legend"><span><i class="sw" style="background:{BLUE}"></i>Eligible active pipeline</span>
        <span><i class="sw" style="background:{ORANGE}"></i>Stale pipeline</span></div>
      {team_lead_svg(leads)}
    </div>
    <div class="panel">
      <h2>Pipeline bottleneck by current stage</h2>
      <p class="desc">Eligible active pipeline only. Bars right of the dashed line are past the {STALE_DAYS}-day stale threshold.</p>
      <div class="legend"><span><i class="sw" style="background:{BLUE}"></i>Not stale</span>
        <span><i class="sw" style="background:{ORANGE}"></i>Stale</span></div>
      {stage_svg(stages)}
    </div>
  </section>

  <section class="panel" style="margin-bottom:12px">
    <h2>Follow-up queue ({len(queue)} opportunities, {money(k["pipeline_requiring_follow_up_amount"])})</h2>
    <p class="desc">Eligible opportunities that are stale, have overdue tasks, or have no follow-up activity in the last 14 days. Sorted by overdue tasks, then amount.</p>
    <table>
      <thead><tr><th>Opportunity</th><th>Owner</th><th>Team lead</th><th>Stage</th><th class="num">Amount</th>
        <th class="num">Days in stage</th><th class="num">Open tasks</th><th class="num">Overdue tasks</th>
        <th class="num">Days since task activity</th><th>Why follow-up is required</th></tr></thead>
      <tbody>{queue_rows}</tbody>
    </table>
  </section>

  <section class="panel">
    <h2>Active-stage deals outside the eligible pipeline ({len(excluded)}, {money(excl_amt)})</h2>
    <p class="desc">In an active stage but excluded by the owner rules, so they are not in the KPIs or the queue above.</p>
    <table>
      <thead><tr><th>Opportunity</th><th>Owner</th><th>Owner role</th><th>Stage</th><th class="num">Amount</th>
        <th class="num">Days in stage</th><th>Exclusion reason</th></tr></thead>
      <tbody>{excluded_rows}</tbody>
    </table>
  </section>

  <footer>
    Data quality, as of this run: {dq["total_opportunities"]} opportunities in the CRM extract; {dq["test_records"]} test record excluded;
    {dq["unknown_stage"]} opportunity in a stage outside the business map counted as <i>unknown</i>; {dq["owner_not_on_roster"]} owner id not on the
    sales roster; {dq["eligible_missing_amount"]} eligible opportunity without an amount (counted, adds $0); {dq["orphan_tasks"]} tasks without an opportunity ignored.
    Stale = eligible and last stage change &gt;{STALE_DAYS} days before the reporting date. Recent follow-up = task completed in the last 14 days
    (or, with no completed task, a task created in the last 14 days).
  </footer>
</div>
</body>
</html>
"""
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(page, encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
