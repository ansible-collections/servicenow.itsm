# -*- coding: utf-8 -*-
# Copyright: (c) 2021, XLAB Steampunk <steampunk@xlab.si>
#
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

from .errors import ServiceNowError

# https://docs.servicenow.com/bundle/tokyo-platform-user-interface/page/use/common-ui-elements/reference/r_OpAvailableFiltersQueries.html
OPERATORS_STRING = set(
    (
        "STARTSWITH",
        "%",
        "ENDSWITH",
        "*",
        "LIKE",
        "!*",
        "NOT LIKE",  # Space added based on example query in the upstream docs
        "=",
        "!=",
        "ISEMPTY",
        "ISNOTEMPTY",
        "ANYTHING",
        "EMPTYSTRING",
        "<=",
        ">=",
        "BETWEEN",
        "SAMEAS",
        "NSAMEAS",
    )
)
OPERATORS_REFERENCE = set(
    (
        "=",
        "!=",
        "ISEMPTY",
        "ISNOTEMPTY",
        "STARTSWITH",
        "%",
        "ENDSWITH",
        "*",
        "LIKE",
        "!*",
        "NOT LIKE",  # Space added based on example query in the upstream docs
        "ANYTHING",
        "SAMEAS",
        "NSAMEAS",
        "EMPTYSTRING",
        "DYNAMIC",
    )
)
OPERATORS_CHOICE_STRINGS = set(
    (
        "=",
        "!=",
        "IN",
        "NOT IN",
        "LIKE",
        "STARTSWITH",
        "%",
        "ENDSWITH",
        "NOT LIKE",
        "ANYTHING",
        "SAMEAS",
        "NSAMEAS",
    )
)
OPERATORS_CHOICE_INTEGERS = set(
    (
        "=",
        "!=",
        "IN",
        "NOT IN",
        "EMPTY",
        "NOTEMPTY",
        "<",
        ">",
        "<=",
        ">=",
        "BETWEEN",
        "ANYTHING",
        "SAMEAS",
        "NSAMEAS",
    )
)
OPERATORS_DATE_TIME = set(
    (
        "ONToday",
        "NOTONToday",
        "<",
        "<=",
        ">",
        ">=",
        "BETWEEN",
        "DATEPART",
        "RELATIVEGE",
        "RELATIVELE",
        "RELATIVEGT",
        "RELATIVELT",
        "RELATIVEEE",
        "ISEMPTY",
        "ISNOTEMPTY",
        "ANYTHING",
        "SAMEAS",
        "NSAMEAS",
        "MORETHAN",
        "LESSTHAN",
    )
)
OPERATORS_NUMERIC = set(
    (
        "=",
        "!=",
        "ISEMPTY",  # EMPTY changed to ISEMPTY based on example query in the upstream docs
        "ISNOTEMPTY",  # NOTEMPTY changed to ISNOTEMPTY based on example query in the upstream docs
        "<",
        ">",
        "<=",
        ">=",
        "BETWEEN",
        "ANYTHING",
        "SAMEAS",
        "NSAMEAS",
        "GT_FIELD",
        "LT_FIELD",
        "GT_OR_EQUALS_FIELD",
        "LT_OR_EQUALS_FIELD",
    )
)
OPERATORS_BOOLEAN = set(
    (
        "=",
        "!=",
        "ISEMPTY",
        "ISNOTEMPTY",
        "ANYTHING",
        "SAMEAS",
        "NSAMEAS",
    )
)
OPERATORS_EMAIL = set(("VALCHANGES", "CHANGESFROM", "CHANGESTO"))

UNARY_OPERATORS = set(
    (
        "ISEMPTY",
        "ISNOTEMPTY",
        "ANYTHING",
        "EMPTYSTRING",
        "ONToday",
        "NOTONToday",
        "VALCHANGES",
    )
)

OPERATORS = (
    OPERATORS_STRING
    | OPERATORS_REFERENCE
    | OPERATORS_CHOICE_STRINGS
    | OPERATORS_CHOICE_INTEGERS
    | OPERATORS_DATE_TIME
    | OPERATORS_NUMERIC
    | OPERATORS_BOOLEAN
    | OPERATORS_EMAIL
)


def get_operator_and_value(condition):
    # Return operator and value
    for o in OPERATORS:
        if condition == o:
            return (o, "")

        if condition.startswith(o) and condition[len(o)] == " ":
            new_len = len(o) + 1
            return (o, condition[new_len:])

    return None, None


def parse_query(query):
    # input: list({"caller": "= abel.tuter", "state": "= new"}, {"short_description": "LIKE SAP"})
    # output: list({"caller": ("=", "able.tuter"), "state": ("=", "new")}, {"short_description": ("LIKE", "SAP")}})
    parsed_query, errors = [], []

    for old_subquery in query:
        new_subquery = dict()
        for column, condition in old_subquery.items():
            oper, field = get_operator_and_value(condition)

            if not oper:
                errors.append(
                    "Invalid condition '{0}' for column '{1}'.".format(
                        condition, column
                    )
                )
                continue

            if oper in UNARY_OPERATORS and field:
                errors.append("Operator {0} does not take any arguments".format(oper))
                continue

            new_subquery[column] = (oper, field)

        if new_subquery:
            parsed_query.append(new_subquery)

    return parsed_query, errors


def serialize_query(query):
    # input: list({"caller_id": ("=", "712083754987"), "state": ("=", "3")}, {})
    # output: "caller_id=712083754987^state=3"
    subqueries = []

    for subquery in query:
        conditions = []
        for column, (operator, value) in subquery.items():
            conditions.append(column + operator + value)
        # isert AND between items
        subqueries.append("^".join(conditions))

    # insert OR between items
    return "^NQ".join(subqueries)


def map_query_values(query, mapper):
    for subquery in query:
        for_lut = dict((key, value[1]) for (key, value) in subquery.items())
        lut = mapper.to_snow(for_lut)

        for k, v in lut.items():
            subquery[k] = (subquery[k][0], v)

    return query


def construct_sysparm_query_from_query(query):
    parsed, err = parse_query(query)
    if err:
        raise ValueError(err)
    return serialize_query(parsed)


def reduce_query_options_to_sysparm_query(sysparm_query=None, query=None):
    """
    Reduce the query and sysparm_query options into a single sysparm_query string.

    The structured query takes precedence: when both options are given,
    sysparm_query is discarded and query is serialized instead. When neither
    is given, an empty string is returned.

    Raises ServiceNowError if the query cannot be parsed.
    """
    if sysparm_query is None:
        sysparm_query = ""

    if query is not None:
        try:
            sysparm_query = construct_sysparm_query_from_query(query)
        except ValueError as e:
            raise ServiceNowError("Unable to parse query: %s" % e)

    return sysparm_query


def strip_condition_from_sysparm_query(sysparm_query, condition_prefix):
    """
    Remove every condition that starts with condition_prefix.

    Conditions are matched by prefix: stripping "state" also removes a
    condition on "state_reason", and stripping "ORDERBY" also removes
    "ORDERBYDESC". That is what ORDERBY handling needs, but keep it in mind
    when passing a plain field name that is a prefix of another field used
    in the query.

    Conditions are removed from every part of the query, including the
    parts after a ^NQ (new query / OR) separator. The optional ^EQ
    end-of-query marker is removed as well, so that conditions appended
    later are not placed after it.
    """
    if not sysparm_query:
        return ""

    subqueries = []
    for subquery in sysparm_query.split("^NQ"):

        conditions = []
        for condition in subquery.split("^"):
            if (
                not condition
                or condition == "EQ"
                or condition.startswith(condition_prefix)
            ):
                continue
            conditions.append(condition)

        if conditions:
            subqueries.append("^".join(conditions))

    return "^NQ".join(subqueries)


def append_condition_to_sysparm_query(sysparm_query, condition):
    """
    Append a condition to the query, to be ANDed with the existing ones.

    The condition is added to every part of the query, including the parts
    after a ^NQ (new query / OR) separator, so that every OR subquery is
    constrained by it. The optional ^EQ end-of-query marker is removed, so
    that the condition is not placed after it. Appending to an empty query
    yields the condition itself.
    """
    if not sysparm_query:
        return condition

    subqueries = []
    for subquery in sysparm_query.split("^NQ"):

        conditions = []
        for existing_condition in subquery.split("^"):
            if not existing_condition or existing_condition == "EQ":
                continue
            conditions.append(existing_condition)

        conditions.append(condition)
        subqueries.append("^".join(conditions))

    return "^NQ".join(subqueries)


def set_sysparm_query_order_by(sysparm_query, field):
    """
    Order the query results by field, replacing any existing order.

    Any ORDERBY or ORDERBYDESC directive already present in the query is
    removed first, so that the results are ordered by field alone and not
    by a combination of old and new directives. The new directive is
    appended once, at the end of the query.
    """
    q = strip_condition_from_sysparm_query(sysparm_query, "ORDERBY")
    return f"{q}^ORDERBY{field}" if q else f"ORDERBY{field}"


def ensure_sys_id_in_fields(sysparm_fields):
    """
    Return sysparm_fields with sys_id added if it is not already listed, so
    that it can be used for pagination. As a result, sys_id is also returned
    to the caller.

    An empty field list is returned unchanged, since no field list means all
    fields are returned, sys_id included.
    """
    if not sysparm_fields:
        return sysparm_fields

    if "sys_id" in [field.strip() for field in sysparm_fields.split(",")]:
        return sysparm_fields

    return sysparm_fields + ",sys_id"
