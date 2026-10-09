"""Positive SQL policy backed by PostgreSQL read-only transactions and timeouts."""
import re
import sqlglot
from sqlglot import exp
from ..registry import ToolError

# These functions neither read server files, make network requests nor run code.
FUNCTIONS={'abs','avg','ceil','ceiling','coalesce','concat','count','extract','floor','greatest','least','length','lower','max','min','nullif','round','sum','upper','st_area','st_asgeojson','st_buffer','st_centroid','st_contains','st_distance','st_dwithin','st_envelope','st_equals','st_extent','st_intersection','st_intersects','st_isvalid','st_length','st_makepoint','st_point','st_setsrid','st_srid','st_transform','st_union','st_within','st_x','st_y'}
DENIED_NAMES={'pg_catalog','information_schema','pg_toast'}

def identifier(value):
    if not isinstance(value,str) or not re.fullmatch('[A-Za-z_][A-Za-z0-9_]{0,62}',value):raise ToolError('database identifiers must contain letters, digits or underscores')
    if value.lower().startswith('pg_') or value.lower() in DENIED_NAMES:raise ToolError('system catalog access is not exposed')
    return value

def readonly(sql):
    try:trees=sqlglot.parse(sql,read='postgres')
    except sqlglot.errors.ParseError:raise ToolError('SQL could not be parsed') from None
    if len(trees)!=1 or not isinstance(trees[0],(exp.Select,exp.Union,exp.Intersect,exp.Except)):raise ToolError('one readonly SELECT is required')
    tree=trees[0]
    if sum(1 for _ in tree.walk())>1500:raise ToolError('SQL is too complex')
    blocked=(exp.Insert,exp.Update,exp.Delete,exp.Create,exp.Drop,exp.Alter,exp.Command,exp.Into,exp.Lock)
    for node in tree.walk():
        if isinstance(node,exp.Operator):raise ToolError("custom SQL operators are not exposed")
        if isinstance(node,blocked):raise ToolError('SQL writes, locks and commands are not exposed')
        if isinstance(node,exp.Table):
            if node.catalog:raise ToolError('cross-database access is not exposed')
            identifier(node.name)
            if node.db:identifier(node.db)
        if isinstance(node,exp.Dot) and any(isinstance(part,exp.Func) for part in node.walk()):raise ToolError("schema-qualified SQL functions are not exposed")
        if isinstance(node,(exp.Cast,exp.TryCast)):
            target=node.args.get("to")
            allowed_types={"BOOLEAN","SMALLINT","INT","BIGINT","DECIMAL","DOUBLE","FLOAT","TEXT","VARCHAR","CHAR","DATE","TIME","TIMESTAMP","TIMESTAMPTZ","INTERVAL","JSON","JSONB","GEOMETRY","GEOGRAPHY"}
            if not isinstance(target,exp.DataType) or getattr(target.this,"value",str(target.this)) not in allowed_types or target.args.get("expressions"):raise ToolError("SQL cast type is not exposed")
        if isinstance(node,exp.Func):
            name=node.name.lower() if isinstance(node,exp.Anonymous) else node.sql_name().lower()
            if name not in FUNCTIONS and not isinstance(node,(exp.Cast,exp.TryCast)):raise ToolError('SQL function is not permitted: '+name)
    return tree.sql(dialect='postgres')


def where_expression(sql,schema,table):
    identifier(schema);identifier(table)
    if not sql.strip():return ''
    query=readonly('SELECT 1 FROM "'+schema+'"."'+table+'" WHERE '+sql)
    tree=sqlglot.parse_one(query,read='postgres')
    if any(isinstance(node,exp.Query) and node is not tree for node in tree.walk()):raise ToolError('export filters cannot contain subqueries')
    if not isinstance(tree,exp.Select) or any(value is not None for key,value in tree.args.items() if key not in {'expressions','from_','where'}):raise ToolError('export filter must be one WHERE condition')
    condition=tree.args.get('where')
    if condition is None:raise ToolError('invalid export filter')
    return condition.this.sql(dialect='postgres')
