-- One row per stage-change event. Stage names are trimmed and matched to the governed
-- stage map case-insensitively; the canonical spelling is used when it matches.
with source as (

    select * from {{ ref('src_opportunity_stage_history') }}

),

stage_map as (

    select * from {{ ref('stage_pipeline_category_map') }}

),

renamed as (

    select
        cast(trim(stage_event_id) as integer)                    as stage_event_id,
        upper(trim(opportunity_id))                              as opportunity_id,
        trim(stage_name)                                         as stage_name_raw,
        cast(nullif(trim(changed_at), '') as timestamp)          as changed_at

    from source

)

select
    renamed.stage_event_id,
    renamed.opportunity_id,
    coalesce(stage_map.stage_name, renamed.stage_name_raw)       as stage_name,
    renamed.stage_name_raw,
    coalesce(stage_map.pipeline_category, 'unknown')             as pipeline_category,
    stage_map.stage_sort_order,
    renamed.changed_at

from renamed
left join stage_map
    on lower(renamed.stage_name_raw) = lower(trim(stage_map.stage_name))
