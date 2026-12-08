-- Daily time spine required by MetricFlow (dbt Semantic Layer). Built with the
-- cross-database dbt.date_spine macro so it runs on DuckDB and Redshift alike.
with days as (

    {{ dbt.date_spine(
        "day",
        "cast('2025-01-01' as date)",
        "cast('2028-01-01' as date)"
    ) }}

)

select cast(date_day as date) as date_day
from days
