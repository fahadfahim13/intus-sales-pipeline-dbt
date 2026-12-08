-- One row per CRM task. Keeps orphan tasks (no opportunity_id) so they stay visible
-- to tests; downstream task aggregation drops them.
with source as (

    select * from {{ ref('src_crm_tasks') }}

),

renamed as (

    select
        upper(trim(task_id))                                     as task_id,
        upper(nullif(trim(opportunity_id), ''))                  as opportunity_id,
        trim(task_status)                                        as task_status,
        cast(nullif(trim(created_at), '') as timestamp)          as created_at,
        cast(nullif(trim(due_date), '') as date)                 as due_date,
        cast(nullif(trim(completed_at), '') as timestamp)        as completed_at

    from source

),

flagged as (

    select
        *,
        -- Business rule: a task is open when its status is not 'Completed'
        -- (null / unexpected statuses therefore count as open).
        coalesce(lower(task_status), '') = 'completed'           as is_completed,
        coalesce(lower(task_status), '') <> 'completed'          as is_open,
        opportunity_id is null                                   as is_orphan_task

    from renamed

)

select * from flagged
