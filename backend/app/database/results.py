"""Bound database row transfer before Python receives large field values."""
import json,time
from uuid import uuid4
from psycopg import sql
from ..registry import ToolError

MAX_RESULT_BYTES=2*1024*1024


def rows(connection,query,*,deadline):
    """Server guards each JSON row; a cursor bounds aggregate client memory.

    Row JSON is assembled inside PostgreSQL. Only the size flag crosses the
    connection for a row exceeding the result limit. These guards do not make
    SQL a server resource sandbox; timeout and a readonly role are still needed.
    """
    wrapped=sql.SQL('WITH geospace_snapshot AS MATERIALIZED (SELECT to_jsonb(geospace_row) AS value FROM ({}) geospace_row) SELECT CASE WHEN octet_length(value::text) <= {} THEN value ELSE NULL END AS value,octet_length(value::text) > {} AS oversized FROM geospace_snapshot').format(query,sql.Literal(MAX_RESULT_BYTES),sql.Literal(MAX_RESULT_BYTES))
    values=[];byte_count=0
    with connection.cursor(name='gis_'+uuid4().hex) as cursor:
        cursor.execute(wrapped)
        while True:
            if time.monotonic()>deadline:raise ToolError('database operation exceeded its time budget',504)
            row=cursor.fetchone()
            if row is None:break
            if row['oversized']:raise ToolError('database row exceeds 2 MiB; select fewer fields or smaller geometries',413)
            # Decimal values are retained by the session JSON loader. This
            # count is conservative; the final artifact is checked separately.
            byte_count+=len(json.dumps(row['value'],ensure_ascii=False,default=str,separators=(',',':')).encode())
            if byte_count>MAX_RESULT_BYTES:raise ToolError('database result exceeds 2 MiB; select fewer rows or fields',413)
            values.append(row['value'])
    return values
