-- One row per employee on the sales roster.
with source as (

    select * from {{ ref('src_sales_people') }}

),

renamed as (

    select
        upper(trim(employee_id))                                 as employee_id,
        trim(employee_name)                                      as employee_name,
        trim(role)                                               as role,
        trim(team_lead)                                          as team_lead,
        {{ to_boolean('is_active') }}                            as is_active

    from source

)

select
    *,
    lower(role) in (
        {%- for r in var('eligible_owner_roles') %}'{{ r }}'{% if not loop.last %}, {% endif %}{% endfor -%}
    )                                                            as is_pipeline_owner_role

from renamed
