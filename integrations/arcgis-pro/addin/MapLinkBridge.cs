// Map navigation only. This is intentionally independent of result import and
// context sharing. The Off state makes no map-link requests in the background.
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Threading;
using ArcGIS.Core.CIM;
using ArcGIS.Core.Data;
using ArcGIS.Core.Events;
using ArcGIS.Core.Geometry;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;
using ArcGIS.Desktop.Mapping.Events;

namespace GeoSpace.Pro {
 public partial class AssistantView {
  const int SelectionLimit = 4096;
  static readonly TimeSpan MapHeartbeat = TimeSpan.FromSeconds(20);
  readonly DispatcherTimer mapTimer = new(){Interval=TimeSpan.FromSeconds(4)};
  readonly Dictionary<string,DateTime> ownPublishers = new();
  long mapEpoch, selectionEpoch;
  SubscriptionToken? viewSubscription, modeSubscription, selectionSubscription;
  MapSession? mapSession;
  enum MapRole { Drive, Follow }

  sealed record MapScope(string Origin,string Pid,Project Project,MapView View,string Key,long Epoch) {
   public string Path => "/v1/projects/"+Pid+"/map-links";
  }
  sealed record Publisher(string Id,string Name,MapScope Scope);
  sealed record Box(double X0,double Y0,double X1,double Y1) {
   public double[] Xy => new[]{X0,Y0,X1,Y1};
   public static Box Of(Envelope e)=>new(e.XMin,e.YMin,e.XMax,e.YMax);
   public Box Union(Box b)=>new(Math.Min(X0,b.X0),Math.Min(Y0,b.Y0),Math.Max(X1,b.X1),Math.Max(Y1,b.Y1));
   public Box Check(bool flat=false){
    if(!Xy.All(double.IsFinite)||X0>X1||Y0>Y1||(!flat&&(X0==X1||Y0==Y1)))throw new InvalidOperationException("范围为空、无效或顺序错误");
    return this;
   }
   public Box Geographic(bool flat=false){
    Check(flat);
    const double eps=1e-8;
    if(X0 < -180-eps || X1 > 180+eps || Y0 < -90-eps || Y1 > 90+eps)
      throw new InvalidOperationException("不支持越界或跨日界线的范围");
    return new Box(Math.Max(-180,X0),Math.Max(-90,Y0),Math.Min(180,X1),Math.Min(90,Y1)).Check(flat);
   }
  }
  sealed record MapFocus(string Kind,Box B,long? Count=null) {
   public object Payload(long sequence) {
    var view=new {crs="OGC:CRS84",extent=B.Xy};
    return Kind=="selection"
     ? (object)new {host="arcgis-pro",sequence,kind=Kind,view,selection_count=Count}
     : new {host="arcgis-pro",sequence,kind=Kind,view};
   }
  }
  sealed class MapSession {
   public readonly MapScope Scope;
   public readonly MapRole Role;
   public readonly string Id;
   public readonly CancellationTokenSource Stop=new();
   public readonly CancellationToken Token;
   public bool Working,Capturing;
   public long Sequence;
   public DateTime SentAt;
   public Box? LastCamera,LastApplied;
   public MapFocus? LastFocus,PendingFocus;
   public MapSession(MapScope scope,MapRole role,string id){Scope=scope;Role=role;Id=id;Token=Stop.Token;}
  }
  void InitMapLinks(){
   mapTimer.Tick+=async(_,__)=>{var s=mapSession;if(s!=null)await TickMapLink(s);};
   Loaded+=(_,__)=>{
    viewSubscription??=ActiveMapViewChangedEvent.Subscribe(_=>OnNativeMapChanged(),true);
    modeSubscription??=ViewingModeChangedEvent.Subscribe(_=>OnNativeMapChanged(),true);
    selectionSubscription??=MapSelectionChangedEvent.Subscribe(_=>Interlocked.Increment(ref selectionEpoch),true);
   };
   Unloaded+=(_,__)=>{
    if(viewSubscription!=null)ActiveMapViewChangedEvent.Unsubscribe(viewSubscription);
    if(modeSubscription!=null)ViewingModeChangedEvent.Unsubscribe(modeSubscription);
    if(selectionSubscription!=null)MapSelectionChangedEvent.Unsubscribe(selectionSubscription);
    viewSubscription=modeSubscription=selectionSubscription=null;
   };
  }
  void OnNativeMapChanged(){
   // Invalidate immediately, even if the event arrives on a non-UI thread,
   // or two windows of the same map are switched between polling ticks.
   long epoch=Interlocked.Increment(ref mapEpoch);
   void clear(){if(Interlocked.Read(ref mapEpoch)==epoch)ResetMapLinks();}
   if(Dispatcher.CheckAccess())clear();else Dispatcher.BeginInvoke((Action)clear);
  }
  MapScope CaptureScope(){
   var view=MapView.Active;var project=Project.Current;var key=MapKey();
   if(!IsVisible||view==null||project==null||key==null||view.ViewingMode!=MapViewingMode.Map)
    throw new InvalidOperationException("需要当前工程内活动的普通二维地图视图；不支持布局、立体或三维场景");
   return new MapScope(Origin(),Pid(),project,view,key,Interlocked.Read(ref mapEpoch));
  }
  bool SameNativeScope(MapScope c)=>Interlocked.Read(ref mapEpoch)==c.Epoch&&
    ReferenceEquals(Project.Current,c.Project)&&ReferenceEquals(MapView.Active,c.View)&&
    c.View.ViewingMode==MapViewingMode.Map&&MapKey()==c.Key;
  bool SameMapScope(MapScope c)=>IsVisible&&SameTarget(c.Origin,c.Pid)&&SameNativeScope(c);
  bool CurrentMapLink(MapSession s)=>ReferenceEquals(s,mapSession)&&!s.Token.IsCancellationRequested&&SameMapScope(s.Scope);
  void CheckOnMct(MapSession s){
   s.Token.ThrowIfCancellationRequested();
   if(!SameNativeScope(s.Scope))throw new InvalidOperationException("活动工程或地图窗口已改变");
  }
  void SetMapControls(){
   if(MapDrive==null)return;
   bool off=mapSession==null;
   MapDrive.IsEnabled=off;MapFollow.IsEnabled=off;MapRefresh.IsEnabled=off;MapSources.IsEnabled=off;
   MapSelection.IsEnabled=mapSession!=null&&mapSession.Role==MapRole.Drive&&!mapSession.Capturing;
  }
  async Task CloseMapPublisher(MapSession s){
   try{using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(4));
    await ApiAt(s.Scope.Origin,s.Scope.Path+"/"+s.Id+"/close",timeout.Token,new{});
   }catch{/* The isolated, ephemeral session also expires on the server. */}
  }
  void FinishMapSession(MapSession s){
   if(s.Role==MapRole.Drive)_=CloseMapPublisher(s);
   s.Stop.Dispose();
  }
  void ResetMapLinks(){
   Interlocked.Increment(ref mapEpoch);mapTimer.Stop();
   var s=mapSession;mapSession=null;
   if(s!=null){s.Stop.Cancel();if(!s.Working)FinishMapSession(s);}
   if(MapSources!=null){MapSources.ItemsSource=null;MapSources.SelectedIndex=-1;}
   SetMapControls();
   if(MapLinkStatus!=null)MapLinkStatus.Text="范围联动已关闭；不会自动重连或改跟其他发布端。";
  }
  void OffMapLink(object sender,RoutedEventArgs e)=>ResetMapLinks();
  static bool IsPublisherId(string? id)=>id!=null&&Guid.TryParseExact(id,"D",out var guid)&&guid.ToString("D")==id&&id[14]=='4'&&"89ab".Contains(id[19]);
  async void RefreshMapSources(object sender,RoutedEventArgs e){
   if(mapSession!=null)return;
   ResetMapLinks();MapScope? c=null;
   try{
    c=CaptureScope();
    MapLinkStatus.Text="查找本工程的活动发布端…";
    var data=await ApiAt(c.Origin,c.Path,CancellationToken.None);
    if(mapSession!=null||!SameMapScope(c))return;
    var list=new List<Publisher>();
    foreach(var item in data.GetProperty("links").EnumerateArray()){
     var id=item.GetProperty("session_id").GetString();
     if(!IsPublisherId(id)||ownPublishers.ContainsKey(id!))continue;
     var host=item.GetProperty("host").GetString();
     list.Add(new Publisher(id!,host+" · "+id!.Substring(0,8),c));
    }
    MapSources.ItemsSource=list; MapSources.SelectedIndex=-1;
    MapLinkStatus.Text=list.Count==0?"此工程暂无其他活动发布端。":"请选择发布端，再点“跟随”；不会默认选择。";
   }catch(Exception ex){if(mapSession==null&&(c==null||SameMapScope(c)))MapLinkStatus.Text=ErrorSummary(ex.Message);}
  }
  async Task StartMapLink(MapRole role){
   if(mapSession!=null)return;
   try{
    var c=CaptureScope();
    var src=MapSources.SelectedItem as Publisher;
    if(role==MapRole.Follow&&(src==null||!SameMapScope(src.Scope)||ownPublishers.ContainsKey(src.Id)))
     throw new InvalidOperationException("请先查找并明确选择本工程的一个活动发布端");
    string id=role==MapRole.Drive?Guid.NewGuid().ToString("D"):src!.Id;
    if(role==MapRole.Drive){
     foreach(var stale in ownPublishers.Where(p=>DateTime.UtcNow-p.Value>TimeSpan.FromMinutes(3)).Select(p=>p.Key).ToArray())
      ownPublishers.Remove(stale);
     ownPublishers[id]=DateTime.UtcNow;
    }
    var s=new MapSession(c,role,id);mapSession=s;SetMapControls();
    mapTimer.Start();await TickMapLink(s);
   }catch(Exception ex){ResetMapLinks();MapLinkStatus.Text=ErrorSummary(ex.Message);}
  }
  async void DriveMapLink(object sender,RoutedEventArgs e)=>await StartMapLink(MapRole.Drive);
  async void FollowMapLink(object sender,RoutedEventArgs e)=>await StartMapLink(MapRole.Follow);
  async void SendMapSelection(object sender,RoutedEventArgs e){
   var s=mapSession;if(s==null||s.Role!=MapRole.Drive||s.Capturing||!CurrentMapLink(s))return;
   s.Capturing=true;SetMapControls();
   try{
    // Pin the layer and selection generation at the click, not at a later
    // timer tick. An in-flight viewport POST must not redirect this consent
    // to whatever unrelated layer/selection is current when it completes.
    long generation=Interlocked.Read(ref selectionEpoch);
    var layers=s.Scope.View.GetSelectedLayers();
    if(layers.Count!=1||layers[0] is not FeatureLayer chosen)
     throw new InvalidOperationException("请在内容窗格明确选中一个已有选区的要素图层");
    var focus=await QueuedTask.Run(()=>ReadSelection(s,chosen,generation));
    if(!CurrentMapLink(s))return;
    s.PendingFocus=focus;await TickMapLink(s);
   }catch(Exception ex){if(CurrentMapLink(s))MapLinkStatus.Text="未发送选区："+ErrorSummary(ex.Message);}
   finally{s.Capturing=false;if(ReferenceEquals(s,mapSession))SetMapControls();}
  }

  // The WKID is never guessed to be an EPSG code. Project in ArcGIS first,
  // sampling all four edges (including degenerate point/line selections).
  // Multipoint preserves XY order; the wire representation is always lon,lat.
  static Box ProjectBox(Box b,SpatialReference? from,SpatialReference? to){
   b.Check(true);
   if(from==null||to==null||from.Wkid<=0||to.Wkid<=0)
    throw new InvalidOperationException("未知或自定义坐标系；请先核实并设置有 WKID 的空间参考");
   if(from.IsEqual(to))return b;
   var points=new List<Coordinate2D>();
   const int segments=24;
   for(int i=0;i<=segments;i++){
    double k=(double)i/segments,x=b.X0+(b.X1-b.X0)*k,y=b.Y0+(b.Y1-b.Y0)*k;
    points.Add(new Coordinate2D(x,b.Y0));points.Add(new Coordinate2D(x,b.Y1));
    points.Add(new Coordinate2D(b.X0,y));points.Add(new Coordinate2D(b.X1,y));
   }
   var boundary=MultipointBuilderEx.CreateMultipoint(points,from);
   var projected=GeometryEngine.Instance.Project(boundary,to) as Multipoint;
   if(projected==null||projected.IsEmpty||projected.PointCount!=points.Count||
      projected.Points.Any(p=>!double.IsFinite(p.X)||!double.IsFinite(p.Y)))
    throw new InvalidOperationException("范围超出坐标系可用域，无法安全转换");
   return Box.Of(projected.Extent).Check(true);
  }
  // The native engine may mathematically project a point far outside a
  // CRS's intended area or wrap an unbounded Mercator x to another continent.
  // Until there is an authority/area lookup in Pro, restrict this preview to
  // known horizontal CRSs with explicit EPSG area-of-use rectangles.
  static int LinkWkid(SpatialReference? sr){
   int n=sr?.Wkid??0;
   if(n==4326||n==3857||n==4490||n>=32601&&n<=32660||n>=32701&&n<=32760)return n;
   if((n==102100||n==102113)&&sr!.IsEqual(SpatialReferences.WebMercator))return 3857;
   throw new InvalidOperationException("联动仅支持 WGS84、Web Mercator、CGCS2000 经纬度和 WGS84 UTM；不猜测未知 WKID");
  }
  static void RequireArea(Box b,int code){
   Box domain;
   if(code==4326)domain=new Box(-180,-90,180,90);
   else if(code==3857)domain=new Box(-180,-85.06,180,85.06);
   else if(code==4490)domain=new Box(73.62,16.70,134.77,53.56);
   else {int zone=code%100;double west=zone*6-186;bool north=code<32700;domain=new Box(west,north?0:-80,west+6,north?84:0);}
   const double eps=1e-8;
   if(b.X0<domain.X0-eps||b.Y0<domain.Y0-eps||b.X1>domain.X1+eps||b.Y1>domain.Y1+eps)
    throw new InvalidOperationException("范围超出该坐标系的适用区域，未传送或移动地图");
  }
  static Box ToGeographic(Box raw,SpatialReference? sr,bool selection){
   int code=LinkWkid(sr);
   if(code==4326||code==4490)raw.Geographic(selection);
   if(code==3857&&(raw.X0 < -Math.PI*6378137-.001||raw.X1 > Math.PI*6378137+.001))
    throw new InvalidOperationException("Web Mercator 视图越过日界线，请缩小范围");
   var b=ProjectBox(raw,sr,SpatialReferences.WGS84).Geographic(selection);
   if(selection&&b.X1-b.X0>180)throw new InvalidOperationException("选区超过半球，无法区分跨日界线与普通范围");
   RequireArea(b,code);return b;
  }
  static Box CameraBounds(MapView view){
   var e=view.Extent;
   if(e==null||e.IsEmpty)throw new InvalidOperationException("活动地图没有可用范围");
   return ToGeographic(Box.Of(e),e.SpatialReference,false);
  }
  MapFocus ReadSelection(MapSession s,FeatureLayer layer,long generation){
   CheckOnMct(s);
   void sameSelection(){
    var layers=s.Scope.View.GetSelectedLayers();
    if(layers.Count!=1||layers[0].URI!=layer.URI||Interlocked.Read(ref selectionEpoch)!=generation)
     throw new InvalidOperationException("图层或选区在读取前已变更，请重新点选");
   }
   sameSelection();
   using var selection=layer.GetSelection();
   long count=selection.GetCount();
   if(count<=0||count>SelectionLimit)throw new InvalidOperationException("仅支持 1 至 4096 个已选要素；未读取整层");
   using var featureClass=layer.GetFeatureClass();
   using var definition=featureClass.GetDefinition();
   var sr=definition.GetSpatialReference();
   // Query ONLY the selection and ONLY its geometry column. Never query a
   // layer/table cursor, fetch attributes, enumerate OIDs or transmit shapes.
   using var rows=selection.Search(new QueryFilter{SubFields=definition.GetShapeField()},false);
   long visited=0;Box? b=null;
   while(rows.MoveNext()){
    // The selection is local and bounded; check the cheaper token on every row.
    // Avoid hashing the project identity thousands of times on the MCT.
    if((visited&63)==0)CheckOnMct(s);else s.Token.ThrowIfCancellationRequested();
    if(++visited>count)throw new InvalidOperationException("选区已改变，请重试");
    using var row=rows.Current;
    var shape=(row as Feature)?.GetShape();
    if(shape==null||shape.IsEmpty||shape.SpatialReference==null||!shape.SpatialReference.IsEqual(sr))
     throw new InvalidOperationException("选区含缺失几何或坐标系不一致，不发送部分结果");
    var part=Box.Of(shape.Extent).Check(true);
    b=b==null?part:b.Union(part);
   }
   CheckOnMct(s);sameSelection();
   if(visited!=count||b==null)throw new InvalidOperationException("选区已改变或没有有效范围");
   return new MapFocus("selection",ToGeographic(b,sr,true),count);
  }
  async Task PublishMapLink(MapSession s){
   var selected=s.PendingFocus;s.PendingFocus=null;
   var camera=await QueuedTask.Run(()=>{CheckOnMct(s);return CameraBounds(s.Scope.View);});
   if(!CurrentMapLink(s))return;
   // Keep an explicitly captured focus visible across heartbeats until the
   // camera moves. Never re-read a layer merely because a timer fired.
   var current=selected??(camera==s.LastCamera&&s.LastFocus!=null?s.LastFocus:new MapFocus("viewport",camera));
   if(selected==null&&current==s.LastFocus&&DateTime.UtcNow-s.SentAt<MapHeartbeat)return;
   await ApiAt(s.Scope.Origin,s.Scope.Path+"/"+s.Id,s.Token,current.Payload(++s.Sequence));
   if(!CurrentMapLink(s))return;
   s.LastCamera=camera;s.LastFocus=current;s.SentAt=DateTime.UtcNow;
   ownPublishers[s.Id]=s.SentAt;
   MapLinkStatus.Text=(current.Kind=="selection"?"已发布选区范围（"+current.Count+" 个，仅定位）":"正在发布当前视图范围")+" · "+s.Id.Substring(0,8);
  }
  async Task ApplyMapLink(MapSession s){
   var data=await ApiAt(s.Scope.Origin,s.Scope.Path,s.Token);
   if(!CurrentMapLink(s))return;
   var item=data.GetProperty("links").EnumerateArray().SingleOrDefault(v=>v.GetProperty("session_id").GetString()==s.Id);
   if(item.ValueKind==JsonValueKind.Undefined)throw new InvalidOperationException("选定发布端已关闭或过期；不会自动切换");
   var seq=item.GetProperty("sequence").GetInt64();
   if(seq<=0||seq<s.Sequence)throw new InvalidOperationException("选定发布端序列无效，请重新选择");
   if(seq==s.Sequence)return;
   var kind=item.GetProperty("kind").GetString();if(kind!="viewport"&&kind!="selection")throw new InvalidOperationException("未知的范围类型");
   var v=item.GetProperty("wgs84_extent").EnumerateArray().Select(n=>n.GetDouble()).ToArray();
   if(v.Length!=4)throw new InvalidOperationException("无效的地理范围");
   var b=new Box(v[0],v[1],v[2],v[3]).Geographic();
   if(kind=="selection"&&b.X1-b.X0>180)throw new InvalidOperationException("选区可能跨日界线，未移动地图");
   if(s.LastApplied!=b){
    await QueuedTask.Run(()=>{
     CheckOnMct(s);
     var sr=s.Scope.View.Map.SpatialReference;RequireArea(b,LinkWkid(sr));
     var target=ProjectBox(b,SpatialReferences.WGS84,sr).Check();
     var e=EnvelopeBuilderEx.CreateEnvelope(target.X0,target.Y0,target.X1,target.Y1,sr);
     CheckOnMct(s); // Do not resolve a new Active view here; move only the captured view.
     if(!s.Scope.View.ZoomTo(e,TimeSpan.Zero))throw new InvalidOperationException("视图导航被中断");
    });
    if(!CurrentMapLink(s))return;
   }
   s.Sequence=seq;s.LastApplied=b;
   MapLinkStatus.Text="跟随 "+s.Id.Substring(0,8)+(kind=="selection"?" · 已定位选区范围（未选中要素）":" · 已定位视图");
  }
  async Task TickMapLink(MapSession s){
   if(s.Working)return;
   if(!CurrentMapLink(s)){if(ReferenceEquals(s,mapSession))ResetMapLinks();return;}
   s.Working=true;
   try{
    if(s.Role==MapRole.Drive)await PublishMapLink(s);
    else await ApplyMapLink(s); // follower never emits any map-link POST
   }catch(OperationCanceledException)when(s.Token.IsCancellationRequested){}
    catch(Exception ex){if(ReferenceEquals(mapSession,s)){ResetMapLinks();MapLinkStatus.Text="联动已停止："+ErrorSummary(ex.Message);}}
   finally{
    s.Working=false;
    if(ReferenceEquals(mapSession,s)&&!CurrentMapLink(s))ResetMapLinks();
    else if(!ReferenceEquals(mapSession,s))FinishMapSession(s);
   }
  }
 }
}
