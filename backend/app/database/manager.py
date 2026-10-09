"""Parent-service-only PostgreSQL credentials and bounded readonly operations."""
import hashlib,json,os,threading,weakref,time
from functools import partial
from contextlib import contextmanager
from datetime import datetime,timezone,date
from decimal import Decimal
from uuid import uuid4,UUID
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import set_json_loads
from ..registry import ToolError
from ..geometry import checked_collection
from ..json_values import validate_web_json_numbers
from . import storage
from .sql_policy import identifier,readonly,where_expression
from .results import rows as bounded_rows,MAX_RESULT_BYTES


def public_scalar(value):
    if isinstance(value,(datetime,date)):return value.isoformat()
    if isinstance(value,(UUID,)):return str(value)
    if isinstance(value,int) and not isinstance(value,bool) and abs(value)>2**53-1:return str(value)
    if isinstance(value,Decimal):
        floating=float(value)
        return floating if Decimal(str(floating))==value and abs(floating)<=2**53-1 else str(value)
    if isinstance(value,(bytes,memoryview)):return bytes(value).hex()
    if isinstance(value,dict):return {str(key):public_scalar(item) for key,item in value.items()}
    if isinstance(value,(list,tuple)):return [public_scalar(item) for item in value]
    return value

def bounded(value):
    value=public_scalar(value);validate_web_json_numbers(value)
    blob=json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
    if len(blob)>MAX_RESULT_BYTES:raise ToolError('database result exceeds 2 MiB; select fewer rows or fields',413)
    return value

class DatabaseManager:
    def __init__(self):
        self._credentials={};self._lock=threading.RLock();self._slots=threading.BoundedSemaphore(4)

    def connected(self,id):
        with self._lock:return id in self._credentials

    def disconnect(self,id):
        with self._lock:self._credentials.pop(id,None)

    @contextmanager
    def session(self,params):
        if os.environ.get('PGSERVICE'):raise ToolError('PGSERVICE connections are not enabled; use explicit database settings',503)
        if not self._slots.acquire(timeout=1):raise ToolError('database service is busy; retry shortly',503)
        connection=None
        try:
            connection=psycopg.connect(host=params['host'],port=params['port'],dbname=params['dbname'],user=params['user'],password=params['password'],sslmode=params['sslmode'],connect_timeout=5,row_factory=dict_row,passfile=os.devnull)
            set_json_loads(partial(json.loads,parse_float=Decimal),connection)
            connection.read_only=True
            connection.execute('SET LOCAL statement_timeout = 5000')
            connection.execute('SET LOCAL lock_timeout = 1000')
            connection.execute('SET LOCAL idle_in_transaction_session_timeout = 8000')
            connection.execute("SET LOCAL search_path = pg_catalog, public")
            yield connection
            connection.rollback()
        except psycopg.Error:raise ToolError('database operation failed; check connection, permissions, spatial metadata or query bounds',502) from None
        finally:
            if connection is not None:connection.close()
            self._slots.release()

    def connect(self,store,project_id,request,*,connection_id=None):
        previous=storage.get(store,connection_id,project_id) if connection_id else None
        allowed={host.strip().lower() for host in os.environ.get('GEOSPACE_DB_HOSTS','127.0.0.1,localhost,::1').split(',') if host.strip()}
        if request.host.lower() not in allowed:raise ToolError('database host is not allowed by this GIS service',422)
        password=request.password.get_secret_value()
        if len(password)>1024 or chr(0) in password:raise ToolError('invalid database credentials',422)
        params={key:getattr(request,key) for key in ('host','port','dbname','user','sslmode')};params['password']=password
        public={key:value for key,value in params.items() if key!='password'}
        if previous and any(previous[key]!=public[key] for key in public):raise ToolError('reconnection keeps its database identity; create a new connection to change host, database, user or SSL mode')
        with self.session(params) as connection:
            version=connection.execute('SELECT version() AS version').fetchone()['version']
            extension=connection.execute("SELECT extversion FROM pg_extension WHERE extname='postgis'").fetchone()
        if extension is None:raise ToolError('PostGIS extension is required in the selected database')
        public={key:value for key,value in params.items() if key!='password'}
        record={**public,'id':connection_id or str(uuid4()),'kind':'postgis','name':request.name,'project_id':project_id,'server_version':version.split(',')[0],'postgis_version':extension['extversion'] if extension else None,'created_at':previous['created_at'] if previous else datetime.now(timezone.utc).isoformat(),'version':hashlib.sha256(json.dumps(public,sort_keys=True).encode()).hexdigest()}
        storage.put(store,record,replace=previous is not None)
        with self._lock:self._credentials[record['id']]=params
        return {**record,'connected':True}

    def credentials(self,id):
        with self._lock:
            if id not in self._credentials:raise ToolError('database credentials expired; reconnect in the database panel',503)
            return dict(self._credentials[id])

    def tables(self,connection):
        rows=connection.execute("SELECT f_table_schema AS schema_name,f_table_name AS table_name,f_geometry_column AS geometry_column,coord_dimension,srid,type,'geometry' AS storage_type FROM geometry_columns UNION ALL SELECT f_table_schema,f_table_name,f_geography_column,coord_dimension,srid,type,'geography' FROM geography_columns ORDER BY 1,2,3 LIMIT 1001").fetchall()
        if len(rows)>1000:raise ToolError('database contains more than 1000 spatial column entries',413)
        return [row for row in rows if not row['schema_name'].startswith('pg_') and row['schema_name']!='information_schema']

    def table(self,connection,schema,table):
        identifier(schema);identifier(table)
        matches=[row for row in self.tables(connection) if row['schema_name']==schema and row['table_name']==table]
        if len(matches)!=1:raise ToolError('select a table with exactly one registered spatial column',422)
        info=dict(matches[0]);identifier(info['geometry_column'])
        columns=connection.execute('SELECT column_name,data_type,udt_name,is_nullable FROM information_schema.columns WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position LIMIT 201',(schema,table)).fetchall()
        if len(columns)>200:raise ToolError('table exceeds 200 columns',413)
        info['fields']=columns
        query=sql.SQL('SELECT COUNT(*) AS row_count FROM {}.{}').format(sql.Identifier(schema),sql.Identifier(table));info.update(connection.execute(query).fetchone())
        geom=sql.Identifier(info['geometry_column'])
        srids=connection.execute(sql.SQL('SELECT MIN(ST_SRID({}::geometry)) AS minimum,MAX(ST_SRID({}::geometry)) AS maximum FROM {}.{} WHERE {} IS NOT NULL').format(geom,geom,sql.Identifier(schema),sql.Identifier(table),geom)).fetchone()
        info['observed_srid']=srids['minimum'] if srids['minimum']==srids['maximum'] else None
        info['mixed_srid']=srids['minimum']!=srids['maximum']
        info['bounds']=None
        if not info['mixed_srid'] and info['srid'] and info['observed_srid'] in (None,info['srid']):
            extent=connection.execute(sql.SQL('SELECT ST_XMin(e) AS west,ST_YMin(e) AS south,ST_XMax(e) AS east,ST_YMax(e) AS north FROM (SELECT ST_Extent(ST_Transform({}::geometry,4326)) AS e FROM {}.{}) extent').format(geom,sql.Identifier(schema),sql.Identifier(table))).fetchone()
            if extent['west'] is not None:info['bounds']=[extent[key] for key in ('west','south','east','north')]
        info['bounds_crs']='EPSG:4326'
        # information_schema.table_constraints hides keys from SELECT-only roles.
        # This owned metadata query reads the selected relation's actual PK order.
        info['primary_keys']=[row['column_name'] for row in connection.execute("SELECT a.attname AS column_name FROM pg_index i JOIN pg_class t ON t.oid=i.indrelid JOIN pg_namespace n ON n.oid=t.relnamespace JOIN LATERAL unnest(i.indkey) WITH ORDINALITY k(attnum,position) ON true JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=k.attnum WHERE i.indisprimary AND n.nspname=%s AND t.relname=%s ORDER BY k.position",(schema,table)).fetchall()]
        return info

    def operate(self,store,project_id,tool_id,data):
        record=storage.get(store,data.connection.id,project_id)
        source={'kind':'connection','id':record['id'],'version':record['version'],'provider':'postgis','dbname':record['dbname']}
        if tool_id=='db.status':return {'type':'DatasetSummary','connection':{**record,'connected':self.connected(record['id'])}},[source]
        params=self.credentials(record['id'])
        deadline=time.monotonic()+10
        with self.session(params) as connection:
            if tool_id=='db.tables':artifact={'type':'DatasetSummary','tables':self.tables(connection)}
            elif tool_id=='db.table_info':artifact={'type':'DatasetSummary','table':self.table(connection,data.schema_name,data.table)}
            elif tool_id=='db.query':
                statement=readonly(data.sql)
                description=connection.execute(sql.SQL('SELECT * FROM ({}) geospace_rows LIMIT 0').format(sql.SQL(statement))).description
                columns=[column.name for column in description]
                if len(columns)>200:raise ToolError('query exceeds 200 columns',413)
                if len(columns)!=len(set(columns)):raise ToolError('query column names must be unique; use SQL aliases')
                wrapped=sql.SQL('SELECT * FROM ({}) AS geospace_rows LIMIT {}').format(sql.SQL(statement),sql.Literal(data.limit+1))
                rows=bounded_rows(connection,wrapped,deadline=deadline)
                artifact={'type':'DatasetSummary','columns':columns,'rows':rows[:data.limit],'returned_rows':min(len(rows),data.limit),'truncated':len(rows)>data.limit}
            elif tool_id=='db.export':
                info=self.table(connection,data.schema_name,data.table);geom=info['geometry_column'];srid=info['srid']
                if data.source_crs:
                    supplied=int(data.source_crs[5:])
                    if srid and srid!=supplied:raise ToolError('source_crs conflicts with registered PostGIS SRID')
                    srid=supplied
                if info['mixed_srid']:raise ToolError('table has mixed geometry SRIDs; normalize it before importing')
                observed=info['observed_srid']
                if observed not in (None,0,srid):raise ToolError('row geometry SRID conflicts with spatial metadata')
                if not srid:raise ToolError('source geometry SRID is unknown; specify source_crs')
                geometry=sql.SQL('ST_Transform(ST_SetSRID((t.{})::geometry,{}),4326)').format(sql.Identifier(geom),sql.Literal(srid))
                where=where_expression(data.where,data.schema_name,data.table)
                clause=sql.SQL(' AND ('+where+')') if where else sql.SQL('')
                order=sql.SQL(',').join(sql.Identifier(key) for key in info['primary_keys']) if info['primary_keys'] else sql.SQL('to_jsonb(t)::text')
                query=sql.SQL('SELECT ST_AsGeoJSON({}) AS geometry,to_jsonb(t)-{} AS properties FROM {}.{} t WHERE t.{} IS NOT NULL AND NOT ST_IsEmpty((t.{})::geometry){} ORDER BY {} LIMIT {}').format(geometry,sql.Literal(geom),sql.Identifier(data.schema_name),sql.Identifier(data.table),sql.Identifier(geom),sql.Identifier(geom),clause,order,sql.Literal(data.limit+1))
                rows=bounded_rows(connection,query,deadline=deadline);features=[];occurrences={}
                for row in rows[:data.limit]:
                    properties=public_scalar(row['properties']);keys=info['primary_keys']
                    identity=json.dumps([properties[key] for key in keys],ensure_ascii=False,separators=(',',':')) if keys else hashlib.sha256(json.dumps(row,default=str,sort_keys=True).encode()).hexdigest()
                    if not keys:
                        occurrences[identity]=occurrences.get(identity,0)+1
                        identity+=':'+str(occurrences[identity])
                    features.append({'type':'Feature','id':identity,'geometry':json.loads(row['geometry']),'properties':properties})
                artifact=checked_collection({'type':'FeatureCollection','features':features,'metadata':{'provider':'postgis','schema_name':data.schema_name,'table':data.table,'source_crs':'EPSG:'+str(srid),'output_crs':'EPSG:4326','truncated':len(rows)>data.limit,'identity_policy':'primary key tuple; content hash plus duplicate occurrence when no primary key'}})
            else:raise ToolError('unknown database operation',404)
        if time.monotonic()>deadline:raise ToolError('database operation exceeded its time budget',504)
        artifact=bounded(artifact);source['snapshot_version']=hashlib.sha256(json.dumps(artifact,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        return artifact,[source]

_managers=weakref.WeakKeyDictionary();_manager_lock=threading.Lock()
def manager_for(store):
    with _manager_lock:
        if store not in _managers:_managers[store]=DatabaseManager()
        return _managers[store]
