"""SQL the dashboard runs against fct_sales_pipeline_health.

Each KPI uses exactly the filter of the semantic-layer metric of the same name
(models/marts/sales/_sales__models.yml), so dashboard and Semantic Layer agree.
`median` is available on both DuckDB and Redshift.
"""

from project_settings import MART, STAGING_SCHEMA

KPI_SQL = f"""
select
    sum(case when is_eligible_active then amount end)                          as eligible_active_pipeline_amount,
    count(case when is_eligible_active then opportunity_id end)                as eligible_opportunity_count,
    sum(case when is_stale then amount end)                                    as stale_pipeline_amount,
    count(case when is_stale then opportunity_id end)                          as stale_opportunity_count,
    sum(case when is_stale then amount end)
        / sum(case when is_eligible_active then amount end)                    as stale_pipeline_rate,
    sum(case when requires_follow_up then amount end)                          as pipeline_requiring_follow_up_amount,
    count(case when requires_follow_up then opportunity_id end)                as follow_up_opportunity_count,
    count(case when requires_follow_up and not is_stale then opportunity_id end)
                                                                               as follow_up_not_stale_count,
    count(case when is_eligible_active and has_overdue_tasks then opportunity_id end)
                                                                               as overdue_task_opportunity_count,
    sum(case when is_eligible_active and has_overdue_tasks then amount end)    as overdue_task_pipeline_amount,
    max(reporting_date)                                                        as reporting_date
from {MART}
"""

TEAM_LEAD_SQL = f"""
select
    team_lead,
    sum(amount)                                                     as eligible_active_pipeline_amount,
    count(*)                                                        as eligible_opportunity_count,
    coalesce(sum(case when is_stale then amount end), 0)            as stale_pipeline_amount,
    count(case when is_stale then 1 end)                            as stale_opportunity_count,
    coalesce(sum(case when is_stale then amount end), 0) / sum(amount) as stale_pipeline_rate,
    coalesce(sum(case when requires_follow_up then amount end), 0)  as pipeline_requiring_follow_up_amount,
    count(case when requires_follow_up then 1 end)                  as follow_up_opportunity_count,
    count(case when is_amount_missing then 1 end)                   as missing_amount_count
from {MART}
where is_eligible_active
group by team_lead
order by stale_pipeline_amount desc
"""

STAGE_SQL = f"""
select
    latest_stage                                                    as stage,
    min(latest_stage_sort_order)                                    as sort_order,
    count(*)                                                        as opportunity_count,
    count(case when is_stale then 1 end)                            as stale_opportunity_count,
    coalesce(sum(amount), 0)                                        as pipeline_amount,
    coalesce(sum(case when is_stale then amount end), 0)            as stale_amount,
    avg(days_in_current_stage)                                      as avg_days_in_stage,
    median(days_in_current_stage)                                   as median_days_in_stage,
    max(days_in_current_stage)                                      as max_days_in_stage
from {MART}
where is_eligible_active
group by latest_stage
order by sort_order
"""

QUEUE_SQL = f"""
select
    opportunity_id,
    opportunity_name,
    owner_name,
    team_lead,
    latest_stage,
    amount,
    is_stale,
    days_in_current_stage,
    open_task_count,
    overdue_task_count,
    days_since_follow_up_basis,
    follow_up_basis_type,
    days_since_last_task_activity,
    follow_up_reason
from {MART}
where requires_follow_up
order by overdue_task_count desc, coalesce(amount, 0) desc
"""

EXCLUDED_ACTIVE_SQL = f"""
select
    opportunity_id,
    opportunity_name,
    coalesce(owner_name, owner_id || ' (not on roster)') as owner,
    owner_role,
    latest_stage,
    amount,
    days_in_current_stage,
    overdue_task_count,
    eligibility_exclusion_reason
from {MART}
where not is_eligible_active
  and not is_test_record
  and eligibility_exclusion_reason <> 'pipeline_not_active'
order by amount desc
"""

DQ_SQL = f"""
select
    count(*)                                                             as total_opportunities,
    count(case when is_test_record then 1 end)                           as test_records,
    count(case when is_amount_missing and is_eligible_active then 1 end) as eligible_missing_amount,
    count(case when pipeline_category = 'unknown' then 1 end)            as unknown_stage,
    count(case when not is_owner_on_roster then 1 end)                   as owner_not_on_roster,
    (select count(*) from {STAGING_SCHEMA}.stg_crm__tasks where is_orphan_task) as orphan_tasks
from {MART}
"""
