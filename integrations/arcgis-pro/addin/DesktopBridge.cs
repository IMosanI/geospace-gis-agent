using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using ArcGIS.Core.Geometry;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;

namespace GeoSpace.Pro {
 public partial class AssistantView {
  // A connection is tied to one GeoSpace project AND one native map. The
  // default is off; no feature values, OIDs, provider URI or path go on wire.
  sealed class Live {
   public readonly string Origin,Pid,Sid,MapKey;
   public readonly bool Share,Follow;
   public readonly CancellationTokenSource Stop=new();
   public readonly HashSet<string> Seen=new();
   public bool Baseline,Working;
   public long Sequence;
   public string? Last;
   public DateTime LastSent;
   public Live(string origin,string pid,string mapKey,bool share,bool follow) {
    Origin=origin;Pid=pid;MapKey=mapKey;Share=share;Follow=follow;Sid=Guid.NewGuid().ToString("D");
   }
  }

  readonly DispatcherTimer bridgeTimer=new(){Interval=TimeSpan.FromSeconds(4)};
  Live? live;
  bool switching;
  long connectionGeneration;
  static string SafeId(string? value)=>value!=null&&Regex.IsMatch(value,@"\A[A-Za-z0-9-]{1,128}\z")?value:throw new Exception("无效或未选择的 GeoSpace 工程或图层 ID");
  static string Hash(string s)=>Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(s))).ToLowerInvariant();
  static string? MapKey() {
   // The map can disappear while Pro is closing a project; a missing key
   // must stop sharing/following rather than escape a dispatcher callback.
   try {
    string? project=Project.Current?.URI,map=MapView.Active?.Map?.URI;
    if(string.IsNullOrEmpty(project)||string.IsNullOrEmpty(map))return null;
    // Passed only to local GP to re-check its destination, never to HTTP.
    return Hash(project.Replace('/','\\')+"\n"+map);
   }catch{return null;}
  }
  bool SameTarget(string origin,string pid) {
   try{return Projects.SelectedValue as string==pid&&Origin()==origin;}catch{return false;}
  }
  bool Current(Live s)=>ReferenceEquals(live,s)&&!s.Stop.IsCancellationRequested&&IsVisible&&SameTarget(s.Origin,s.Pid)&&MapKey()==s.MapKey;
  void InitDesktopBridge(){
   InitMapLinks();
   bridgeTimer.Tick+=async(_,__)=>{if(live!=null)await TickBridge(live);};
   Endpoint.TextChanged+=(_,__)=>DisconnectPanel();
   IsVisibleChanged+=(_,__)=>{if(!IsVisible){connectionGeneration++;ResetBridge();ResetWorkspace();}else BindWorkspace();};
   Unloaded+=(_,__)=>{connectionGeneration++;ResetBridge();ResetWorkspace();};
  }
  void DisconnectClick(object sender,RoutedEventArgs e)=>DisconnectPanel();
  void DisconnectPanel(){connectionGeneration++;ResetBridge();Projects.ItemsSource=null;ResetWorkspace();DisconnectButton.IsEnabled=false;ConnectionHint.Text="已断开；不会保留或重放上一工程的成果。";}
  void EndSession(){
   bridgeTimer.Stop();var s=live;live=null;
   if(s==null)return;
   s.Stop.Cancel();
   // Close is best effort. Expiry also removes metadata after service failure.
   if(s.Share)_=Close(s.Origin,s.Pid,s.Sid);
   if(!s.Working)s.Stop.Dispose();
  }
  async Task Close(string origin,string pid,string sid) {
   try{using var limit=new CancellationTokenSource(TimeSpan.FromSeconds(4));
       await ApiAt(origin,"/v1/projects/"+pid+"/desktop-sessions/"+sid+"/close",limit.Token,new{});}
   catch{/* A disconnected local service expires the bounded ephemeral session. */}
  }
  void ResetBridge(){
   ResetMapLinks();
   EndSession();switching=true;
   try{if(ShareContext!=null)ShareContext.IsChecked=false;if(FollowResults!=null)FollowResults.IsChecked=false;}
   finally{switching=false;}
   if(BridgeStatus!=null)BridgeStatus.Text="桌面联动已关闭";
  }
  async void OnBridgeOption(object sender,RoutedEventArgs e){
   if(switching||!IsInitialized||!IsVisible)return;
   EndSession();
   try {
    bool share=ShareContext.IsChecked==true,follow=FollowResults.IsChecked==true;
    if(!share&&!follow){BridgeStatus.Text="桌面联动已关闭";return;}
    var s=new Live(Origin(),Pid(),MapKey()??throw new Exception("请先打开一个有活动地图的 Pro 工程"),share,follow);
    live=s;bridgeTimer.Start();BridgeStatus.Text="正在建立本次连接的基线…";await TickBridge(s);
   }catch(Exception ex){ResetBridge();BridgeStatus.Text=ErrorSummary(ex.Message);}
  }
  async Task<JsonElement> ApiAt(string origin,string path,CancellationToken token,object? body=null) {
   object envelope=body==null?(object)new{method="GET",path}:new{method="POST",path,body};
   // Polls and heartbeats target loopback; do not wait out the 90 s session
   // expiry on an unresponsive local service. Close uses a tighter outer 4 s.
   using var deadline=CancellationTokenSource.CreateLinkedTokenSource(token);
   deadline.CancelAfter(TimeSpan.FromSeconds(12));token=deadline.Token;
   using var content=new StringContent(JsonSerializer.Serialize(envelope),Encoding.UTF8,"application/json");
   using var response=await http.PostAsync(origin+"/api/geospace/request",content,token);
   response.EnsureSuccessStatusCode();
   using var doc=JsonDocument.Parse(await response.Content.ReadAsStringAsync(token));
   var root=doc.RootElement;var status=root.GetProperty("status").GetInt32();
   if(status<200||status>=300)throw new Exception("GeoSpace "+status+"："+root.GetProperty("data").ToString());
   return root.GetProperty("data").Clone();
  }
  // Omit unrepresentable names instead of forwarding paths, URI, WKT, filters
  // or dataset values. Count selected features; do not query or count rows.
  static string? Label(string? text,int limit=64) {
   if(string.IsNullOrWhiteSpace(text)||text.Length>limit||text.TrimStart().StartsWith("Bearer ",StringComparison.OrdinalIgnoreCase)||
      text.TrimStart().StartsWith("Basic ",StringComparison.OrdinalIgnoreCase))return null;
   return text.All(c=>char.IsLetterOrDigit(c)||" _-.()（）[]+·–—".Contains(c))?text:null;
  }
  static string? Crs(SpatialReference? sr){
   if(sr==null||sr.Wkid<=0)return null;
   // Preserve Esri's reported WKID when authority is not independently known.
   return (sr.Wkid==4326||sr.Wkid==3857||sr.Wkid==4490||sr.Wkid>=32601&&sr.Wkid<=32660||sr.Wkid>=32701&&sr.Wkid<=32760?"EPSG:":"WKID:")+sr.Wkid;
  }
  static object Metadata(Live s) {
   var view=MapView.Active;object? activeLayer=null,mapExtent=null;
   if(view!=null){
    var e=view.Extent;string? extentCrs=Crs(e?.SpatialReference);
    if(e!=null&&extentCrs!=null&&new[]{e.XMin,e.YMin,e.XMax,e.YMax}.All(double.IsFinite)&&e.XMin<e.XMax&&e.YMin<e.YMax)
      mapExtent=new{crs=extentCrs,extent=new[]{e.XMin,e.YMin,e.XMax,e.YMax}};
    var selected=view.GetSelectedLayers();
    if(selected.Count==1){
     var layer=selected[0];string? crs=null;long? selectedCount=null;
     object[] fields=Array.Empty<object>();
     try{crs=Crs(layer.GetSpatialReference());}catch(InvalidOperationException){/* unknown CRS */}
     if(layer is FeatureLayer fl){
      using(var selection=fl.GetSelection())selectedCount=selection?.GetCount();
      using var table=fl.GetTable();
      if(table!=null){using var definition=table.GetDefinition();
       fields=definition.GetFields().Select(f=>new{name=Label(f.Name),type=Label(f.FieldType.ToString())})
                   .Where(f=>f.name!=null&&f.type!=null).Take(16).Cast<object>().ToArray();}
     }
     activeLayer=new{id="pro-"+Hash(s.Sid+"\n"+layer.URI).Substring(0,32),name=Label(layer.Name,120)??"当前图层",
       kind=layer is FeatureLayer?"vector":layer is RasterLayer?"raster":"other",crs,selected_count=selectedCount,fields};
    }
   }
   return new{active_layer=activeLayer,view=mapExtent};
  }
  static readonly string HostVersion=typeof(Project).Assembly.GetName().Version?.ToString()??"3";
  async Task TickBridge(Live s) {
   if(s.Working)return;
   if(!Current(s)){if(ReferenceEquals(s,live))ResetBridge();return;}
   s.Working=true;var token=s.Stop.Token;
   try{
    if(s.Share){
     var dto=await QueuedTask.Run(()=>Metadata(s));
     if(!Current(s))return;
     var asJson=JsonSerializer.SerializeToElement(dto);var key=asJson.GetRawText();
     if(s.Last!=key||(DateTime.UtcNow-s.LastSent).TotalSeconds>=24){
      await ApiAt(s.Origin,"/v1/projects/"+s.Pid+"/desktop-sessions/"+s.Sid,token,
          new{host="arcgis-pro",host_version=HostVersion,sequence=++s.Sequence,
              active_layer=asJson.GetProperty("active_layer"),view=asJson.GetProperty("view"),
              capabilities=new[]{"context","result-notifications","model-run"}});
      s.Last=key;s.LastSent=DateTime.UtcNow;
     }
    }
    if(s.Follow&&Current(s)&&!busy){
     var results=await ApiAt(s.Origin,"/v1/projects/"+s.Pid+"/desktop-completed-outputs",token);
     if(!Current(s))return;
     // Snapshot the initial set without importing it. Failed/partial/model
     // intermediates are filtered by the service. Never load an arbitrary layer.
     foreach(var layer in results.GetProperty("layers").EnumerateArray()){
      var id=SafeId(layer.GetProperty("id").GetString());
      var r=layer.GetProperty("resource");var rid=SafeId(r.GetProperty("id").GetString());
      var version=r.GetProperty("version").GetString();
      if(version==null||!Regex.IsMatch(version,@"\A(?:sha256:)?[A-Fa-f0-9]{64}\z"))throw new Exception("成果缺少明确的版本");
      string key=id+"|"+rid+"|"+version;
      if(s.Seen.Contains(key))continue;
      if(s.Seen.Count>=4096)throw new Exception("本次连接的成果记录达到上限，请手动重新连接");
      if(s.Baseline){
       if(!Current(s))return;
       string directory=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"GeoSpace","desktop-results",s.Pid);
       Directory.CreateDirectory(directory);
       await GPWithToken(token,"FetchResults",s.Origin,s.Pid,id,directory,rid,version,s.MapKey,false);
       if(!Current(s))return;
       s.Seen.Add(key);
       BridgeStatus.Text="已回载一个新空间成果，未移动视图";return; // one per poll
      }
      s.Seen.Add(key);
     }
     s.Baseline=true;
    }
    if(Current(s))BridgeStatus.Text=(s.Share?"正共享只读元数据；不传要素值。 ":"")+(s.Follow?"仅回载本次连接后的新空间成果。":"");
   }catch(OperationCanceledException)when(s.Stop.IsCancellationRequested){/* disconnected */}
    catch(Exception ex){if(ReferenceEquals(s,live)){ResetBridge();BridgeStatus.Text="联动已停止："+ErrorSummary(ex.Message)+"。请检查后重新启用。";}}
   finally{s.Working=false;if(!ReferenceEquals(s,live))s.Stop.Dispose();}
  }
 }
}
