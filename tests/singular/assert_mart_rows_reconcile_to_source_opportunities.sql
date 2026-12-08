-- Grain check: the mart must contain exactly one row per distinct opportunity in the raw
-- CRM extract - no opportunity dropped by a join, none duplicated by a fan-out.
-- Returns a row (fails) when the counts or the id sets differ.
with source_ids as (

    select distinct upper(trim(opportunity_id)) as opportunity_id
    from {{ ref('src_crm_opportunities') }}
    where nullif(trim(opportunity_id), '') is not null

),

mart as (

    select opportunity_id from {{ ref('fct_sales_pipeline_health') }}

),

counts as (

    select
        (select count(*) from source_ids)                              as source_distinct_opportunities,
        (select count(*) from mart)                                    as mart_rows,
        (select count(distinct opportunity_id) from mart)              as mart_distinct_opportunities,
        (select count(*) from source_ids
          where opportunity_id not in (select opportunity_id from mart)) as missing_from_mart,
        (select count(*) from mart
          where opportunity_id not in (select opportunity_id from source_ids)) as not_in_source

)

select *
from counts
where source_distinct_opportunities <> mart_rows
   or mart_rows <> mart_distinct_opportunities
   or missing_from_mart > 0
   or not_in_source > 0
