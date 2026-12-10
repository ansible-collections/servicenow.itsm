# -*- coding: utf-8 -*-
# Copyright: (c) 2021, XLAB Steampunk <steampunk@xlab.si>
#
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import sys
import types

import pytest
from ansible_collections.servicenow.itsm.plugins.module_utils import errors, table
from ansible_collections.servicenow.itsm.plugins.module_utils.client import Response

pytestmark = pytest.mark.skipif(
    sys.version_info < (2, 7), reason="requires python2.7 or higher"
)


EMPTY_PAGE = Response(200, '{"result": []}')


def page(sys_ids, count):
    """A Table API page holding the given sys_ids, with an X-Total-Count header."""
    records = ", ".join('{"sys_id": "%s"}' % sys_id for sys_id in sys_ids)
    return Response(200, '{"result": [%s]}' % records, {"X-Total-Count": str(count)})


class TestTableListRecords:
    def test_empty_response(self, client):
        client.get.return_value = EMPTY_PAGE
        t = table.TableClient(client)

        records = t.list_records("my_table")

        assert [] == records
        client.get.assert_called_once_with(
            "api/now/table/my_table",
            query=dict(
                sysparm_exclude_reference_link="true",
                sysparm_limit=1000,
                sysparm_offset=0,
                sysparm_query="ORDERBYsys_id",
            ),
        )

    def test_non_empty_response(self, client):
        client.get.side_effect = (
            Response(200, '{"result": [{"a": 3, "sys_id": "1"}]}'),
            EMPTY_PAGE,
        )
        t = table.TableClient(client)

        records = t.list_records("my_table")

        assert [dict(a=3, sys_id="1")] == records

    def test_query_passing(self, client):
        client.get.return_value = EMPTY_PAGE
        t = table.TableClient(client)

        t.list_records("my_table", dict(a="b", sysparm_query="state=1"))

        client.get.assert_called_once_with(
            "api/now/table/my_table",
            query=dict(
                sysparm_exclude_reference_link="true",
                a="b",
                sysparm_limit=1000,
                sysparm_offset=0,
                sysparm_query="state=1^ORDERBYsys_id",
            ),
        )

    def test_pagination(self, client):
        client.get.side_effect = (
            Response(200, '{"result": [{"a": 3, "sys_id": "1"}]}'),
            Response(200, '{"result": [{"a": 2, "sys_id": "2"}]}'),
            EMPTY_PAGE,
        )
        t = table.TableClient(client, batch_size=1)

        records = t.list_records("my_table")

        assert [dict(a=3, sys_id="1"), dict(a=2, sys_id="2")] == records
        assert 3 == len(client.get.mock_calls)
        base_query = dict(
            sysparm_exclude_reference_link="true",
            sysparm_limit=1,
            sysparm_offset=0,
        )
        client.get.assert_any_call(
            "api/now/table/my_table",
            query=dict(base_query, sysparm_query="ORDERBYsys_id"),
        )
        client.get.assert_any_call(
            "api/now/table/my_table",
            query=dict(base_query, sysparm_query="ORDERBYsys_id^sys_id>1"),
        )
        client.get.assert_any_call(
            "api/now/table/my_table",
            query=dict(base_query, sysparm_query="ORDERBYsys_id^sys_id>2"),
        )

    def test_pagination_query_with_end_of_query_marker(self, client):
        # Queries copied from the ServiceNow UI often end with ^EQ. The paging
        # conditions must not be placed after it.
        client.get.side_effect = (
            Response(200, '{"result": [{"sys_id": "1"}]}'),
            EMPTY_PAGE,
        )
        t = table.TableClient(client, batch_size=1)

        t.list_records("my_table", dict(sysparm_query="active=true^EQ"))

        assert [
            "active=true^ORDERBYsys_id",
            "active=true^ORDERBYsys_id^sys_id>1",
        ] == [c.kwargs["query"]["sysparm_query"] for c in client.get.call_args_list]

    def test_pagination_new_query(self, client):
        # The sys_id cursor must constrain every ^NQ subquery, otherwise the
        # unconstrained ones would return the first page again.
        client.get.side_effect = (
            Response(200, '{"result": [{"sys_id": "1"}]}'),
            EMPTY_PAGE,
        )
        t = table.TableClient(client, batch_size=1)

        t.list_records("my_table", dict(sysparm_query="a=1^NQb=2"))

        assert [
            "a=1^NQb=2^ORDERBYsys_id",
            "a=1^sys_id>1^NQb=2^ORDERBYsys_id^sys_id>1",
        ] == [c.kwargs["query"]["sysparm_query"] for c in client.get.call_args_list]

    def test_pagination_memory_efficient(self, client):
        client.get.side_effect = (
            Response(200, '{"result": [{"sys_id": "1"}]}'),
            Response(200, '{"result": [{"sys_id": "2"}]}'),
            EMPTY_PAGE,
        )
        t = table.TableClient(client, batch_size=1, memory_efficient=True)

        records = t.list_records("my_table")

        assert isinstance(records, types.GeneratorType)
        client.get.assert_not_called()
        assert dict(sys_id="1") == next(records)
        client.get.assert_called_once()
        assert [dict(sys_id="2")] == list(records)
        assert 3 == len(client.get.mock_calls)

    def test_pagination_display_value_all_without_value(self, client):
        client.get.return_value = Response(
            200, '{"result": [{"sys_id": {"display_value": "1"}}]}'
        )
        t = table.TableClient(client)

        with pytest.raises(errors.ServiceNowError, match="did not advance"):
            t.list_records("my_table")
        client.get.assert_called_once()

    def test_pagination_display_value_all(self, client):
        client.get.side_effect = (
            Response(
                200,
                '{"result": [{"sys_id": {"value": "1", "display_value": "1"}}]}',
            ),
            EMPTY_PAGE,
        )
        t = table.TableClient(client, batch_size=1)

        records = t.list_records("my_table", dict(sysparm_display_value="all"))

        assert [dict(sys_id=dict(value="1", display_value="1"))] == records
        client.get.assert_called_with(
            "api/now/table/my_table",
            query=dict(
                sysparm_exclude_reference_link="true",
                sysparm_display_value="all",
                sysparm_limit=1,
                sysparm_offset=0,
                sysparm_query="ORDERBYsys_id^sys_id>1",
            ),
        )

    def test_pagination_keeps_caller_no_count(self, client):
        client.get.return_value = EMPTY_PAGE
        t = table.TableClient(client)

        t.list_records("my_table", dict(sysparm_no_count=False))

        query = client.get.call_args.kwargs["query"]
        assert query["sysparm_no_count"] is False

    def test_pagination_adds_sys_id_to_fields(self, client):
        client.get.return_value = EMPTY_PAGE
        t = table.TableClient(client)

        t.list_records("my_table", dict(sysparm_fields="number,state"))

        query = client.get.call_args.kwargs["query"]
        assert "sys_id" in query["sysparm_fields"].split(",")

    def test_pagination_missing_sys_id(self, client):
        client.get.return_value = Response(200, '{"result": [{"a": 3}]}')
        t = table.TableClient(client)

        with pytest.raises(errors.ServiceNowError, match="did not advance"):
            t.list_records("my_table")

    def test_pagination_sys_id_not_advancing(self, client):
        client.get.return_value = Response(200, '{"result": [{"sys_id": "1"}]}')
        t = table.TableClient(client)

        with pytest.raises(errors.ServiceNowError, match="did not advance"):
            t.list_records("my_table")

    def test_pagination_does_not_disable_count(self, client):
        # x-total-count is needed to page past pages emptied by ACLs.
        client.get.return_value = EMPTY_PAGE
        t = table.TableClient(client)

        t.list_records("my_table")

        assert "sysparm_no_count" not in client.get.call_args.kwargs["query"]

    def test_pagination_stops_when_count_is_reached(self, client):
        client.get.return_value = page(["1"], count=1)
        t = table.TableClient(client)

        records = t.list_records("my_table")

        assert [dict(sys_id="1")] == records
        client.get.assert_called_once()

    def test_pagination_acl_short_page(self, client):
        # Records 1-4 exist, 2 is hidden by ACLs. sysparm_limit is applied
        # before ACLs, so the first page only holds record 1.
        client.get.side_effect = (
            page(["1"], count=4),
            page(["3"], count=3),
            page(["4"], count=1),
        )
        t = table.TableClient(client, batch_size=2)

        records = t.list_records("my_table")

        assert ["1", "3", "4"] == [r["sys_id"] for r in records]
        assert [
            ("ORDERBYsys_id", 0),
            ("ORDERBYsys_id^sys_id>1", 0),
            ("ORDERBYsys_id^sys_id>3", 0),
        ] == [
            (c.kwargs["query"]["sysparm_query"], c.kwargs["query"]["sysparm_offset"])
            for c in client.get.call_args_list
        ]

    def test_pagination_acl_empty_intermediate_page(self, client):
        # Records 1-5 exist, 2 and 3 are hidden by ACLs, so the second page
        # comes back empty even though records 4 and 5 follow.
        client.get.side_effect = (
            page(["1"], count=5),
            page([], count=4),
            page(["4", "5"], count=4),
        )
        t = table.TableClient(client, batch_size=2)

        records = t.list_records("my_table")

        assert ["1", "4", "5"] == [r["sys_id"] for r in records]
        assert [
            ("ORDERBYsys_id", 0),
            ("ORDERBYsys_id^sys_id>1", 0),
            ("ORDERBYsys_id^sys_id>1", 2),
        ] == [
            (c.kwargs["query"]["sysparm_query"], c.kwargs["query"]["sysparm_offset"])
            for c in client.get.call_args_list
        ]

    def test_pagination_acl_empty_first_page(self, client):
        client.get.side_effect = (
            page([], count=3),
            page(["3"], count=3),
        )
        t = table.TableClient(client, batch_size=2)

        records = t.list_records("my_table")

        assert ["3"] == [r["sys_id"] for r in records]
        assert [("ORDERBYsys_id", 0), ("ORDERBYsys_id", 2)] == [
            (c.kwargs["query"]["sysparm_query"], c.kwargs["query"]["sysparm_offset"])
            for c in client.get.call_args_list
        ]

    def test_pagination_acl_all_records_hidden(self, client):
        client.get.side_effect = (
            page([], count=3),
            page([], count=3),
        )
        t = table.TableClient(client, batch_size=2)

        records = t.list_records("my_table")

        assert [] == records
        assert 2 == len(client.get.mock_calls)

    def test_pagination_without_count_stops_at_empty_page(self, client):
        # Without x-total-count, an empty page cannot be told apart from the
        # end of the list, so paging stops there.
        client.get.side_effect = (
            Response(200, '{"result": [{"sys_id": "1"}]}'),
            EMPTY_PAGE,
            Response(200, '{"result": [{"sys_id": "4"}]}'),
        )
        t = table.TableClient(client, batch_size=2)

        records = t.list_records("my_table", dict(sysparm_no_count="true"))

        assert [dict(sys_id="1")] == records
        assert 2 == len(client.get.mock_calls)

    def test_pagination_by_offset_with_order_by(self, client):
        client.get.side_effect = (
            Response(
                200, '{"result": [{"a": 3, "b": "sys_id"}]}', {"X-Total-Count": "2"}
            ),
            Response(
                200, '{"result": [{"a": 2, "b": "sys_ie"}]}', {"X-Total-Count": "2"}
            ),
        )
        t = table.TableClient(client, batch_size=1)

        records = t.list_records("my_table", dict(sysparm_query="ORDERBYnumber"))

        assert [dict(a=3, b="sys_id"), dict(a=2, b="sys_ie")] == records
        assert 2 == len(client.get.mock_calls)
        base_query = dict(
            sysparm_exclude_reference_link="true",
            sysparm_limit=1,
            sysparm_query="ORDERBYnumber",
        )
        client.get.assert_any_call(
            "api/now/table/my_table", query=dict(base_query, sysparm_offset=0)
        )
        client.get.assert_any_call(
            "api/now/table/my_table", query=dict(base_query, sysparm_offset=1)
        )


class TestTableGetRecord:
    def test_single_match(self, client):
        client.get.side_effect = (
            Response(200, '{"result": [{"a": 3, "sys_id": "1"}]}'),
            EMPTY_PAGE,
        )
        t = table.TableClient(client)

        record = t.get_record("my_table", dict(our="query"))

        assert dict(a=3, sys_id="1") == record
        client.get.assert_called_with(
            "api/now/table/my_table",
            query=dict(
                sysparm_exclude_reference_link="true",
                our="query",
                sysparm_limit=1000,
                sysparm_offset=0,
                sysparm_query="ORDERBYsys_id^sys_id>1",
            ),
        )

    def test_multiple_matches(self, client):
        client.get.side_effect = (
            Response(
                200, '{"result": [{"a": 3, "sys_id": "1"}, {"b": 4, "sys_id": "2"}]}'
            ),
            EMPTY_PAGE,
        )
        t = table.TableClient(client)

        with pytest.raises(errors.ServiceNowError, match="2"):
            t.get_record("my_table", dict(our="query"))

    def test_zero_matches(self, client):
        client.get.return_value = Response(
            200, '{"result": []}', {"X-Total-Count": "0"}
        )
        t = table.TableClient(client)

        assert t.get_record("my_table", dict(our="query")) is None

    def test_zero_matches_fail(self, client):
        client.get.return_value = Response(
            200, '{"result": []}', {"X-Total-Count": "0"}
        )
        t = table.TableClient(client)

        with pytest.raises(errors.ServiceNowError, match="No"):
            t.get_record("my_table", dict(our="query"), must_exist=True)


class TestTableGetRecordBySysId:
    def test_get_record_by_sys_id(self, client):
        client.get.return_value = Response(
            200, '{"result": {"a": 3, "b": "sys_id"}}', {"X-Total-Count": "1"}
        )
        t = table.TableClient(client)

        record = t.get_record_by_sys_id("my_table", "sys_id")

        assert dict(a=3, b="sys_id") == record
        client.get.assert_called_with("api/now/table/my_table/sys_id")

    def test_get_record_by_sys_id_must_exists(self, client):
        client.get.return_value = Response(
            200, '{"result": {"a": 3, "b": "sys_id"}}', {"X-Total-Count": "1"}
        )
        t = table.TableClient(client)

        record = t.get_record_by_sys_id("my_table", "sys_id", must_exist=True)

        assert dict(a=3, b="sys_id") == record
        client.get.assert_called_with("api/now/table/my_table/sys_id")

    def test_get_record_by_sys_id_no_record(self, client):
        client.get.return_value = Response(
            404, '{"error": {"message": "no record found"}}', {}
        )
        t = table.TableClient(client)

        record = t.get_record_by_sys_id("my_table", "sys_id")

        assert not record
        client.get.assert_called_with("api/now/table/my_table/sys_id")

    def test_get_record_by_sys_id_no_record_must_exists(self, client):
        client.get.return_value = Response(
            404, '{"error": {"message": "no record found"}}', {}
        )
        t = table.TableClient(client)

        with pytest.raises(errors.ServiceNowError, match="No"):
            t.get_record_by_sys_id("my_table", "sys_id", must_exist=True)


class TestTableCreateRecord:
    def test_normal_mode(self, client):
        client.post.return_value = Response(201, '{"result": {"a": 3, "b": "sys_id"}}')
        t = table.TableClient(client)

        record = t.create_record("my_table", dict(a=4), False)

        assert dict(a=3, b="sys_id") == record
        client.post.assert_called_with(
            "api/now/table/my_table",
            dict(a=4),
            query=dict(sysparm_exclude_reference_link="true"),
        )

    def test_check_mode(self, client):
        client.post.return_value = Response(201, '{"result": {"a": 3, "b": "sys_id"}}')
        t = table.TableClient(client)

        record = t.create_record("my_table", dict(a=4), True)

        assert dict(a=4) == record
        client.post.assert_not_called()


class TestTableUpdateRecord:
    def test_normal_mode(self, client):
        client.patch.return_value = Response(200, '{"result": {"a": 3, "b": "sys_id"}}')
        t = table.TableClient(client)

        record = t.update_record("my_table", dict(sys_id="id"), dict(a=4), False)

        assert dict(a=3, b="sys_id") == record
        client.patch.assert_called_with(
            "api/now/table/my_table/id",
            dict(a=4),
            query=dict(sysparm_exclude_reference_link="true"),
        )

    def test_check_mode(self, client):
        client.patch.return_value = Response(200, '{"result": {"a": 3, "b": "sys_id"}}')
        t = table.TableClient(client)

        record = t.update_record("my_table", dict(sys_id="id"), dict(a=4), True)

        assert dict(sys_id="id", a=4) == record
        client.patch.assert_not_called()


class TestTableDeleteRecord:
    def test_normal_mode(self, client):
        client.delete.return_value = Response(204, "")
        t = table.TableClient(client)

        t.delete_record("my_table", dict(sys_id="id"), False)

        client.delete.assert_called_with("api/now/table/my_table/id")

    def test_check_mode(self, client):
        client.delete.return_value = Response(204, "")
        t = table.TableClient(client)

        t.delete_record("my_table", dict(sys_id="id"), True)

        client.delete.assert_not_called()


class TestFindUser:
    def test_user_name_lookup(self, table_client):
        table_client.get_record.return_value = dict(sys_id="1234", user_name="test")

        user = table.find_user(table_client, "test")

        assert dict(sys_id="1234", user_name="test") == user


class TestFindChangeRequest:
    def test_change_request_lookup(self, table_client):
        table_client.get_record.return_value = dict(sys_id="1234", number="TST123")

        user = table.find_change_request(table_client, "TST123")

        assert dict(sys_id="1234", number="TST123") == user


class TestFindConfigurationItem:
    def test_change_request_lookup(self, table_client):
        table_client.get_record.return_value = dict(sys_id="1234", name="TST123")

        user = table.find_change_request(table_client, "TST123")

        assert dict(sys_id="1234", name="TST123") == user
