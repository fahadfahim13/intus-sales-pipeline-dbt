{#
    The single "as of" date every date-relative rule is evaluated against.
    Driven by the `reporting_date` project var so results are reproducible and the
    mart can be re-run for any snapshot date without code changes.
#}
{% macro reporting_date() -%}
    cast('{{ var("reporting_date") }}' as date)
{%- endmacro %}
