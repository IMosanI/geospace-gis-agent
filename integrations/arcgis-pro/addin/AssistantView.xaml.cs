using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Core.Geoprocessing;
using ArcGIS.Desktop.Framework;
using ArcGIS.Desktop.Framework.Contracts;
using ArcGIS.Desktop.Mapping;

namespace GeoSpace.Pro {
 internal class GeoSpaceModule : Module { }
 internal class AssistantPane : DockPane { protected AssistantPane() {} }
 internal class OpenAssistant : ArcGIS.Desktop.Framework.Contracts.Button {
  protected override void OnClick()=>FrameworkApplication.DockPaneManager.Find("GeoSpace_Pane")?.Activate();
 }
 public partial class AssistantView : UserControl {
  record Item(string Id,string Name);
  sealed class Target {
   public readonly string Origin,Pid;
   public readonly CancellationTokenSource Stop=new();
   public readonly CancellationToken Token;
   public Target(string origin,string pid){Origin=origin;Pid=pid;Token=Stop.Token;}
  }
  readonly HttpClient http=new(new HttpClientHandler {UseProxy=false,AllowAutoRedirect=false}){Timeout=TimeSpan.FromSeconds(120)};
  Target? target;
  bool busy,ready;
  public AssistantView(){InitializeComponent();ready=true;InitDesktopBridge();Loaded+=(_,__)=>BindWorkspace();}
  string Origin(){var uri=new Uri(Endpoint.Text.Trim());if(uri.Scheme!="http"||uri.Host!="127.0.0.1"||uri.AbsolutePath!="/"||!string.IsNullOrEmpty(uri.UserInfo+uri.Query+uri.Fragment))throw new Exception("请输入本机 GeoSpace 地址 http://127.0.0.1:端口");return uri.GetLeftPart(UriPartial.Authority);}
  string Pid()=>SafeId(Projects.SelectedValue as string);
  bool Current(Target t)=>ReferenceEquals(target,t)&&IsVisible&&!t.Token.IsCancellationRequested&&SameTarget(t.Origin,t.Pid);
  void CheckTarget(Target t){if(!Current(t))throw new OperationCanceledException("目标工程已变化；请重新选择。",t.Token);}
  static string ErrorSummary(string message){var match=Regex.Match(message,"(?:DesktopError|[A-Za-z]+Error|[A-Za-z]+Exception):[ ]*([^"+(char)13+(char)10+";]+)");var lines=message.Split(new[]{(char)13,(char)10},StringSplitOptions.RemoveEmptyEntries);var text=match.Success?match.Groups[1].Value.Trim():lines.FirstOrDefault(line=>line.Contains("ERROR "))??lines.FirstOrDefault()??"操作失败";return ResultCatalog.Plain(text,160);}
  void Report(Exception ex){
   Status.Text=ErrorSummary(ex.Message);var log=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"GeoSpace","pro-diagnostics.log");
   try{Directory.CreateDirectory(Path.GetDirectoryName(log)!);File.AppendAllText(log,DateTimeOffset.Now+" "+ex+Environment.NewLine);}catch{}
  }
  async Task Guard(string doing,Func<Task> action,Target? owner=null){
   if(busy){Status.Text="已有操作正在进行，请稍候。";return;}
   busy=true;Status.Text=doing;QuickActions.IsEnabled=false;
   try{await action();}
   catch(OperationCanceledException)when(owner!=null&&!Current(owner)){}
   catch(Exception ex){if(owner==null||Current(owner))Report(ex);}
   finally{busy=false;QuickActions.IsEnabled=target!=null;}
  }
  void ResetWorkspace(){
   if(!ready)return;
   var old=target;target=null;if(old!=null){old.Stop.Cancel();old.Stop.Dispose();}
   ResetCatalog();Results.ItemsSource=null;LoadLayerButton.IsEnabled=false;QuickActions.IsEnabled=false;
   ShareOptions.IsEnabled=MapOptions.IsEnabled=RefreshLayersButton.IsEnabled=false;
   Welcome.Visibility=Visibility.Visible;Chat.Visibility=Visibility.Collapsed;
   // WebView2 cannot reset a previously initialized Source to null.
   if(Chat.Source!=null)Chat.Source=new Uri("about:blank");
   ProjectCaption.Text="未连接工程";Status.Text="";
  }
  void BindWorkspace(){
   if(!ready||!IsVisible)return;
   var p=Projects.SelectedItem as Item;
   if(p==null){ResetWorkspace();return;}
   try{
    string origin=Origin(),pid=Pid();if(target!=null&&Current(target))return;
    ResetWorkspace();target=new Target(origin,pid);
    ProjectCaption.Text="当前工程："+p.Name;ConnectionHint.Text="已连接本机服务；切换工程将关闭联动并清除旧成果。";
    QuickActions.IsEnabled=!busy;ShareOptions.IsEnabled=MapOptions.IsEnabled=RefreshLayersButton.IsEnabled=RefreshCatalogButton.IsEnabled=true;
    Welcome.Visibility=Visibility.Collapsed;Chat.Visibility=Visibility.Visible;
    Chat.Source=new Uri(origin+"/?view=assistant&project_id="+Uri.EscapeDataString(pid));
    CatalogSummary.Text="打开或刷新成果页，读取当前工程任务。";
    if(ResultTab.IsSelected)_=ReloadCatalog();
   }catch(Exception ex){ResetWorkspace();Report(ex);}
  }
  void ShowConnection(object sender,RoutedEventArgs e){Tabs.SelectedItem=ConnectionTab;Endpoint.Focus();}
  void SelectProject(object sender,SelectionChangedEventArgs e){
   if(!ready)return;
   ResetBridge();ResetWorkspace();BindWorkspace();
   if(target!=null){Tabs.SelectedItem=AssistantTab;Status.Text="已选择工程。需要桌面数据时，手动发送快照。";}
  }
  async void RefreshProjects(object sender,RoutedEventArgs e){
   if(busy){Status.Text="已有操作正在进行，请稍候。";return;}
   DisconnectPanel();long gen=connectionGeneration;
   await Guard("正在读取本机工程…",async()=>{
    string origin=Origin();var data=await ApiAt(origin,"/v1/projects",CancellationToken.None);
    if(gen!=connectionGeneration||!IsVisible||origin!=Origin())return;
    var projects=data.GetProperty("projects").EnumerateArray().Where(v=>ResultCatalog.ValidId(ResultCatalog.Str(v,"id")))
     .Select(v=>new Item(ResultCatalog.Str(v,"id")!,ResultCatalog.Plain(ResultCatalog.Str(v,"name"),160))).ToArray();
    Projects.ItemsSource=projects;Projects.SelectedIndex=-1;DisconnectButton.IsEnabled=true;
    ConnectionHint.Text=projects.Length>0?"请选择目标工程；仅列出工程不会发送地图数据。":"服务已连接，但没有工程。请在 GeoSpace 工作台新建工程，再刷新。";
    ProjectCaption.Text=projects.Length>0?"服务已连接 · 待选工程":"服务已连接 · 无工程";Status.Text=ConnectionHint.Text;
   });
  }
  void OpenKnownPage(string query){var t=target??throw new InvalidOperationException("请先选择工程。");CheckTarget(t);System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(t.Origin+"/?"+query){UseShellExecute=true});}
  void OpenModel(object sender,RoutedEventArgs e){try{OpenKnownPage("workspace=modeling&project_id="+Uri.EscapeDataString(Pid()));}catch(Exception ex){Report(ex);}}
  string Toolbox=>Path.Combine(Path.GetDirectoryName(typeof(AssistantView).Assembly.Location)!,"GeoSpace.pyt");
  async Task GPWithToken(CancellationToken token,string name,params object[] values){
   token.ThrowIfCancellationRequested();if(!File.Exists(Toolbox))throw new Exception("GeoSpace 工具箱缺失，请重新安装完整侧栏包。");
   var result=await Geoprocessing.ExecuteToolAsync(Toolbox+"\\"+name,Geoprocessing.MakeValueArray(values),null,token,null,GPExecuteToolFlags.GPThread|GPExecuteToolFlags.AddToHistory);
   if(result==null)throw new Exception("Pro 未返回地理处理结果，请检查工具箱能否载入。");
   if(result.IsCanceled)throw new OperationCanceledException("地理处理已取消",token);
   if(result.IsFailed)throw new Exception(string.Join("; ",result.Messages.Select(m=>m.Text)));
  }
  async Task Send(Target t,bool selected){
   CheckTarget(t);
   if(Project.Current==null||Project.Current.HasEdits)throw new Exception("请先打开工程并明确保存所需编辑；不会自动保存或丢弃。");
   var view=MapView.Active;
   var layers=view?.GetSelectedLayers();
   if(view==null||layers==null||layers.Count!=1)throw new Exception("请在内容窗格明确选中一个图层。");
   var layer=layers[0];
   if(view.Map.GetLayersAsFlattenedList().Count(v=>v.Name==layer.Name)!=1)throw new Exception("存在同名图层，请先重命名，避免传错数据。");
   if(!selected&&System.Windows.MessageBox.Show("将「"+layer.Name+"」的整层数据作为快照发送到「"+((Item)Projects.SelectedItem).Name+"」。如只需部分要素，请取消后使用“发送选区”。","发送整层快照",MessageBoxButton.OKCancel,MessageBoxImage.Question,MessageBoxResult.Cancel)!=MessageBoxResult.OK){Status.Text="未发送快照。";return;}
   CheckTarget(t);if(!ReferenceEquals(view,MapView.Active)||Project.Current.HasEdits||view.GetSelectedLayers().Count!=1||view.GetSelectedLayers()[0].URI!=layer.URI)throw new Exception("活动地图、图层或编辑已变化，请重新核对后发送。");
   await GPWithToken(t.Token,"SendLayer",t.Origin,t.Pid,layer.Name,selected,true,layer.Name+"（Pro快照）");
   if(Current(t))Status.Text=selected?"选择集快照已发送；源数据未改动。":"整层快照已发送；源数据未改动。";
  }
  async void SendLayer(object sender,RoutedEventArgs e){if(target is Target t)await Guard("正在准备整层快照…",()=>Send(t,false),t);}
  async void SendSelection(object sender,RoutedEventArgs e){if(target is Target t)await Guard("正在准备选择集快照…",()=>Send(t,true),t);}

  // Legacy model outputs and explicit inputs remain available, but are not
  // mixed into the assistant's recent standalone task/result cards.
  async void RefreshResults(object sender,RoutedEventArgs e){
   if(target is not Target t)return;
   await Guard("正在读取可回载的图层版本…",async()=>{
    Results.ItemsSource=null;var data=await ApiAt(t.Origin,"/v1/projects/"+t.Pid,t.Token);CheckTarget(t);
    var choices=new List<ResultLayer>();
    foreach(var layer in data.GetProperty("layers").EnumerateArray()){
     var id=ResultCatalog.Str(layer,"id");if(!ResultCatalog.ValidId(id)||!layer.TryGetProperty("resource",out var r))continue;
     var kind=ResultCatalog.Str(r,"kind");var rid=ResultCatalog.Str(r,"id");var version=ResultCatalog.Str(r,"version");
     if(kind is not ("artifact" or "dataset" or "raster")||!ResultCatalog.ValidId(rid)||!ResultCatalog.ValidVersion(version))continue;
     choices.Add(new ResultLayer(id!,ResultCatalog.Plain(ResultCatalog.Str(layer,"name"),160),rid!,version!));
    }
    Results.ItemsSource=choices;Results.SelectedIndex=-1;Status.Text=choices.Count==0?"没有可按版本下载的工程图层。":"读取到 "+choices.Count+" 个工程图层；请选择后回载。";
   },t);
  }
  void OnLayerSelected(object sender,SelectionChangedEventArgs e){if(ready)LoadLayerButton.IsEnabled=target!=null&&Results.SelectedItem is ResultLayer;}
  async Task LoadPinned(Target t,ResultLayer row,bool focus,string? taskId=null){
   CheckTarget(t);
   string key=MapKey()??throw new InvalidOperationException("请打开已保存的 Pro 工程及活动地图。");
   var path=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"GeoSpace","desktop-results",t.Pid);
   Directory.CreateDirectory(path);
   if(taskId==null)await GPWithToken(t.Token,"FetchResults",t.Origin,t.Pid,row.Id,path,row.ResourceId,row.Version,key,focus);
   else await GPWithToken(t.Token,"FetchResults",t.Origin,t.Pid,row.Id,path,row.ResourceId,row.Version,key,focus,taskId);
   if(Current(t))Status.Text="已处理「"+row.Name+"」。空矢量仅下载；详情见地理处理历史。";
  }
  async void LoadResult(object sender,RoutedEventArgs e){if(target is Target t&&Results.SelectedItem is ResultLayer layer)await Guard("正在核对版本并回载…",()=>LoadPinned(t,layer,true),t);}
 }
}
