# -*- coding: utf-8 -*-
# Copyright: (c) 2021, XLAB Steampunk <steampunk@xlab.si>
#
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys

import pytest
from ansible_collections.servicenow.itsm.plugins.module_utils import (
    errors,
    query,
    utils,
)

pytestmark = pytest.mark.skipif(
    sys.version_info < (2, 7), reason="requires python2.7 or higher"
)


class TestGetOperatorAndValue:
    def test_valied_operator(self):
        result = query.get_operator_and_value("= new")

        assert result == ("=", "new")

    def test_unary_operator(self):
        result = query.get_operator_and_value("ISEMPTY")

        assert result == ("ISEMPTY", "")

    def test_invalid_operator(self):
        result = query.get_operator_and_value("== new")

        assert result == (None, None)


class TestParseQuery:
    def test_parse_query(self):
        result = query.parse_query([{"short_description": "LIKE SAP"}])

        assert result == ([{"short_description": ("LIKE", "SAP")}], [])

    def test_and_parse_query(self):
        result = query.parse_query(
            [{"description": "LIKE email", "short_description": "LIKE SAP"}]
        )

        assert result == (
            [{"description": ("LIKE", "email"), "short_description": ("LIKE", "SAP")}],
            [],
        )

    def test_or_parse_query(self):
        result = query.parse_query(
            [{"short_description": "LIKE SAP"}, {"description": "LIKE email"}]
        )

        assert result == (
            [
                {"short_description": ("LIKE", "SAP")},
                {"description": ("LIKE", "email")},
            ],
            [],
        )

    def test_and_or_parse_query(self):
        result = query.parse_query(
            [
                {"caller": "= abel.tuter", "state": "= new"},
                {"caller": "= bertie.luby", "state": "= new"},
            ]
        )

        assert result == (
            [
                {"caller": ("=", "abel.tuter"), "state": ("=", "new")},
                {"caller": ("=", "bertie.luby"), "state": ("=", "new")},
            ],
            [],
        )

    def test_error_parse_query(self):
        result = query.parse_query(
            [
                {"state": "== new"},
            ]
        )

        assert result == ([], ["Invalid condition '== new' for column 'state'."])

    def test_error_parse_unary_query(self):
        result = query.parse_query(
            [
                {"state": "ISEMPTY new"},
            ]
        )

        assert result == ([], ["Operator ISEMPTY does not take any arguments"])


class TestSerializeQuery:
    def test_serialize_query(self):
        result = query.serialize_query([{"short_description": ("LIKE", "SAP")}])

        assert result == "short_descriptionLIKESAP"

    def test_and_serialize_query(self):
        result = query.serialize_query(
            [{"description": ("LIKE", "email"), "short_description": ("LIKE", "SAP")}]
        )

        assert set(result.split("^")) == set(
            ("descriptionLIKEemail", "short_descriptionLIKESAP")
        )

    def test_or_serialize_query(self):
        result = query.serialize_query(
            [
                {"short_description": ("LIKE", "SAP")},
                {"description": ("LIKE", "email")},
            ]
        )

        assert result == "short_descriptionLIKESAP^NQdescriptionLIKEemail"

    def test_and_or_serialize_query(self):
        result = query.serialize_query(
            [
                {"caller": ("=", "abel.tuter"), "state": ("=", "new")},
                {"caller": ("=", "bertie.luby"), "state": ("=", "new")},
            ]
        )

        assert set(result.replace("^", " ").replace("NQ", " ").split()) == set(
            ("caller=abel.tuter", "state=new", "caller=bertie.luby")
        )


class TestMapQueryValues:
    def test_map_query_values(self):
        mapper = utils.PayloadMapper(dict(state=[("1", "new")]), None)

        result = query.map_query_values(
            [
                {"caller": ("=", "abel.tuter"), "state": ("=", "new")},
                {"caller": ("=", "bertie.luby"), "state": ("=", "new")},
            ],
            mapper,
        )

        assert result == [
            {"caller": ("=", "abel.tuter"), "state": ("=", "1")},
            {"caller": ("=", "bertie.luby"), "state": ("=", "1")},
        ]


class TestReduceQueryOptionsToSysparmQuery:
    def test_no_options(self):
        assert query.reduce_query_options_to_sysparm_query() == ""

    def test_sysparm_query_only(self):
        result = query.reduce_query_options_to_sysparm_query(sysparm_query="state=1")

        assert result == "state=1"

    def test_query_only(self):
        result = query.reduce_query_options_to_sysparm_query(query=[{"state": "= 1"}])

        assert result == "state=1"

    def test_query_takes_precedence(self):
        result = query.reduce_query_options_to_sysparm_query(
            sysparm_query="state=1", query=[{"state": "= 2"}]
        )

        assert result == "state=2"

    def test_invalid_query(self):
        with pytest.raises(errors.ServiceNowError, match="Unable to parse query"):
            query.reduce_query_options_to_sysparm_query(query=[{"state": "== 1"}])


class TestStripConditionFromSysparmQuery:
    @pytest.mark.parametrize(
        "sysparm_query, expected",
        [
            (None, ""),
            ("", ""),
            ("state=1", ""),
            ("active=true^state=1^priority=2", "active=true^priority=2"),
            # Conditions are matched by prefix
            ("state=1^state_reason=2^active=true", "active=true"),
            # Empty conditions are dropped
            ("active=true^^priority=2", "active=true^priority=2"),
            # ^OR conditions are not touched
            ("a=1^ORb=2^state=1", "a=1^ORb=2"),
            # Every ^NQ subquery is filtered, and emptied ones are dropped
            ("a=1^state=1^NQb=2^state=2", "a=1^NQb=2"),
            ("state=1^NQa=1^state=2", "a=1"),
        ],
    )
    def test_strip_condition(self, sysparm_query, expected):
        result = query.strip_condition_from_sysparm_query(sysparm_query, "state")

        assert result == expected


class TestAppendConditionToSysparmQuery:
    @pytest.mark.parametrize(
        "sysparm_query, expected",
        [
            (None, "sys_id>1"),
            ("", "sys_id>1"),
            ("a=1", "a=1^sys_id>1"),
            # Every ^NQ subquery is constrained by the condition
            ("a=1^NQb=2", "a=1^sys_id>1^NQb=2^sys_id>1"),
            ("a=1^NQb=2^NQc=3", "a=1^sys_id>1^NQb=2^sys_id>1^NQc=3^sys_id>1"),
            # ^OR conditions stay in their subquery
            ("a=1^ORb=2^NQc=3", "a=1^ORb=2^sys_id>1^NQc=3^sys_id>1"),
        ],
    )
    def test_append_condition(self, sysparm_query, expected):
        result = query.append_condition_to_sysparm_query(sysparm_query, "sys_id>1")

        assert result == expected


class TestSetSysparmQueryOrderBy:
    @pytest.mark.parametrize(
        "sysparm_query, expected",
        [
            (None, "ORDERBYsys_id"),
            ("", "ORDERBYsys_id"),
            ("a=1", "a=1^ORDERBYsys_id"),
            ("a=1^ORDERBYnumber", "a=1^ORDERBYsys_id"),
            ("ORDERBYDESCnumber^a=1^ORDERBYstate", "a=1^ORDERBYsys_id"),
            ("a=1^ORDERBYnumber^NQb=2^ORDERBYDESCstate", "a=1^NQb=2^ORDERBYsys_id"),
        ],
    )
    def test_set_order_by(self, sysparm_query, expected):
        result = query.set_sysparm_query_order_by(sysparm_query, "sys_id")

        assert result == expected


class TestEnsureSysIdInFields:
    @pytest.mark.parametrize(
        "sysparm_fields, expected",
        [
            # No field list means all fields, sys_id included
            (None, None),
            ("", ""),
            ("sys_id", "sys_id"),
            ("number,sys_id", "number,sys_id"),
            ("number, sys_id", "number, sys_id"),
            ("number,state", "number,state,sys_id"),
            # Only an exact sys_id field counts
            ("u_sys_id_ref", "u_sys_id_ref,sys_id"),
        ],
    )
    def test_ensure_sys_id_in_fields(self, sysparm_fields, expected):
        assert query.ensure_sys_id_in_fields(sysparm_fields) == expected


class TestEndOfQueryMarker:
    """
    Queries copied from the ServiceNow UI often end with the optional ^EQ
    end-of-query marker. Conditions added by the helpers must not be placed
    after it, so the helpers drop it.
    """

    @pytest.mark.parametrize(
        "sysparm_query, expected",
        [
            ("active=true^EQ", "active=true^sys_id>1"),
            ("EQ", "sys_id>1"),
            ("a=1^NQb=2^EQ", "a=1^sys_id>1^NQb=2^sys_id>1"),
            ("a=1^EQ^NQb=2^EQ", "a=1^sys_id>1^NQb=2^sys_id>1"),
        ],
    )
    def test_append_condition(self, sysparm_query, expected):
        result = query.append_condition_to_sysparm_query(sysparm_query, "sys_id>1")

        assert result == expected

    @pytest.mark.parametrize(
        "sysparm_query, expected",
        [
            ("active=true^state=1^EQ", "active=true"),
            ("state=1^EQ", ""),
            ("a=1^NQb=2^state=1^EQ", "a=1^NQb=2"),
        ],
    )
    def test_strip_condition(self, sysparm_query, expected):
        result = query.strip_condition_from_sysparm_query(sysparm_query, "state")

        assert result == expected

    @pytest.mark.parametrize(
        "sysparm_query, expected",
        [
            ("active=true^EQ", "active=true^ORDERBYsys_id"),
            ("active=true^ORDERBYDESCnumber^EQ", "active=true^ORDERBYsys_id"),
            ("a=1^NQb=2^EQ", "a=1^NQb=2^ORDERBYsys_id"),
        ],
    )
    def test_set_order_by(self, sysparm_query, expected):
        result = query.set_sysparm_query_order_by(sysparm_query, "sys_id")

        assert result == expected

    def test_field_starting_with_eq_is_kept(self):
        result = query.strip_condition_from_sysparm_query("EQUIP=1^EQ", "state")

        assert result == "EQUIP=1"
