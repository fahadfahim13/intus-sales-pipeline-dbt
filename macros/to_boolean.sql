{#
    Portable text -> boolean cast for raw CRM flags ('true'/'false', 't'/'f', '1'/'0',
    'yes'/'no', any casing / padding). Unrecognised values become null rather than
    silently false, so a not_null test can surface them.
#}
{% macro to_boolean(column_name) -%}
    case
        when lower(trim({{ column_name }})) in ('true', 't', '1', 'yes', 'y') then true
        when lower(trim({{ column_name }})) in ('false', 'f', '0', 'no', 'n') then false
    end
{%- endmacro %}
