-- The mart is a current-state snapshot evaluated "as of" var('reporting_date'). Events
-- dated after the reporting date mean the var is set earlier than the extract, which would
-- give negative ages and misleading stale / recent flags. Deliberately warn-only (no
-- error_if): a backfill with an earlier reporting_date over a current-state extract always
-- trips it, and that is a run-configuration choice, not a model defect.
{{ config(severity='warn', warn_if='>0') }}

select 'stage_change' as event_type, opportunity_id, changed_at as event_at
from {{ ref('stg_crm__opportunity_stage_history') }}
where cast(changed_at as date) > {{ reporting_date() }}

union all

select 'task_created', opportunity_id, created_at
from {{ ref('stg_crm__tasks') }}
where cast(created_at as date) > {{ reporting_date() }}

union all

select 'task_completed', opportunity_id, completed_at
from {{ ref('stg_crm__tasks') }}
where cast(completed_at as date) > {{ reporting_date() }}
