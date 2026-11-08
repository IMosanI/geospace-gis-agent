// JSON is encoded inside a quoted Python string. Model names and parameters
// cannot terminate a code literal or become executable Python expressions.
export function pythonModelScript(graph,projectId){
 const needsBrowser=graph.nodes.some(node=>node.kind==='tool'&&typeof node.implementation_id==='string'&&node.implementation_id.startsWith('browser-'));
 return [
  '# GeoSpace processing model. Uses the same validated GIS service as DSH.',
  ...(needsBrowser?['# 此模型包含浏览器节点：需打开工作台并确认执行；Python 脚本仅提交和观察模型。',
    '# Browser execution requires confirmation in the open GeoSpace workbench. This is not a standalone offline Python computation.']:[]),
  '# Rebind layer IDs when using a different project. No API keys are included.',
  'import json, os, time, uuid, urllib.request',
  'BASE = os.environ.get("GEOSPACE_URL", "http://127.0.0.1:18768").rstrip("/")',
  'PROJECT = os.environ.get("GEOSPACE_PROJECT", '+JSON.stringify(projectId)+')',
  'GRAPH = json.loads('+JSON.stringify(JSON.stringify(graph))+')',
  'http = urllib.request.build_opener(urllib.request.ProxyHandler({}))',
  'def call(path, body=None):',
  '    raw = None if body is None else json.dumps(body).encode("utf-8")',
  '    request = urllib.request.Request(BASE + path, data=raw, headers={"Content-Type": "application/json"})',
  '    with http.open(request, timeout=30) as response:',
  '        return json.load(response)',
  'root = "/v1/projects/" + PROJECT',
  'check = call(root + "/models/validate", GRAPH)',
  'if not check["valid"]: raise ValueError(check["issues"])',
  'model = call(root + "/models", {"graph": GRAPH})',
  'run = call(root + "/model-runs", {"model_id": model["id"], "revision": model["revision"], "request_key": str(uuid.uuid4())})',
  ...(needsBrowser?['print("模型已提交；请打开 GeoSpace 工作台，确认浏览器节点执行。Run ID: " + run["id"], flush=True)']:[]),
  'deadline = time.monotonic() + 3600',
  'while run["status"] in ("queued", "running", "cancelling"):',
  '    if time.monotonic() > deadline: raise TimeoutError("Observation timed out; the GIS run continues. Run ID: " + run["id"])',
  '    time.sleep(0.5)',
  '    run = call(root + "/model-runs/" + run["id"])',
  'print(json.dumps(run, ensure_ascii=False, indent=2))',
  'if run["status"] != "succeeded": raise RuntimeError(run.get("error") or run["status"])',
  ''
 ].join('\n');
}
