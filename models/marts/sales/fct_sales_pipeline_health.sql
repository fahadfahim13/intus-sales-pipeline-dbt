-- Grain: one row per CRM opportunity (every opportunity in the source, including test,
-- closed and ineligible ones, so the mart reconciles 1:1 to the CRM). Eligibility, stale
-- and follow-up flags are evaluated as of the `reporting_date` var.
{%- set stale_days = var('stale_threshold_days') %}
{%- set recent_days = var('recent_follow_up_window_days') %}

with opportunities as (

    select * from {{ ref('stg_crm__opportunities') }}

),

sales_people as (

    select * from {{ ref('stg_crm__sales_people') }}

),

current_stage as (

    select * from {{ ref('int_opportunity_current_stage') }}

),

task_activity as (

    select * from {{ ref('int_opportunity_task_activity') }}

),

joined as (

    select
        opportunities.opportunity_id,
        opportunities.opportunity_name,
        opportunities.owner_id,
        sales_people.employee_name                               as owner_name,
        sales_people.role                                        as owner_role,
        -- An owner missing from the roster cannot be confirmed active -> false.
        coalesce(sales_people.is_active, false)                  as owner_is_active,
        sales_people.team_lead,
        sales_people.employee_id is not null                     as is_owner_on_roster,
        coalesce(sales_people.is_pipeline_owner_role, false)     as is_owner_role_eligible,

        current_stage.latest_stage,
        coalesce(current_stage.pipeline_category, 'unknown')     as pipeline_category,
        current_stage.latest_stage_sort_order,
        current_stage.latest_stage_changed_at,
        coalesce(current_stage.stage_change_count, 0)            as stage_change_count,
        coalesce(current_stage.has_stage_timestamp_tie, false)   as has_stage_timestamp_tie,

        opportunities.amount,
        opportunities.amount is null                             as is_amount_missing,
        opportunities.created_at,
        cast(opportunities.created_at as date)                   as created_date,
        coalesce(opportunities.is_test_record, false)            as is_test_record,

        coalesce(task_activity.task_count, 0)                    as task_count,
        coalesce(task_activity.open_task_count, 0)               as open_task_count,
        coalesce(task_activity.overdue_task_count, 0)            as overdue_task_count,
        coalesce(task_activity.completed_task_count, 0)          as completed_task_count,
        task_activity.last_task_completed_at,
        task_activity.last_task_created_at,
        task_activity.follow_up_basis_at,
        task_activity.follow_up_basis_type,
        task_activity.last_task_activity_at

    from opportunities
    left join sales_people
        on opportunities.owner_id = sales_people.employee_id
    left join current_stage
        on opportunities.opportunity_id = current_stage.opportunity_id
    left join task_activity
        on opportunities.opportunity_id = task_activity.opportunity_id

),

measured as (

    select
        *,
        {{ days_between('latest_stage_changed_at', reporting_date()) }}  as days_in_current_stage,
        {{ days_between('follow_up_basis_at', reporting_date()) }}       as days_since_follow_up_basis,
        {{ days_between('last_task_activity_at', reporting_date()) }}    as days_since_last_task_activity,

        -- Primary (first failing) reason an opportunity is excluded from the active pipeline.
        case
            when is_test_record then 'test_record'
            when not is_owner_on_roster then 'owner_not_on_roster'
            when not owner_is_active then 'owner_inactive'
            when not is_owner_role_eligible then 'owner_role_not_eligible'
            when pipeline_category <> 'active' then 'pipeline_not_active'
        end                                                      as eligibility_exclusion_reason

    from joined

),

flagged as (

    select
        *,
        eligibility_exclusion_reason is null                     as is_eligible_active,

        eligibility_exclusion_reason is null
            and days_in_current_stage > {{ stale_days }}         as is_stale,

        -- Recent follow-up: follow-up basis (latest completion, else latest task creation)
        -- falls within the last N days. No tasks at all = no recent follow-up.
        coalesce(days_since_follow_up_basis <= {{ recent_days }}, false)
                                                                 as has_recent_follow_up

    from measured

),

follow_up as (

    select
        *,
        is_eligible_active
            and (is_stale or overdue_task_count > 0 or not has_recent_follow_up)
                                                                 as requires_follow_up,

        -- Every triggering condition, comma separated (null when no follow-up is required).
        case
            when is_eligible_active then
                nullif(
                    rtrim(
                        case when is_stale then 'stale_stage, ' else '' end
                        || case when overdue_task_count > 0 then 'overdue_tasks, ' else '' end
                        || case when not has_recent_follow_up then 'no_recent_follow_up, ' else '' end,
                        ', '
                    ),
                    ''
                )
        end                                                      as follow_up_reason

    from flagged

)

select
    -- identifiers
    opportunity_id,
    opportunity_name,

    -- ownership
    owner_id,
    owner_name,
    owner_role,
    owner_is_active,
    team_lead,
    is_owner_on_roster,

    -- stage
    latest_stage,
    latest_stage_sort_order,
    pipeline_category,
    latest_stage_changed_at,
    days_in_current_stage,
    stage_change_count,
    has_stage_timestamp_tie,

    -- value and dates
    amount,
    is_amount_missing,
    created_at,
    created_date,

    -- eligibility and staleness
    is_test_record,
    is_eligible_active,
    eligibility_exclusion_reason,
    is_stale,

    -- tasks and follow-up
    task_count,
    open_task_count,
    overdue_task_count,
    overdue_task_count > 0                                       as has_overdue_tasks,
    completed_task_count,
    last_task_completed_at,
    last_task_created_at,
    last_task_activity_at,
    days_since_last_task_activity,
    follow_up_basis_at,
    follow_up_basis_type,
    days_since_follow_up_basis,
    has_recent_follow_up,
    requires_follow_up,
    follow_up_reason,
    case
        when not is_eligible_active then 'not_eligible'
        when requires_follow_up then 'requires_follow_up'
        else 'on_track'
    end                                                          as follow_up_status,

    {{ reporting_date() }}                                       as reporting_date

from follow_up
