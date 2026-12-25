// Portable executable checks the actual production display model, not ArcGIS/WPF.
using System.Buffers.Binary;
using System.Text.Json;
using GeoSpace.Pro;

int checks=0;
void Ok(bool value,string note){if(!value)throw new Exception(note);checks++;}
void Throws(Action action,string note){try{action();}catch(InvalidOperationException){checks++;return;}throw new Exception(note);}
const string root="/v1/projects/p/assistant-results/t";
var v=new string('b',64);
Dictionary<string,object?> Row(string kind="map",string status="succeeded")=>new(){
 ["task_id"]="t",["name"]="版式\n图",["kind"]=kind,["status"]=status,["tool_id"]="layout.render",["updated_at"]="2026-12-25T06:00:00Z",
 ["artifact_id"]="a",["output_layer_id"]="layer",["resource"]=new{kind="artifact",id="a",version=v},
 ["metrics"]=new[]{new{label="有效像元",value=0,unit="个"}},["format"]="pdf",["preview_path"]=root+"/preview.png",["download_path"]=root+"/asset/pdf"};
ResultCatalog Parse(Dictionary<string,object?> row,string id="p")=>ResultCatalog.Read("p",JsonSerializer.SerializeToElement(new{project_id=id,results=new[]{row},truncated=false}));
var m=Parse(Row()).Rows.Single();
Ok(m.HasResult&&m.Layer==null&&m.PreviewPath==root+"/preview.png"&&m.DownloadPath==root+"/asset/pdf","map actions");
Ok(m.Title=="版式 图"&&m.Kicker=="已完成 · 专题图"&&m.Metrics=="有效像元：0 个"&&m.When.Length>0,"readable metadata including numeric zero");
Ok(m.InFilter(0)&&m.InFilter(1)&&!m.InFilter(2)&&!m.InFilter(3),"result filters");
foreach(var kind in new[]{"raster","vector"}){
 var r=Parse(Row(kind)).Rows.Single();Ok(r.Layer?.Version==v&&r.Layer.ResourceId=="a"&&r.PreviewPath==null&&r.DownloadPath==null,kind+" pinned import");
}
var report=Parse(Row("report")).Rows.Single();Ok(report.HasResult&&report.Layer==null&&report.DownloadPath==null&&report.Metrics.Length>0,"non-spatial report");
foreach(var state in new[]{"queued","running","cancelling","failed","cancelled","unknown"}){
 var r=Parse(Row("map",state)).Rows.Single();
 Ok(!r.HasResult&&r.Layer==null&&r.PreviewPath==null&&r.DownloadPath==null&&r.Metrics=="","incomplete state "+state);
 Ok(r.InFilter(2)==(state is "queued" or "running" or "cancelling")&&r.InFilter(3)==(state is "failed" or "cancelled"),"state filter");
}
foreach(var external in new[]{"https://outside.invalid/x",root+"/asset/pdf?x=1",root.Replace("/p/","/wrong/")+"/asset/pdf",root.Replace("/t","/other")+"/asset/pdf"}){
 var row=Row();row["download_path"]=external;Ok(Parse(row).Rows[0].DownloadPath==null,"external/wrong route refused");
}
foreach(var bad in new[]{"<script>","/../x","x\n","x:y"}){
 var row=Row();row["task_id"]=bad;Ok(Parse(row).Rows.Count==0,"invalid task ID");
}
{
 var row=Row("vector");row["resource"]=new{kind="artifact",id="other",version=v};
 Ok(Parse(row).Rows[0].Layer==null,"rebound output refused");
 row["resource"]=new{kind="artifact",id="a",version="not-a-version"};
 Ok(Parse(row).Rows[0].Layer==null,"unversioned output refused");
}
Throws(()=>Parse(Row(),"another-project"),"foreign catalog accepted");
Ok(ResultCatalog.ReadOne("p","t",JsonSerializer.SerializeToElement(new{project_id="p", result=Row()})).TaskId=="t","exact result");
Throws(()=>ResultCatalog.ReadOne("p","other",JsonSerializer.SerializeToElement(new{project_id="p", result=Row()})),"foreign detail task");
Throws(()=>ResultCatalog.ReadOne("x","t",JsonSerializer.SerializeToElement(new{project_id="p", result=Row()})),"foreign detail project");
var cap=ResultCatalog.Read("p",JsonSerializer.SerializeToElement(new {project_id="p",results=Enumerable.Range(0,48).Select(i=>new{task_id="t"+i}),truncated=false}));
Ok(cap.Rows.Count==40&&cap.Truncated,"bounded list");
byte[] img=Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAL/7X8tEwAAAABJRU5ErkJggg==");
ResultCatalog.CheckPng(img);checks++;
Throws(()=>ResultCatalog.CheckPng(new byte[48]),"non-PNG preview");
BinaryPrimitives.WriteUInt32BigEndian(img.AsSpan(16,4),9000);Throws(()=>ResultCatalog.CheckPng(img),"oversized preview");
Console.WriteLine(checks+" production display-model checks passed (.NET 6; no native ArcGIS/WPF).");

// Optional integration fixture: the response data of GET /assistant-results
// from a disposable service containing a real map, vector, raster and report.
if(args.Length==2){
 using var doc=JsonDocument.Parse(File.ReadAllBytes(args[0]));
 var actual=ResultCatalog.Read(args[1],doc.RootElement);
 Ok(actual.Rows.Any(r=>r.Kind=="map"&&r.PreviewPath!=null&&r.DownloadPath!=null),"actual map");
 Ok(actual.Rows.Any(r=>r.Kind=="raster"&&r.Layer!=null),"actual raster");
 Ok(actual.Rows.Any(r=>r.Kind=="vector"&&r.Layer!=null),"actual vector");
 Ok(actual.Rows.Any(r=>r.Kind=="report"&&r.Layer==null&&r.Metrics.Length!=0),"actual report");
 Console.WriteLine("Real catalog parsed by production C#: "+string.Join(" | ",actual.Rows.Select(r=>r.Kicker)));
}
