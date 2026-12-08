-- One row per opportunity that has stage history: its latest (current) stage.
-- Tie-break: when two stage events share the same changed_at timestamp, the event with
-- the higher stage_event_id is treated as the later one (event ids are sequential in the
-- CRM log). Example in the extract: OPP-020 moved Proposal -> Negotiation in the same second.
with stage_history as (

    select * from {{ ref('stg_crm__opportunity_stage_history') }}

),

ranked as (

    select
        *,
        row_number() over (
            partition by opportunity_id
            order by changed_at desc, stage_event_id desc
        )                                                        as recency_rank,
        cast(count(*) over (partition by opportunity_id) as integer) as stage_change_count,
        count(*) over (partition by opportunity_id, changed_at)  as events_at_same_timestamp

    from stage_history

)

select
    opportunity_id,
    stage_event_id                                               as latest_stage_event_id,
    stage_name                                                   as latest_stage,
    pipeline_category,
    stage_sort_order                                             as latest_stage_sort_order,
    changed_at                                                   as latest_stage_changed_at,
    stage_change_count,
    events_at_same_timestamp > 1                                 as has_stage_timestamp_tie

from ranked
where recency_rank = 1
