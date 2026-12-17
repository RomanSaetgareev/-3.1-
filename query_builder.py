"""Безопасное построение SQL для конструктора SELECT, подзапросов, JOIN,
CASE/COALESCE/NULLIF и строковых функций.

Идентификаторы таблиц/столбцов передаются через psycopg2.sql.Identifier,
значения — только через параметры %s. Операторы выбираются из белых списков.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from psycopg2 import sql

from db import SCHEMA

FILTER_OPERATORS = (
    "=",
    "<>",
    ">",
    "<",
    ">=",
    "<=",
    "LIKE",
    "ILIKE",
    "SIMILAR TO",
    "NOT SIMILAR TO",
    "~",
    "~*",
    "!~",
    "!~*",
    "IS NULL",
    "IS NOT NULL",
)

TEXT_SEARCH_TYPES = (
    ("LIKE — шаблон с % и _", "LIKE"),
    ("SIMILAR TO — SQL-шаблон", "SIMILAR TO"),
    ("NOT SIMILAR TO — отрицание", "NOT SIMILAR TO"),
    ("~ — POSIX-регулярное выражение", "~"),
    ("~* — POSIX без учёта регистра", "~*"),
    ("!~ — не соответствует POSIX", "!~"),
    ("!~* — не соответствует POSIX без учёта регистра", "!~*"),
)

TEXT_SEARCH_OPERATORS = (
    "LIKE",
    "ILIKE",
    "SIMILAR TO",
    "NOT SIMILAR TO",
    "~",
    "~*",
    "!~",
    "!~*",
)

AGGREGATES = ("COUNT", "SUM", "AVG", "MIN", "MAX")

JOIN_TYPES = {
    "INNER": "INNER JOIN",
    "LEFT": "LEFT JOIN",
    "RIGHT": "RIGHT JOIN",
    "FULL": "FULL JOIN",
}

ORDER_DIRECTIONS = ("ASC", "DESC")

HAVING_OPERATORS = ("=", "<>", ">", "<", ">=", "<=")

SUBQUERY_KINDS = ("EXISTS", "NOT EXISTS", "ANY", "ALL")
SUBQUERY_COMPARATORS = ("=", "<>", ">", "<", ">=", "<=")


@dataclass(frozen=True)
class Condition:
    column: str
    operator: str
    value: str | None = None


@dataclass(frozen=True)
class Aggregate:
    function: str
    column: str


@dataclass(frozen=True)
class CaseBranch:
    condition: Condition
    then_value: str


@dataclass(frozen=True)
class ComputedColumn:
    """Вычисляемый столбец CASE / COALESCE / NULLIF."""

    kind: str
    alias: str
    column: str | None = None
    value: str | None = None
    branches: tuple[CaseBranch, ...] = ()
    else_value: str | None = None


@dataclass(frozen=True)
class SubqueryFilter:
    """Вложенный SELECT, используемый в WHERE.

    kind = EXISTS / NOT EXISTS / ANY / ALL.
    correlate_inner/correlate_outer задают коррелированную связь.
    """

    kind: str
    sub_table: str
    sub_column: str | None = None
    outer_column: str | None = None
    comparator: str = "="
    correlate_inner: str | None = None
    correlate_outer: str | None = None
    inner_condition: Condition | None = None


def _check_operator(operator: str) -> str:
    if operator == "!=":
        operator = "<>"
    if operator not in FILTER_OPERATORS:
        raise ValueError(f"Недопустимый оператор: {operator}")
    return operator


def _check_direction(direction: str) -> str:
    if direction not in ORDER_DIRECTIONS:
        raise ValueError(f"Недопустимое направление сортировки: {direction}")
    return direction


def _aggregate_expression(aggregate: Aggregate) -> tuple[Any, str]:
    function = aggregate.function.upper()
    if function not in AGGREGATES:
        raise ValueError(f"Недопустимая агрегатная функция: {aggregate.function}")
    column = aggregate.column
    if column == "*":
        if function != "COUNT":
            raise ValueError("Символ * допустим только для COUNT(*).")
        return sql.SQL("COUNT(*)"), "count_all"
    return (
        sql.SQL(f"{function}(") + sql.Identifier(column) + sql.SQL(")"),
        f"{function.lower()}_{column}",
    )


def _unique_alias(base: str, used: set[str]) -> str:
    alias = base
    index = 2
    while alias in used:
        alias = f"{base}_{index}"
        index += 1
    used.add(alias)
    return alias


def _qualified(qualifier: str, column: str) -> Any:
    if qualifier not in ("t1", "t2", "o", "s"):
        raise ValueError(f"Недопустимый псевдоним таблицы: {qualifier}")
    return sql.SQL(qualifier) + sql.SQL(".") + sql.Identifier(column)


def _condition_sql(
    condition: Condition, qualifier: str | None = None
) -> tuple[Any, list[Any]]:
    operator = _check_operator(condition.operator)
    if qualifier is None:
        column = sql.Identifier(condition.column)
    else:
        column = _qualified(qualifier, condition.column)

    if operator in ("IS NULL", "IS NOT NULL"):
        return column + sql.SQL(f" {operator}"), []
    if condition.value is None:
        raise ValueError("Для выбранного оператора нужно указать значение.")
    return column + sql.SQL(f" {operator} %s"), [condition.value]


def _computed_expression(computed: ComputedColumn) -> tuple[Any, list[Any]]:
    if not computed.alias.strip():
        raise ValueError("У вычисляемого столбца должен быть псевдоним.")
    kind = computed.kind.upper()
    if kind == "COALESCE":
        if not computed.column or computed.value is None:
            raise ValueError("Для COALESCE нужны столбец и значение замены NULL.")
        expression = (
            sql.SQL("COALESCE(")
            + sql.Identifier(computed.column)
            + sql.SQL(", %s)")
        )
        return expression, [computed.value]
    if kind == "NULLIF":
        if not computed.column or computed.value is None:
            raise ValueError("Для NULLIF нужны столбец и сравниваемое значение.")
        expression = (
            sql.SQL("NULLIF(")
            + sql.Identifier(computed.column)
            + sql.SQL(", %s)")
        )
        return expression, [computed.value]
    if kind == "CASE":
        if not computed.branches:
            raise ValueError("Для CASE нужна хотя бы одна ветка WHEN.")
        if computed.else_value is None:
            raise ValueError("Для CASE нужно значение ELSE.")
        expression = sql.SQL("CASE")
        params: list[Any] = []
        for branch in computed.branches:
            condition, values = _condition_sql(branch.condition)
            expression += (
                sql.SQL(" WHEN ")
                + condition
                + sql.SQL(" THEN %s")
            )
            params.extend(values)
            params.append(branch.then_value)
        expression += sql.SQL(" ELSE %s END")
        params.append(computed.else_value)
        return expression, params
    raise ValueError(f"Недопустимый вычисляемый столбец: {computed.kind}")


def _subquery_condition(subquery: SubqueryFilter) -> tuple[Any, list[Any]]:
    kind = subquery.kind.upper()
    if kind not in SUBQUERY_KINDS:
        raise ValueError(f"Недопустимый тип подзапроса: {subquery.kind}")
    if not subquery.sub_table:
        raise ValueError("Выберите таблицу подзапроса.")

    comparator = subquery.comparator
    if comparator == "!=":
        comparator = "<>"
    if kind in ("ANY", "ALL"):
        if not subquery.outer_column or not subquery.sub_column:
            raise ValueError(
                "Для ANY/ALL выберите внешний и внутренний столбцы."
            )
        if comparator not in SUBQUERY_COMPARATORS:
            raise ValueError("Недопустимый оператор сравнения подзапроса.")

    inner_where: list[Any] = []
    params: list[Any] = []
    if subquery.correlate_inner or subquery.correlate_outer:
        if not subquery.correlate_inner or not subquery.correlate_outer:
            raise ValueError(
                "Для коррелированного подзапроса выберите оба столбца связи."
            )
        inner_where.append(
            _qualified("s", subquery.correlate_inner)
            + sql.SQL(" = ")
            + _qualified("o", subquery.correlate_outer)
        )
    if subquery.inner_condition is not None:
        condition, values = _condition_sql(
            subquery.inner_condition, qualifier="s"
        )
        inner_where.append(condition)
        params.extend(values)

    if kind in ("EXISTS", "NOT EXISTS"):
        select_expression = sql.SQL("1")
    else:
        select_expression = sql.Identifier(subquery.sub_column or "")
    subquery_sql = (
        sql.SQL("SELECT ")
        + select_expression
        + sql.SQL(" FROM ")
        + sql.Identifier(SCHEMA, subquery.sub_table)
        + sql.SQL(" AS s")
    )
    if inner_where:
        subquery_sql += sql.SQL(" WHERE ") + sql.SQL(" AND ").join(inner_where)

    if kind in ("EXISTS", "NOT EXISTS"):
        expression = sql.SQL(f"{kind} (") + subquery_sql + sql.SQL(")")
    else:
        expression = (
            _qualified("o", subquery.outer_column or "")
            + sql.SQL(f" {comparator} {kind} (")
            + subquery_sql
            + sql.SQL(")")
        )
    return expression, params


def build_select(
    table: str,
    columns: list[str],
    aggregates: list[Aggregate],
    group_by: list[str],
    conditions: list[Condition],
    text_search: tuple[str, str, str] | None,
    having: tuple[str, str, str, str] | None,
    order_by: tuple[str, str] | None,
    limit: int,
    computed: list[ComputedColumn] | None = None,
    subquery: SubqueryFilter | None = None,
) -> tuple[Any, list[Any]]:
    """Собирает SELECT по настройкам пользователя.

    text_search: (column, operator, pattern);
    having: (function, column, operator, value);
    computed: вычисляемые столбцы CASE/COALESCE/NULLIF;
    subquery: вложенный SELECT в WHERE (ANY/ALL/EXISTS).
    """
    select_params: list[Any] = []
    expressions: list[Any] = []
    used_aliases: set[str] = set()
    for column in columns:
        expressions.append(sql.Identifier(column))
        used_aliases.add(column)
    for aggregate in aggregates:
        expression, base_alias = _aggregate_expression(aggregate)
        alias = _unique_alias(base_alias, used_aliases)
        expressions.append(expression + sql.SQL(" AS ") + sql.Identifier(alias))
    for item in computed or []:
        expression, values = _computed_expression(item)
        alias = _unique_alias(item.alias.strip(), used_aliases)
        expressions.append(expression + sql.SQL(" AS ") + sql.Identifier(alias))
        select_params.extend(values)
    if not expressions:
        raise ValueError("Выберите хотя бы один столбец или добавьте агрегат.")

    params: list[Any] = list(select_params)
    where_parts: list[Any] = []
    for condition in conditions:
        part, values = _condition_sql(condition)
        where_parts.append(part)
        params.extend(values)
    if text_search is not None:
        search_column, search_operator, pattern = text_search
        search_operator = _check_operator(search_operator)
        if search_operator not in TEXT_SEARCH_OPERATORS:
            raise ValueError("Недопустимый оператор поиска по тексту.")
        if not pattern:
            raise ValueError("Введите шаблон поиска по тексту.")
        where_parts.append(
            sql.Identifier(search_column)
            + sql.SQL("::text ")
            + sql.SQL(search_operator)
            + sql.SQL(" %s")
        )
        params.append(pattern)
    if subquery is not None:
        part, values = _subquery_condition(subquery)
        where_parts.append(part)
        params.extend(values)

    query = sql.SQL("SELECT {} FROM {} AS o").format(
        sql.SQL(", ").join(expressions),
        sql.Identifier(SCHEMA, table),
    )
    if where_parts:
        query += sql.SQL(" WHERE ") + sql.SQL(" AND ").join(where_parts)
    if group_by:
        query += sql.SQL(" GROUP BY ") + sql.SQL(", ").join(
            sql.Identifier(column) for column in group_by
        )
    if having is not None:
        function, column, operator, value = having
        aggregate_expression, _ = _aggregate_expression(
            Aggregate(function=function, column=column)
        )
        operator = _check_operator(operator)
        if operator not in HAVING_OPERATORS:
            raise ValueError("Для HAVING используйте оператор сравнения.")
        query += (
            sql.SQL(" HAVING ")
            + aggregate_expression
            + sql.SQL(f" {operator} %s")
        )
        params.append(value)
    if order_by is not None:
        column, direction = order_by
        query += (
            sql.SQL(" ORDER BY ")
            + sql.Identifier(column)
            + sql.SQL(f" {_check_direction(direction)}")
        )
    limit = int(limit)
    if limit <= 0:
        raise ValueError("Лимит строк должен быть больше 0.")
    query += sql.SQL(" LIMIT ") + sql.Literal(limit)
    return query, params


def build_join(
    table1: str,
    table2: str,
    columns1: list[str],
    columns2: list[str],
    join_type: str,
    left_column: str,
    right_column: str,
    where: tuple[str, str, str, str] | None,
    order_by: tuple[str, str, str] | None,
    limit: int,
) -> tuple[Any, list[Any]]:
    """Собирает JOIN двух таблиц.

    where: (side, column, operator, value), side = "t1" | "t2";
    order_by: (side, column, direction).
    """
    if join_type not in JOIN_TYPES:
        raise ValueError(f"Недопустимый тип соединения: {join_type}")
    if not columns1 or not columns2:
        raise ValueError("В выбранных таблицах нет столбцов.")

    expressions: list[Any] = []
    for column in columns1:
        expressions.append(
            _qualified("t1", column)
            + sql.SQL(" AS ")
            + sql.Identifier(f"t1.{column}")
        )
    for column in columns2:
        expressions.append(
            _qualified("t2", column)
            + sql.SQL(" AS ")
            + sql.Identifier(f"t2.{column}")
        )

    query = sql.SQL("SELECT {} FROM {} AS t1 {} {} AS t2 ON {} = {}").format(
        sql.SQL(", ").join(expressions),
        sql.Identifier(SCHEMA, table1),
        sql.SQL(JOIN_TYPES[join_type]),
        sql.Identifier(SCHEMA, table2),
        _qualified("t1", left_column),
        _qualified("t2", right_column),
    )

    params: list[Any] = []
    if where is not None:
        side, column, operator, value = where
        operator = _check_operator(operator)
        condition, values = _condition_sql(
            Condition(column=column, operator=operator, value=value), qualifier=side
        )
        query += sql.SQL(" WHERE ") + condition
        params.extend(values)

    if order_by is not None:
        side, column, direction = order_by
        query += (
            sql.SQL(" ORDER BY ")
            + _qualified(side, column)
            + sql.SQL(f" {_check_direction(direction)}")
        )

    limit = int(limit)
    if limit <= 0:
        raise ValueError("Лимит строк должен быть больше 0.")
    query += sql.SQL(" LIMIT ") + sql.Literal(limit)
    return query, params


def build_string_operations(
    source: str,
    start: int,
    length: int,
    pad_length: int,
    fill: str,
    second: str,
) -> tuple[Any, list[Any]]:
    """Один запрос, который наглядно считает все строковые функции."""
    query = sql.SQL(
        """
        WITH v(s) AS (SELECT %s::text)
        SELECT
            s AS source,
            upper(s) AS upper_value,
            lower(s) AS lower_value,
            trim(s) AS trim_value,
            substring(s FROM %s FOR %s) AS substring_value,
            lpad(s, %s, %s) AS lpad_value,
            rpad(s, %s, %s) AS rpad_value,
            concat(s, %s) AS concat_value,
            s || %s AS concat_operator_value
        FROM v
        """
    )
    params = [
        source,
        int(start),
        int(length),
        int(pad_length),
        fill or " ",
        int(pad_length),
        fill or " ",
        second,
        second,
    ]
    return query, params
