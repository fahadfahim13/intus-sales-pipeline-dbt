-- Business-logic reconciliation: recompute the eligible active pipeline amount directly
-- from staging (independent of the intermediate models) and compare with the mart.
with latest_stage as (

    select opportunity_id, pipeline_category
    from (
        select
            opportunity_id,
            pipeline_category,
            row_number() over (
                partition by opportunity_id order by changed_at desc, stage_event_id desc
            ) as rn
        from {{ ref('stg_crm__opportunity_stage_history') }}
    ) ranked
    where rn = 1

),

independent as (

    select coalesce(sum(o.amount), 0) as eligible_amount, count(*) as eligible_count
    from {{ ref('stg_crm__opportunities') }} as o
    inner join {{ ref('stg_crm__sales_people') }} as p
        on o.owner_id = p.employee_id
    inner join latest_stage as s
        on o.opportunity_id = s.opportunity_id
    where not o.is_test_record
      and p.is_active
      and p.is_pipeline_owner_role
      and s.pipeline_category = 'active'

),

mart as (

    select
        coalesce(sum(case when is_eligible_active then amount end), 0) as eligible_amount,
        sum(case when is_eligible_active then 1 else 0 end)            as eligible_count
    from {{ ref('fct_sales_pipeline_health') }}

)

select independent.*, mart.eligible_amount as mart_amount, mart.eligible_count as mart_count
from independent
cross join mart
where independent.eligible_amount <> mart.eligible_amount
   or independent.eligible_count <> mart.eligible_count
