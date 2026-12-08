{#
    Whole calendar days from a timestamp/date to a date. Wraps the cross-database
    dbt.datediff macro (date_diff on DuckDB, datediff on Redshift) and truncates both
    sides to dates so time-of-day never shifts a day boundary.
#}
{% macro days_between(start_expr, end_expr) -%}
    {{ dbt.datediff("cast(" ~ start_expr ~ " as date)", "cast(" ~ end_expr ~ " as date)", "day") }}
{%- endmacro %}
