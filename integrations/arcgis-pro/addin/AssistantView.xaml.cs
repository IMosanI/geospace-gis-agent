using System;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Threading.Tasks;
using System.Threading;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Framework;
using ArcGIS.Desktop.Framework.Contracts;
using ArcGIS.Desktop.Mapping;
using ArcGIS.Desktop.Core.Geoprocessing;

namespace GeoSpace.Pro {
 internal class GeoSpaceModule : Module { }
 internal class AssistantPane : DockPane { protected AssistantPane() {} }
 internal class OpenAssistant : ArcGIS.Desktop.Framework.Contracts.Button { protected override void OnClick()=>FrameworkApplication.DockPaneManager.Find("GeoSpace_Pane").Activate(); }
 public partial class AssistantView : UserControl {
  record Item(string Id,string Name);
  readonly HttpClient http=new(new HttpClientHandler {UseProxy=false,AllowAutoRedirect=false}){Timeout=TimeSpan.FromSeconds(120)};
  bool busy;
  public AssistantView(){InitializeComponent();InitDesktopBridge();Loaded+=(_,__)=>{if(Projects.SelectedValue!=null)Chat.Source=new Uri(Origin()+"/?view=assistant&project_id="+Uri.EscapeDataString(Pid()));};Unloaded+=(_,__)=>{Chat.Source=null;};}
  string Origin(){var uri=new Uri(Endpoint.Text.Trim());if(uri.Scheme!="http"||uri.Host!="127.0.0.1"||uri.AbsolutePath!="/"||!string.IsNullOrEmpty(uri.UserInfo+uri.Query+uri.Fragment))throw new Exception("请输入本机GeoSpace地址 http://127.0.0.1:端口");return uri.GetLeftPart(UriPartial.Authority);}
  string Pid()=>SafeId(Projects.SelectedValue as string);
  Task<JsonElement> Api(string path)=>ApiAt(Origin(),path,CancellationToken.None);
  async Task Guard(Func<Task> action){if(busy)return;busy=true;try{Status.Text="处理中…";await action();Status.Text="已完成";}catch(Exception error){Status.Text=ErrorSummary(error.Message);var log=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"GeoSpace","pro-diagnostics.log");try{Directory.CreateDirectory(Path.GetDirectoryName(log)!);File.AppendAllText(log,DateTimeOffset.Now+" "+error+Environment.NewLine);}catch{}}finally{busy=false;}}
  static string ErrorSummary(string message){var match=Regex.Match(message,"(?:DesktopError|[A-Za-z]+Error|[A-Za-z]+Exception):[ ]*([^"+(char)13+(char)10+";]+)");var lines=message.Split(new[]{(char)13,(char)10},StringSplitOptions.RemoveEmptyEntries);var text=match.Success?match.Groups[1].Value.Trim():lines.FirstOrDefault(line=>line.Contains("ERROR "))??lines.FirstOrDefault()??"操作失败";return text.Length>160?text.Substring(0,160)+"…（详情见GeoSpace诊断日志）":text;}
  async void RefreshProjects(object sender,RoutedEventArgs e)=>await Guard(async()=>{
   DisconnectPanel();var generation=connectionGeneration;var origin=Origin();
   var data=await ApiAt(origin,"/v1/projects",CancellationToken.None);
   if(generation!=connectionGeneration||!IsVisible||origin!=Origin())return;
   Projects.ItemsSource=data.GetProperty("projects").EnumerateArray().Select(v=>new Item(v.GetProperty("id").GetString()!,v.GetProperty("name").GetString()!)).ToArray();
   if(Projects.Items.Count>0){Projects.SelectedIndex=0;await UpdateResults();}
  });
  void SelectProject(object sender,SelectionChangedEventArgs e){ResetBridge();Results.ItemsSource=null;if(Projects.SelectedValue==null){Chat.Source=null;return;}try{Chat.Source=new Uri(Origin()+"/?view=assistant&project_id="+Uri.EscapeDataString(Pid()));}catch(Exception error){Status.Text=error.Message;}}
  void OpenModel(object sender,RoutedEventArgs e){try{System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(Origin()+"/?workspace=modeling&project_id="+Uri.EscapeDataString(Pid())){UseShellExecute=true});}catch(Exception error){Status.Text=error.Message;}}
  string Toolbox=>Path.Combine(Path.GetDirectoryName(typeof(AssistantView).Assembly.Location)!,"GeoSpace.pyt");
  Task GP(string name,params object[] values)=>GPWithToken(CancellationToken.None,name,values);
  async Task GPWithToken(CancellationToken token,string name,params object[] values){token.ThrowIfCancellationRequested();if(!File.Exists(Toolbox))throw new Exception("GeoSpace工具箱缺失，请重新安装完整侧栏包。");var result=await Geoprocessing.ExecuteToolAsync(Toolbox+"\\"+name,Geoprocessing.MakeValueArray(values),null,token,null,GPExecuteToolFlags.GPThread|GPExecuteToolFlags.AddToHistory);if(result==null)throw new Exception("Pro未返回GP结果，请检查插件工具箱能否载入；详情见本机诊断日志。");if(result.IsCanceled)throw new OperationCanceledException("地理处理已取消",token);if(result.IsFailed)throw new Exception(string.Join("; ",result.Messages.Select(m=>m.Text)));}
  async Task Send(bool selected){if(Project.Current.HasEdits)throw new Exception("工程有未保存编辑，请先明确保存后再发送；不会自动保存或丢弃。");var layer=MapView.Active?.GetSelectedLayers().SingleOrDefault()??throw new Exception("请在内容窗格选中一个图层");if(MapView.Active.Map.GetLayersAsFlattenedList().Count(v=>v.Name==layer.Name)!=1)throw new Exception("存在同名图层，请先重命名所选图层，避免传错数据。");await GP("SendLayer",Origin(),Pid(),layer.Name,selected,true,layer.Name+"（Pro快照）");}
  async void SendLayer(object sender,RoutedEventArgs e)=>await Guard(()=>Send(false));
  async void SendSelection(object sender,RoutedEventArgs e)=>await Guard(()=>Send(true));
  async Task UpdateResults(){
   string origin=Origin(),pid=Pid();var previous=Results.SelectedValue as string;
   var data=await ApiAt(origin,"/v1/projects/"+pid,CancellationToken.None);
   if(!SameTarget(origin,pid))return;
   var layers=data.GetProperty("layers").EnumerateArray().ToArray();
   Results.ItemsSource=layers.Select(v=>new Item(v.GetProperty("id").GetString()!,v.GetProperty("name").GetString()!)).ToArray();
   var preferred=layers.FirstOrDefault(v=>v.GetProperty("resource").GetProperty("kind").GetString()=="artifact");
   if(previous!=null&&layers.Any(v=>v.GetProperty("id").GetString()==previous))Results.SelectedValue=previous;
   else if(preferred.ValueKind!=JsonValueKind.Undefined)Results.SelectedValue=preferred.GetProperty("id").GetString();
   else if(Results.Items.Count>0)Results.SelectedIndex=0;
  }
  async void RefreshResults(object sender,RoutedEventArgs e)=>await Guard(UpdateResults);
  async void LoadResult(object sender,RoutedEventArgs e)=>await Guard(async()=>{var id=Results.SelectedValue as string??throw new Exception("先选择成果");var directory=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"GeoSpace","desktop-results",Pid());Directory.CreateDirectory(directory);await GP("FetchResults",Origin(),Pid(),id,directory);});
 }
}
