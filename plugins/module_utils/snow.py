# -*- coding: utf-8 -*-
# Copyright: (c) 2024, Red Hat
#
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import gc
import logging

from . import errors
from .query import (
    append_condition_to_sysparm_query,
    set_sysparm_query_order_by,
    ensure_sys_id_in_fields,
)

logger = logging.getLogger(__name__)


class SNowClient:
    SUPPORTS_SYS_ID_PAGINATION = False

    def __init__(self, client, batch_size=1000, memory_efficient=False):
        self.client = client
        self.batch_size = batch_size
        self.memory_efficient = memory_efficient
        self._memory_cleanup_interval = 50  # Decrease for more frequent cleanup
        self._batch_count = 0

    def _can_paginate_lists_by_sys_id(self, sysparm_query):
        """
        Return True if lists can be paginated by sys_id.

        The client must support it (SUPPORTS_SYS_ID_PAGINATION), and the query
        must not contain its own ORDERBY, since pagination by sys_id has to
        order the results by sys_id.
        """
        return self.SUPPORTS_SYS_ID_PAGINATION and (
            sysparm_query is None or "ORDERBY" not in sysparm_query
        )

    def _cleanup_memory(self):
        """Force garbage collection to free memory"""
        gc.collect()
        logger.debug("Memory cleanup performed")

    def _log_batch(self, batch_size, offset, total):
        display = getattr(self.client, "display", None)
        if display:
            display.vvv(
                f"ServiceNow: Fetched {batch_size} records (offset={offset}, total={total})"
            )

    def list(self, api_path, query=None):
        """
        Return all records matching the query, as a generator when
        memory_efficient is enabled, otherwise as a list.
        """
        records = self._list_iter(api_path, query)
        if self.memory_efficient:
            return records  # generator
        return list(records)  # list

    def _list_iter(self, api_path, query=None):
        """
        Yield every record matching the query, fetching one page at a time.

        Pages are fetched by sys_id when possible, and by offset otherwise
        (see _can_paginate_lists_by_sys_id).
        """
        base_query = self._sanitize_query(query)
        base_query["sysparm_limit"] = self.batch_size
        sysparm_query = base_query.get("sysparm_query")

        if self._can_paginate_lists_by_sys_id(sysparm_query=sysparm_query):
            pages = self._paginated_list_by_sys_id(
                api_path=api_path, base_query=base_query
            )
        else:
            pages = self._paginated_list_by_count(
                api_path=api_path, base_query=base_query
            )

        for batch in pages:
            yield from batch

            self._batch_count += 1
            if self._batch_count % self._memory_cleanup_interval == 0:
                self._cleanup_memory()

    def _paginated_list_by_count(self, api_path, base_query):
        """
        Yield pages of records, using sysparm_offset to move between pages.

        Used when pagination by sys_id is not possible. Records inserted or
        deleted while listing shift the offsets, so records may be skipped or
        returned twice.
        """
        offset = 0
        total = 1  # Dummy value that ensures loop executes at least once

        while offset < total:
            batch, count = self._get_paginated_list_page(
                api_path, get_query=dict(base_query, sysparm_offset=offset), step=offset
            )

            yield batch

            # x-total-count is a Table API header; generic APIs may not send it.
            # Without it, total keeps its dummy value of 1, so the loop exits after
            # the first page and only the first batch_size records are returned.
            # Looping until an empty page would fix it, but could loop forever on
            # endpoints that ignore sysparm_offset.
            # Probably a latent bug.
            if count is not None:
                total = count
            elif len(batch) == 0:
                break

            offset += self.batch_size

    def _paginated_list_by_sys_id(self, api_path, base_query):
        """
        Yield pages of records ordered by sys_id. Each page starts after the
        last sys_id of the previous page.

        Unlike offsets, this is not affected by records being inserted or
        deleted while listing.

        ServiceNow applies sysparm_limit before ACLs, so a page can come back
        empty even though more records follow. When x-total-count is available,
        an empty page moves sysparm_offset forward from the same sys_id instead
        of ending the listing. Without it (e.g. sysparm_no_count is set), paging
        stops at the first empty page.

        If sysparm_fields is set, sys_id is added to it, so the returned
        records always include sys_id.

        Raises ServiceNowError if a page does not get past the previous one.
        """
        if base_query.get("sysparm_fields"):
            base_query = dict(
                base_query,
                sysparm_fields=ensure_sys_id_in_fields(base_query["sysparm_fields"]),
            )
        ordered_query = set_sysparm_query_order_by(
            base_query.get("sysparm_query"), field="sys_id"
        )

        last_sys_id = None
        offset = 0
        while True:
            sysparm_query = ordered_query
            if last_sys_id is not None:
                sysparm_query = append_condition_to_sysparm_query(
                    ordered_query, condition="sys_id>{0}".format(last_sys_id)
                )
            # remaining_count is the number of records matching this request's
            # query, i.e. after last_sys_id, counted before ACLs are applied.
            batch, remaining_count = self._get_paginated_list_page(
                api_path,
                get_query=dict(
                    base_query, sysparm_query=sysparm_query, sysparm_offset=offset
                ),
                step=offset,
            )
            yield batch

            if (
                remaining_count is not None
                and offset + self.batch_size >= remaining_count
            ):
                break  # Nothing left after last_sys_id
            if batch:
                last_sys_id = self._next_sys_id(batch, last_sys_id)
                offset = 0
            elif remaining_count is not None:
                # Every record on the page was hidden by ACLs
                offset += self.batch_size
            else:
                break  # Empty page, and no count to tell whether more records follow

    def _next_sys_id(self, batch, last_sys_id):
        """
        Return the sys_id of the last record in batch, to continue paging from.

        Raises ServiceNowError if it is missing or did not move past last_sys_id.
        """
        sys_id = self._extract_sys_id_from_record(batch[-1])
        if sys_id is None or sys_id == last_sys_id:
            raise errors.ServiceNowError(
                "Searching using sys_id (%s) did not advance. This is a bug." % sys_id
            )
        return sys_id

    def _get_paginated_list_page(self, api_path, get_query, step=None):
        """
        Fetch a single page. Return the records and the x-total-count header
        value, or None when the header is not present.

        step is only used for logging, e.g. the current offset.
        """
        response = self.client.get(
            api_path,
            query=get_query,
        )

        batch = response.json["result"]
        total = None
        if "x-total-count" in response.headers:
            total = int(response.headers["x-total-count"])

        self._log_batch(len(batch), step, total)
        return batch, total

    def get(self, api_path, query, must_exist=False):
        records = self.list(api_path, query)

        if len(records) > 1:
            raise errors.ServiceNowError(
                "{0} {1} records match the {2} query.".format(
                    len(records), api_path, query
                )
            )

        if must_exist and not records:
            raise errors.ServiceNowError(
                "No {0} records match the {1} query.".format(api_path, query)
            )

        return records[0] if records else None

    def get_by_sys_id(self, api_path, sys_id, must_exist=False):
        response = self.client.get("/".join([api_path.rstrip("/"), sys_id]))

        record = response.json.get("result", None)
        if must_exist and not record:
            raise errors.ServiceNowError(
                "No {0} records match the sys_id {1}.".format(api_path, sys_id)
            )

        return record

    def create(self, api_path, payload, query=None):
        response = self.client.post(
            api_path, payload, query=self._sanitize_query(query)
        )

        return response.json["result"]

    def update(self, api_path, sys_id, payload, query=None):
        response = self.client.patch(
            "/".join((api_path.rstrip("/"), sys_id)),
            payload,
            query=self._sanitize_query(query),
        )

        return response.json["result"]

    def delete(self, api_path, sys_id):
        self.client.delete("/".join((api_path.rstrip("/"), sys_id)))

    def _sanitize_query(self, query):
        query = query or dict()
        query.setdefault("sysparm_exclude_reference_link", "true")
        return query

    def _extract_sys_id_from_record(self, record):
        """
        Return the sys_id of a record, or None if the record has no sys_id.

        With sysparm_display_value=all, sys_id is a dict holding both the
        value and the display value; its value is returned in that case.
        """
        sys_id = record.get("sys_id", None)
        if isinstance(sys_id, dict):
            try:
                return sys_id["value"]
            except KeyError:
                return None

        return sys_id
