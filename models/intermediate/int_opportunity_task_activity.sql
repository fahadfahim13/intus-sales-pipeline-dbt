-- One row per opportunity that has at least one task: task counts, the follow-up basis and
-- the true latest task activity, evaluated against the reporting date. Orphan tasks (no opportunity_id) are excluded.
with tasks as (

    select * from {{ ref('stg_crm__tasks') }}
    where not is_orphan_task

),

aggregated as (

    select
        opportunity_id,
        cast(count(*) as integer)                                as task_count,
        cast(sum(case when is_open then 1 else 0 end) as integer) as open_task_count,
        -- Overdue: open, has a due date, and the due date is strictly before the reporting date.
        cast(sum(
            case
                when is_open
                    and due_date is not null
                    and due_date < {{ reporting_date() }}
                then 1 else 0
            end
        ) as integer)                                            as overdue_task_count,
        cast(sum(case when is_completed then 1 else 0 end) as integer) as completed_task_count,
        max(case when is_completed then completed_at end)        as last_task_completed_at,
        max(created_at)                                          as last_task_created_at

    from tasks
    group by opportunity_id

)

select
    *,
    -- Follow-up basis (business rule for "recent follow-up"): the latest completion; if the
    -- opportunity has no completed task (with a completion timestamp), fall back to the
    -- latest task creation date.
    coalesce(last_task_completed_at, last_task_created_at)       as follow_up_basis_at,
    case
        when last_task_completed_at is not null then 'completed_task'
        else 'task_created'
    end                                                          as follow_up_basis_type,
    -- True latest task activity: the later of the latest creation and the latest completion.
    -- last_task_created_at is never null here (every task has created_at), so the coalesce
    -- keeps greatest() free of nulls on every warehouse.
    greatest(
        last_task_created_at,
        coalesce(last_task_completed_at, last_task_created_at)
    )                                                            as last_task_activity_at

from aggregated
