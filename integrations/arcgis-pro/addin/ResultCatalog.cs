// Display model only: no WPF, ArcPy, URLs from the service, or GIS side effects.
using System;
using System.Buffers.Binary;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace GeoSpace.Pro {
 internal sealed record ResultLayer(string Id,string Name,string ResourceId,string Version);
 internal sealed record ProResult(string TaskId,string Title,string Status,string Kind,string Tool,string When,
  string? ArtifactId,ResultLayer? Layer,string Metrics,string? PreviewPath,string? DownloadPath,string? Format) {
  public bool HasResult=>Status=="succeeded"&&ArtifactId!=null;
  public string Kicker=>StatusLabel(Status)+" · "+KindLabel(Kind);
  public string Meta=>Kicker+"\n"+Tool+(When.Length>0?" · "+When:"");
  public string Hint=>!HasResult?Status switch{
    "running" or "queued" or "cancelling"=>"任务尚未结束。稍后刷新；不会把中间数据加入地图。",
    "failed" or "cancelled"=>"没有可用成果。可在任务详情核对状态与原因。",
    _=>"没有已登记的正式成果。"
   }:Kind switch{
    "vector" or "raster"=>Layer==null?"当前工程中没有与该成果版本匹配的图层；不允许回载。":"可加入已核对版本的副本；不改原始数据，也不移动当前视图。",
    "map"=>"预览使用工程生成的 PNG；排版原件单独保存，不作为地理图层。",
    "report" or "document"=>"这是非空间成果，可在任务详情查看；不作为地理图层。",
    _=>"可在任务详情查看记录。"};
  public bool InFilter(int index)=>index switch{1=>HasResult,2=>Status is "queued" or "running" or "cancelling",3=>Status is "failed" or "cancelled",_=>true};
  public static string KindLabel(string kind)=>kind switch{"map"=>"专题图","raster"=>"栅格","vector"=>"矢量","report"=>"统计报告","document"=>"文档",_=>"任务"};
  public static string StatusLabel(string s)=>s switch{"queued"=>"排队中","running"=>"运行中","cancelling"=>"取消中","cancelled"=>"已取消","succeeded"=>"已完成","failed"=>"失败",_=>"未知状态"};
 }

 internal sealed record ResultCatalog(IReadOnlyList<ProResult> Rows,bool Truncated) {
  internal static bool ValidId(string? s)=>s!=null&&Regex.IsMatch(s,@"\A[A-Za-z0-9-]{1,128}\z");
  internal static bool ValidVersion(string? s)=>s!=null&&Regex.IsMatch(s,@"\A(?:sha256:)?[0-9A-Fa-f]{64}\z");
  internal static string? Str(JsonElement e,string key)=>e.ValueKind==JsonValueKind.Object&&e.TryGetProperty(key,out var v)&&v.ValueKind==JsonValueKind.String?v.GetString():null;
  internal static string Plain(string? s,int limit)=>new string((s??"").Select(c=>char.IsControl(c)?' ':c).Where(c=>CharUnicodeInfo.GetUnicodeCategory(c)!=UnicodeCategory.Format).Take(limit).ToArray()).Trim();
  static string When(string? value)=>DateTimeOffset.TryParse(value,CultureInfo.InvariantCulture,DateTimeStyles.AssumeUniversal,out var t)?t.ToLocalTime().ToString("yyyy-MM-dd HH:mm zzz",CultureInfo.CurrentCulture):"";
  internal static string? Mime(string? format)=>format switch{"png"=>"image/png","jpg"=>"image/jpeg","pdf"=>"application/pdf","svg"=>"image/svg+xml",_=>null};
  static string ReadMetrics(JsonElement row){
   if(!row.TryGetProperty("metrics",out var metrics)||metrics.ValueKind!=JsonValueKind.Array)return "";
   var lines=new List<string>();
   foreach(var m in metrics.EnumerateArray().Take(12)){
    string label=Plain(Str(m,"label"),64);if(label.Length==0||!m.TryGetProperty("value",out var value))continue;
    string val=Plain(value.ValueKind==JsonValueKind.String?value.GetString():value.ValueKind==JsonValueKind.Number?value.GetRawText():null,110);
    if(val.Length==0)continue;
    string unit=Plain(Str(m,"unit"),24);
    lines.Add(label+"："+val+(unit.Length>0?" "+unit:""));
   }
   return string.Join("\n",lines);
  }
  public static ResultCatalog Read(string pid,JsonElement data){
   if(!ValidId(pid)||Str(data,"project_id")!=pid||!data.TryGetProperty("results",out var rows)||rows.ValueKind!=JsonValueKind.Array)
    throw new InvalidOperationException("成果目录不属于当前工程或格式不兼容；请核对服务版本。");
   var items=new List<ProResult>();var seen=new HashSet<string>();
   foreach(var raw in rows.EnumerateArray().Take(40)){
    var id=Str(raw,"task_id");if(!ValidId(id)||!seen.Add(id!))continue;
    string state=Str(raw,"status")??"",kind=Str(raw,"kind")??"task";
    var aid=Str(raw,"artifact_id");bool success=state=="succeeded"&&ValidId(aid);
    var lid=Str(raw,"output_layer_id");ResultLayer? layer=null;
    string title=Plain(Str(raw,"name"),180);if(title.Length==0)title=Plain(Str(raw,"tool_id"),100);if(title.Length==0)title="工程任务";
    if(success&&(kind=="raster"||kind=="vector")&&ValidId(lid)&&raw.TryGetProperty("resource",out var r)&&
       Str(r,"kind")=="artifact"&&Str(r,"id")==aid&&ValidVersion(Str(r,"version")))
     layer=new ResultLayer(lid!,title,aid!,Str(r,"version")!);
    var route="/v1/projects/"+pid+"/assistant-results/"+id;
    bool map=success&&kind=="map";var fmt=Str(raw,"format");
    // Construct routes ourselves. Even a same-origin URL or another task's
    // plausible-looking asset path must match this project's exact contract.
    string? preview=map&&Str(raw,"preview_path")==route+"/preview.png"?route+"/preview.png":null;
    string? download=map&&Mime(fmt)!=null&&Str(raw,"download_path")==route+"/asset/"+fmt?route+"/asset/"+fmt:null;
    items.Add(new ProResult(id!,title,state,kind,Plain(Str(raw,"tool_id"),100),When(Str(raw,"updated_at")),success?aid:null,layer,
      success?ReadMetrics(raw):"",preview,download,download==null?null:fmt));
   }
   return new ResultCatalog(items,rows.GetArrayLength()>40||(data.TryGetProperty("truncated",out var trunc)&&trunc.ValueKind==JsonValueKind.True));
  }
  public static ProResult ReadOne(string pid,string tid,JsonElement data){
   if(!ValidId(pid)||!ValidId(tid)||Str(data,"project_id")!=pid||!data.TryGetProperty("result",out var row)||Str(row,"task_id")!=tid)
    throw new InvalidOperationException("成果详情与当前工程或任务不匹配。");
   return Read(pid,JsonSerializer.SerializeToElement(new{project_id=pid,results=new[]{row}})).Rows.Single();
  }
  // Ask WPF to decode only verified, bounded PNG rasters. Never dispatch SVG,
  // HTML or data:/file: URIs to a WebView or shell for preview.
  public static void CheckPng(ReadOnlySpan<byte> bytes){
   ReadOnlySpan<byte> magic=stackalloc byte[]{137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82};
   if(bytes.Length<33||!bytes[..16].SequenceEqual(magic))throw new InvalidOperationException("服务未返回有效的 PNG 预览。");
   uint w=BinaryPrimitives.ReadUInt32BigEndian(bytes.Slice(16,4)),h=BinaryPrimitives.ReadUInt32BigEndian(bytes.Slice(20,4));
   if(w==0||h==0||w>8192||h>8192||(ulong)w*h>24000000)throw new InvalidOperationException("预览图尺寸超过侧栏上限，请在工作台查看。");
  }
 }
}
