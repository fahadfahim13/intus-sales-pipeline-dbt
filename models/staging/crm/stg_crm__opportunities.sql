-- One row per CRM opportunity. Types, trims and normalises the raw extract.
with source as (

    select * from {{ ref('src_crm_opportunities') }}

),

renamed as (

    select
        upper(trim(opportunity_id))                              as opportunity_id,
        trim(opportunity_name)                                   as opportunity_name,
        upper(nullif(trim(owner_id), ''))                        as owner_id,
        -- Blank amount stays null (unknown), it is NOT coerced to 0 here; metric sums
        -- ignore it and a warn-severity test reports it.
        cast(nullif(trim(amount), '') as decimal(18, 2))         as amount,
        cast(nullif(trim(created_at), '') as timestamp)          as created_at,
        {{ to_boolean('is_test_record') }}                       as is_test_record

    from source

)

select * from renamed
