"""Private lease-bound IPC; worker processes never receive database credentials."""
import hmac,json,os,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler
from urllib.error import HTTPError,URLError
from ..registry import ToolError,StagedResult,get_registration
from ..workspace_store import now
from .manager import manager_for,MAX_RESULT_BYTES

class DatabaseBroker:
    def __init__(self,repository):
        self.repository=repository
        broker=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                try:
                    if self.headers.get('Transfer-Encoding') or self.headers.get('Content-Length','0')!='0':raise ToolError('broker accepts no request body',400)
                    parts=self.path.split('/')
                    if len(parts)!=3 or parts[1]!='operation' or not parts[2]:raise ToolError('unknown broker operation',404)
                    task_id=parts[2];token=self.headers.get('X-Geospace-Lease','')
                    task=broker.authorize(task_id,token)
                    registration=get_registration(task.request.tool_id)
                    if registration is None or registration.provider!='postgis':raise ToolError('operation is not a database task',403)
                    data=registration.model.model_validate(task.request.input)
                    artifact,sources=manager_for(repository.store).operate(repository.store,task.project_id,task.request.tool_id,data)
                    broker.authorize(task_id,token)
                    result={'artifact':artifact,'sources':sources};status=200
                except ToolError as error:result={'error':str(error)};status=error.status_code
                except Exception:result={'error':'database broker operation failed'};status=500
                blob=json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
                try:
                    self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(blob)));self.end_headers();self.wfile.write(blob)
                except (BrokenPipeError,ConnectionResetError):pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.server.daemon_threads=True
        self.origin='http://127.0.0.1:'+str(self.server.server_port)
        self.thread=threading.Thread(target=self.server.serve_forever,name='gis-database-broker',daemon=True)
        self.thread.start()

    def authorize(self,task_id,token):
        with self.repository.store._connect() as connection:
            row=connection.execute('SELECT project_id,lease_token,status,lease_until FROM gis_tasks WHERE id=?',(task_id,)).fetchone()
            if not row or not token or not hmac.compare_digest(token,row[1] or '') or row[2]!='running' or (row[3] or 0)<now().timestamp():raise ToolError('database task lease is invalid',409)
            return self.repository._task(connection,row[0],task_id)

    def stop(self):
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=2)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def execute(data,store):
    """Only durable project tasks have the publication fence and broker lease."""
    if not all(hasattr(store,key) for key in ('project_id','task_id','token')):raise ToolError('database operations require the project task API')
    origin=os.environ.get('GEOSPACE_TASK_BROKER','')
    url=urlsplit(origin)
    if url.scheme!='http' or url.hostname!='127.0.0.1' or not url.port or url.path or url.query or url.fragment or url.username or url.password:raise ToolError('database task broker is unavailable',503)
    request=Request(origin+'/operation/'+store.task_id,data=b'',headers={'X-Geospace-Lease':store.token},method='POST')
    try:
        # IPC must stay on the literal loopback endpoint even on hosts using
        # global web proxies; redirects never carry a lease to another origin.
        opener=build_opener(ProxyHandler({}),NoRedirect())
        with opener.open(request,timeout=15) as response:blob=response.read(MAX_RESULT_BYTES+65537)
    except HTTPError as error:
        try:message=json.loads(error.read(4096)).get('error','database task failed')
        except (ValueError,UnicodeDecodeError):message='database task failed'
        raise ToolError(message,error.code if 400<=error.code<=599 else 502) from None
    except (URLError,TimeoutError):raise ToolError('database task broker unavailable or timed out',503) from None
    if len(blob)>MAX_RESULT_BYTES+65536:raise ToolError('database broker result exceeds limit',413)
    result=json.loads(blob)
    return StagedResult(result['artifact'],result['sources'])
