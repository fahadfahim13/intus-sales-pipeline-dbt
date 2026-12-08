"""Build the one-page Sales Pipeline Follow-up dashboard (dashboard/index.html).

Reads fct_sales_pipeline_health from the local DuckDB file produced by `dbt build` and
writes a single self-contained HTML file (inline CSS + inline SVG, no network calls).
Every number and every sentence in the observations is computed from the mart; the
reporting date comes from the mart and the thresholds from the dbt manifest.
Run: python scripts/build_dashboard.py
"""

import html
from decimal import ROUND_HALF_UP, Decimal

from dashboard_queries import DQ_SQL, EXCLUDED_ACTIVE_SQL, KPI_SQL, QUEUE_SQL, STAGE_SQL, TEAM_LEAD_SQL
from project_settings import ROOT, connect, rule_params

OUT = ROOT / "dashboard" / "index.html"

BLUE = "#257de0"     # categorical slot 1: fresh (not stale) eligible pipeline
ORANGE = "#f47230"   # categorical slot 2: stale pipeline
RED = "#c62828"      # status: critical (overdue)
ROLE_ABBREVIATIONS = {"Account Executive": "AE", "Sales Development Representative": "SDR"}


def money(v) -> str:
    if v is None:
        return "n/a"
    v = float(v)
    if abs(v) >= 1_000_000:
        return f"${v / 1_000_000:.2f}M"
    if abs(v) >= 1_000:
        return f"${v / 1_000:,.0f}K"
    return f"${v:,.0f}"


def days(v) -> str:
    """Whole number when whole, else one decimal rounded half up (12.5 stays 12.5)."""
    d = Decimal(str(v))
    if d == d.to_integral_value():
        return str(int(d))
    return str(d.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def plural(n, word, plural_word=None) -> str:
    return f"{n} {word if n == 1 else (plural_word or word + 's')}"


def share_words(x: float) -> str:
    return "half" if abs(x - 0.5) < 0.005 else f"{x:.0%}"


def esc(v) -> str:
    return html.escape("" if v is None else str(v))


def records(con, sql):
    rel = con.sql(sql)
    cols = rel.columns
    return [dict(zip(cols, row)) for row in rel.fetchall()]


def total(rows, key="amount") -> float:
    return sum(float(r[key] or 0) for r in rows)


def kpi_tile(label, value, sub, accent=None):
    bar = f'<span class="kpi-accent" style="background:{accent}"></span>' if accent else ""
    return (f'<div class="kpi">{bar}<div class="kpi-label">{esc(label)}</div>'
            f'<div class="kpi-value">{value}</div><div class="kpi-sub">{sub}</div></div>')


def team_lead_svg(leads):
    width, row_h, left, right, top = 560, 66, 130, 120, 22
    plot_w = width - left - right
    vmax = max(float(r["eligible_active_pipeline_amount"]) for r in leads)
    height = top + row_h * len(leads) + 10
    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
             f'aria-label="Eligible and stale pipeline amount by team lead">',
             f'<text x="{width}" y="12" text-anchor="end" class="axis-label">Stale rate (by amount)</text>']
    for i, r in enumerate(leads):
        y = top + i * row_h
        elig = float(r["eligible_active_pipeline_amount"])
        stale = float(r["stale_pipeline_amount"])
        w_e = plot_w * elig / vmax
        w_s = plot_w * stale / vmax
        n_elig, n_stale = r["eligible_opportunity_count"], r["stale_opportunity_count"]
        parts.append(f'<text x="0" y="{y + 18}" class="axis-label strong">{esc(r["team_lead"])}</text>')
        parts.append(f'<text x="0" y="{y + 36}" class="axis-label">{plural(n_elig, "eligible opp")}</text>')
        if r["missing_amount_count"]:
            parts.append(f'<text x="0" y="{y + 52}" class="axis-label missing-note">'
                         f'{plural(r["missing_amount_count"], "deal has", "deals have")} no amount</text>')
        parts.append(f'<g><title>{esc(r["team_lead"])}: eligible {money(elig)}</title>'
                     f'<rect x="{left}" y="{y + 4}" width="{w_e:.1f}" height="18" rx="4" fill="{BLUE}"/></g>')
        parts.append(f'<g><title>{esc(r["team_lead"])}: stale {money(stale)}</title>'
                     f'<rect x="{left}" y="{y + 26}" width="{max(w_s, 1):.1f}" height="18" rx="4" fill="{ORANGE}"/></g>')
        parts.append(f'<text x="{left + w_e + 6:.1f}" y="{y + 18}" class="val">{money(elig)}</text>')
        parts.append(f'<text x="{left + w_s + 6:.1f}" y="{y + 40}" class="val">{money(stale)}</text>')
        parts.append(f'<text x="{width}" y="{y + 26}" text-anchor="end" class="rate">'
                     f'{float(r["stale_pipeline_rate"]):.0%}</text>')
        parts.append(f'<text x="{width}" y="{y + 43}" text-anchor="end" class="axis-label">'
                     f'({n_stale} of {plural(n_elig, "deal")})</text>')
    parts.append("</svg>")
    return "".join(parts)


def stage_svg(stages, stale_days):
    width, row_h, label_w = 560, 52, 100
    amt_w, gap = 230, 30
    day_x0 = label_w + amt_w + gap + 60
    day_w = width - day_x0 - 40
    amax = max(float(s["pipeline_amount"]) for s in stages)
    dmax = max(max(float(s["max_days_in_stage"]) for s in stages), stale_days) * 1.05
    height = row_h * len(stages) + 44
    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
             f'aria-label="Eligible pipeline by current stage with days in stage">']
    parts.append(f'<text x="{label_w}" y="12" class="axis-label">Pipeline amount (stale part in orange)</text>')
    parts.append(f'<text x="{width}" y="12" text-anchor="end" class="axis-label">'
                 f'Days in stage: median bar, longest deal tick</text>')
    thr_x = day_x0 + day_w * stale_days / dmax
    top, bottom = 22, 22 + row_h * len(stages)
    parts.append(f'<line x1="{thr_x:.1f}" x2="{thr_x:.1f}" y1="{top}" y2="{bottom}" class="threshold"/>')
    parts.append(f'<text x="{thr_x:.1f}" y="{bottom + 14}" text-anchor="middle" class="axis-label">'
                 f'{stale_days}-day stale line</text>')
    for i, s in enumerate(stages):
        y = top + i * row_h
        amt, stale = float(s["pipeline_amount"]), float(s["stale_amount"])
        fresh = amt - stale
        w_f = amt_w * fresh / amax
        w_s = amt_w * stale / amax
        med, mx = float(s["median_days_in_stage"]), float(s["max_days_in_stage"])
        parts.append(f'<text x="0" y="{y + 18}" class="axis-label strong">{esc(s["stage"])}</text>')
        parts.append(f'<text x="0" y="{y + 34}" class="axis-label">{plural(s["opportunity_count"], "opp")}</text>')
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
        colour = ORANGE if med > stale_days else BLUE
        parts.append(f'<g><title>{esc(s["stage"])}: median {days(med)} d, '
                     f'avg {days(round(float(s["avg_days_in_stage"]), 1))} d, longest {days(mx)} d</title>'
                     f'<rect x="{day_x0}" y="{y + 12}" width="{w_med:.1f}" height="14" rx="4" fill="{colour}"/>'
                     f'<line x1="{x_max:.1f}" x2="{x_max:.1f}" y1="{y + 8}" y2="{y + 30}" class="maxtick"/></g>')
        parts.append(f'<text x="{day_x0 - 8}" y="{y + 24}" text-anchor="end" class="val">{days(med)} d</text>')
    parts.append("</svg>")
    return "".join(parts)


def reason_chips(reason):
    labels = {"stale_stage": "Stale stage", "overdue_tasks": "Overdue tasks",
              "no_recent_follow_up": "No recent follow-up"}
    return "".join(f'<span class="chip chip-{r.strip()}">{labels.get(r.strip(), esc(r))}</span>'
                   for r in (reason or "").split(","))


def pattern_text(k, stages, queue):
    """One pattern: the stage holding the most stale value, and the deals that dominate it."""
    eligible_amt = float(k["eligible_active_pipeline_amount"])
    stale_amt = float(k["stale_pipeline_amount"])
    worst = max(stages, key=lambda s: float(s["stale_amount"]))
    w_amt, w_stale = float(worst["pipeline_amount"]), float(worst["stale_amount"])
    stale_part = ("is all stale" if w_stale == w_amt
                  else f"has {money(w_stale)} stale")
    top2 = sorted((q for q in queue if q["is_stale"]), key=lambda q: -float(q["amount"] or 0))[:2]
    overdue_in_top2 = sum(1 for q in top2 if q["overdue_task_count"] > 0)
    overdue_words = {2: "both have overdue tasks", 1: "one of them has overdue tasks",
                     0: "neither has overdue tasks"}[overdue_in_top2]
    return (
        f'<b>Deals stall at {esc(worst["stage"])}:</b> {money(w_amt)}, '
        f'{share_words(w_amt / eligible_amt)} the eligible pipeline, {stale_part} '
        f'(median {days(worst["median_days_in_stage"])} days in stage). '
        f'Two deals, {esc(top2[0]["opportunity_name"])} ({money(top2[0]["amount"])}) and '
        f'{esc(top2[1]["opportunity_name"])} ({money(top2[1]["amount"])}), hold '
        f'{total(top2) / stale_amt:.0%} of the stale value, and {overdue_words}.'
    )


def action_text(k, excluded):
    reassign = [e for e in excluded
                if e["eligibility_exclusion_reason"] in ("owner_inactive", "owner_not_on_roster")]
    role_gap = [e for e in excluded if e["eligibility_exclusion_reason"] == "owner_role_not_eligible"]
    roles = "/".join(sorted({ROLE_ABBREVIATIONS.get(e["owner_role"], e["owner_role"]) for e in role_gap}))
    reassign_ids = ", ".join(sorted(e["opportunity_id"] for e in reassign))
    n_overdue = k["overdue_task_opportunity_count"]
    return (
        f'<b>Clear the {plural(n_overdue, "deal")} with overdue tasks '
        f'({money(k["overdue_task_pipeline_amount"])}) this week.</b> '
        f'Re-assign the {plural(len(reassign), "deal")} whose owner is inactive or not on the roster '
        f'({money(total(reassign))}: {reassign_ids}). '
        f'Get a Sales Ops ruling on whether {roles}-owned deals ({money(total(role_gap))}) '
        f'belong in the pipeline.'
    )


def main() -> None:
    con = connect()
    params = rule_params(con)
    stale_days = params["stale_threshold_days"]
    recent_days = params["recent_follow_up_window_days"]
    k = records(con, KPI_SQL)[0]
    leads = records(con, TEAM_LEAD_SQL)
    stages = records(con, STAGE_SQL)
    queue = records(con, QUEUE_SQL)
    excluded = records(con, EXCLUDED_ACTIVE_SQL)
    dq = records(con, DQ_SQL)[0]

    n_elig, n_stale = k["eligible_opportunity_count"], k["stale_opportunity_count"]
    kpis = "".join([
        kpi_tile("Eligible active pipeline", money(k["eligible_active_pipeline_amount"]),
                 plural(n_elig, "opportunity", "opportunities"), BLUE),
        kpi_tile("Stale pipeline amount", money(k["stale_pipeline_amount"]),
                 f"no stage change for &gt;{stale_days} days", ORANGE),
        kpi_tile("Stale pipeline rate", f'{float(k["stale_pipeline_rate"]):.1%}',
                 f"stale amount / eligible amount<br>{n_stale} of {plural(n_elig, 'deal')}", ORANGE),
        kpi_tile("Stale opportunities", f"{n_stale}", f"of {n_elig} eligible", ORANGE),
        kpi_tile("Opportunities with overdue tasks",
                 f'{k["overdue_task_opportunity_count"]}'
                 f'<span class="kpi-value-2">{money(k["overdue_task_pipeline_amount"])}</span>',
                 "open task past its due date", RED),
    ])
    # Only stated when it holds: stale deals always require follow-up by definition; here the
    # reverse also holds, which is why there is no separate "requiring follow-up" tile.
    kpi_note = ""
    if k["follow_up_not_stale_count"] == 0:
        kpi_note = (f'<p class="kpi-note">Every stale deal also requires follow-up in this snapshot, and no other '
                    f'deal does: pipeline requiring follow-up = stale amount '
                    f'({money(k["pipeline_requiring_follow_up_amount"])}, '
                    f'{plural(k["follow_up_opportunity_count"], "deal")}).</p>')

    def basis_cell(q):
        if q["days_since_follow_up_basis"] is None:
            return "none"
        star = "*" if q["follow_up_basis_type"] == "task_created" else ""
        return f'{q["days_since_follow_up_basis"]}<span class="star">{star}</span>'

    queue_rows = "".join(
        f'<tr><td class="nw"><div class="opp">{esc(q["opportunity_name"])}</div><div class="muted">{esc(q["opportunity_id"])}</div></td>'
        f'<td class="nw">{esc(q["owner_name"])}</td><td class="nw">{esc(q["team_lead"])}</td><td>{esc(q["latest_stage"])}</td>'
        f'<td class="num">{money(q["amount"]) if q["amount"] is not None else "<span class=missing>missing</span>"}</td>'
        f'<td class="num{" hot" if q["days_in_current_stage"] > stale_days else ""}">{q["days_in_current_stage"]}</td>'
        f'<td class="num">{q["open_task_count"]}</td>'
        f'<td class="num{" hot" if q["overdue_task_count"] else ""}">{q["overdue_task_count"]}</td>'
        f'<td class="num{"" if q["days_since_follow_up_basis"] is not None and q["days_since_follow_up_basis"] <= recent_days else " hot"}">{basis_cell(q)}</td>'
        f'<td class="num">{"" if q["days_since_last_task_activity"] is None else q["days_since_last_task_activity"]}</td>'
        f'<td class="why">{reason_chips(q["follow_up_reason"])}</td></tr>'
        for q in queue)

    excl_amt = total(excluded)
    excl_overdue = sum(1 for e in excluded if e["overdue_task_count"] > 0)
    excluded_rows = "".join(
        f'<tr><td>{esc(e["opportunity_name"])} <span class="muted">{esc(e["opportunity_id"])}</span></td>'
        f'<td>{esc(e["owner"])}</td><td>{esc(e["owner_role"] or "n/a")}</td><td>{esc(e["latest_stage"])}</td>'
        f'<td class="num">{money(e["amount"])}</td><td class="num">{e["days_in_current_stage"]}</td>'
        f'<td class="num{" hot" if e["overdue_task_count"] else ""}">{e["overdue_task_count"]}</td>'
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
  .wrap {{ max-width: 1240px; margin: 0 auto; padding: 22px 24px 24px; }}
  header {{ display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 14px; }}
  h1 {{ font-size: 22px; margin: 0; letter-spacing: -0.2px; }}
  .meta {{ color: var(--text-2); font-size: 12px; text-align: right; }}
  .kpis {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 10px; }}
  .kpi {{ position: relative; background: var(--surface); border: 1px solid var(--rule); border-radius: 8px;
          padding: 12px 14px 12px 18px; }}
  .kpi-accent {{ position: absolute; left: 0; top: 10px; bottom: 10px; width: 4px; border-radius: 0 4px 4px 0; }}
  .kpi-label {{ color: var(--text-2); font-size: 12px; font-weight: 600; }}
  .kpi-value {{ font-size: 26px; font-weight: 700; margin: 2px 0; font-variant-numeric: tabular-nums; }}
  .kpi-value-2 {{ font-size: 18px; font-weight: 600; color: var(--text-2); margin-left: 10px; }}
  .kpi-sub {{ color: var(--text-2); font-size: 11.5px; }}
  .kpi-note {{ color: var(--text-2); font-size: 12px; margin: 6px 2px 12px; }}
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
        border-bottom: 1px solid var(--rule); white-space: nowrap; vertical-align: bottom; }}
  th.num {{ white-space: normal; width: 60px; }}
  th.wrap {{ white-space: nowrap; width: auto; }}
  td.why {{ width: 250px; }}
  .star {{ display: inline-block; width: 7px; text-align: left; }}
  td {{ padding: 7px 8px; border-bottom: 1px solid var(--rule); vertical-align: middle; }}
  tr:last-child td {{ border-bottom: 0; }}
  th.num, td.num {{ text-align: right; }}
  td.hot {{ color: var(--red); font-weight: 700; }}
  .opp {{ font-weight: 600; }}
  .muted {{ color: var(--text-2); font-size: 11.5px; }}
  .missing {{ color: var(--red); font-style: italic; }}
  .missing-note {{ fill: var(--red); }}
  td.nw {{ white-space: nowrap; }}
  .footnote {{ color: var(--text-2); font-size: 11.5px; margin: 8px 0 0; }}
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
  @page {{ size: 1300px 1760px; margin: 0; }}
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
  {kpi_note or '<div style="height:12px"></div>'}

  <section class="obs">
    <div class="panel"><h2>Pattern / risk</h2><p>{pattern_text(k, stages, queue)}</p></div>
    <div class="panel action"><h2>Recommended action for Sales Operations</h2><p>{action_text(k, excluded)}</p></div>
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
      <p class="desc">Eligible active pipeline only. Bars right of the dashed line are past the {stale_days}-day stale threshold.</p>
      <div class="legend"><span><i class="sw" style="background:{BLUE}"></i>Not stale</span>
        <span><i class="sw" style="background:{ORANGE}"></i>Stale</span></div>
      {stage_svg(stages, stale_days)}
    </div>
  </section>

  <section class="panel" style="margin-bottom:12px">
    <h2>Follow-up queue ({plural(len(queue), "opportunity", "opportunities")}, {money(k["pipeline_requiring_follow_up_amount"])})</h2>
    <p class="desc">Eligible opportunities that are stale, have overdue tasks, or have no follow-up in the last {recent_days} days.
      Sorted: overdue tasks first, then deal size.</p>
    <table>
      <thead><tr><th>Opportunity</th><th>Owner</th><th>Team lead</th><th>Stage</th><th class="num">Amount</th>
        <th class="num">Days in stage</th><th class="num">Open tasks</th><th class="num">Overdue tasks</th>
        <th class="num wrap">Days since last<br>completed task*</th><th class="num wrap">Days since last<br>task activity</th>
        <th>Why follow-up is required</th></tr></thead>
      <tbody>{queue_rows}</tbody>
    </table>
    <p class="footnote">* Or since the latest task was created, if none is completed (value marked *). This drives the
      recent follow-up rule (red = more than {recent_days} days). Last task activity = latest task created or completed.</p>
  </section>

  <section class="panel">
    <h2>Active-stage deals outside the eligible pipeline ({len(excluded)}, {money(excl_amt)})</h2>
    <p class="desc">Governance gap: {plural(len(excluded), "deal")} worth {money(excl_amt)} sit in active stages but fail the owner
      rules, so they are not in the KPIs and no follow-up queue covers them ({excl_overdue} with overdue tasks).</p>
    <table>
      <thead><tr><th>Opportunity</th><th>Owner</th><th>Owner role</th><th>Stage</th><th class="num">Amount</th>
        <th class="num">Days in stage</th><th class="num">Overdue tasks</th><th>Exclusion reason</th></tr></thead>
      <tbody>{excluded_rows}</tbody>
    </table>
  </section>

  <footer>
    Data quality, as of this run: {plural(dq["total_opportunities"], "opportunity", "opportunities")} in the CRM extract;
    {plural(dq["test_records"], "test record")} excluded; {plural(dq["unknown_stage"], "opportunity", "opportunities")} in a stage outside
    the business map counted as <i>unknown</i>; {plural(dq["owner_not_on_roster"], "owner id")} not on the sales roster;
    {plural(dq["eligible_missing_amount"], "eligible opportunity", "eligible opportunities")} without an amount (counted, adds $0);
    {plural(dq["orphan_tasks"], "task")} without an opportunity ignored.
    Stale = eligible and last stage change &gt;{stale_days} days before the reporting date. Recent follow-up = task completed in
    the last {recent_days} days (or, with no completed task, a task created in the last {recent_days} days).
  </footer>
</div>
</body>
</html>
"""
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(page, encoding="utf-8", newline="\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
