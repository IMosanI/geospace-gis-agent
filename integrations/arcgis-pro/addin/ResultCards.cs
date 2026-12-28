using System;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media.Imaging;
using Microsoft.Win32;

namespace GeoSpace.Pro {
 public partial class AssistantView {
  ResultCatalog? catalog;
  long catalogRequest;
  DateTime catalogAt;
  static Visibility Show(bool on)=>on?Visibility.Visible:Visibility.Collapsed;
  void ResetCatalog(){
   catalogRequest++;catalog=null;
   ResultFilter.IsEnabled=RefreshCatalogButton.IsEnabled=false;
   ResultCards.ItemsSource=null;ResultCards.Visibility=Visibility.Collapsed;
   ResultFilter.SelectedIndex=0;CardDetails.Visibility=Visibility.Collapsed;ClearPreview();
   CatalogSummary.Text="尚未连接。先在“联动”中选择工程。";
  }
  void ClearPreview(){PreviewImage.Source=null;PreviewImage.Visibility=Visibility.Collapsed;}
  async void OnWorkspaceTab(object sender,SelectionChangedEventArgs e){
   // SelectionChanged bubbles from every nested ListBox and ComboBox.
   if(ready&&ReferenceEquals(e.OriginalSource,Tabs)&&target!=null&&ResultTab.IsSelected)await ReloadCatalog();
  }
  async void RefreshCatalog(object sender,RoutedEventArgs e)=>await ReloadCatalog();
  async Task ReloadCatalog(){
   if(target is not Target t||!Current(t))return;
   long request=++catalogRequest;string? old=(ResultCards.SelectedItem as ProResult)?.TaskId;
   catalog=null;ResultCards.ItemsSource=null;CardDetails.Visibility=ResultCards.Visibility=Visibility.Collapsed;ClearPreview();
   ResultFilter.IsEnabled=RefreshCatalogButton.IsEnabled=false;CatalogSummary.Text="正在读取当前工程的任务…";
   try{
    var reply=await ApiAt(t.Origin,"/v1/projects/"+t.Pid+"/assistant-results",t.Token);
    if(request!=catalogRequest||!Current(t))return;
    catalog=ResultCatalog.Read(t.Pid,reply);catalogAt=DateTime.Now;
    ResultFilter.IsEnabled=true;ApplyFilter(old);
   }catch(Exception ex){if(request==catalogRequest&&Current(t))CatalogSummary.Text="读取失败，未显示旧工程或缓存结果。请核对服务版本后刷新。 "+ErrorSummary(ex.Message);}
   finally{if(request==catalogRequest&&Current(t))RefreshCatalogButton.IsEnabled=true;}
  }
  void OnFilterChanged(object sender,SelectionChangedEventArgs e){if(ready&&catalog!=null)ApplyFilter((ResultCards.SelectedItem as ProResult)?.TaskId);}
  void ApplyFilter(string? previous){
   if(catalog==null)return;
   var filtered=catalog.Rows.Where(r=>r.InFilter(ResultFilter.SelectedIndex)).ToArray();
   ResultCards.ItemsSource=filtered;ResultCards.Visibility=Show(filtered.Length!=0);
   ResultCards.SelectedItem=filtered.FirstOrDefault(r=>r.TaskId==previous)??filtered.FirstOrDefault();
   string when=catalogAt.ToString("HH:mm:ss");
   CatalogSummary.Text=catalog.Rows.Count==0?"当前工程还没有独立分析任务。完成一次分析后再刷新。":
     (filtered.Length==0?"当前筛选没有匹配记录。":"显示 "+filtered.Length+" / "+catalog.Rows.Count+" 项。")+
     (catalog.Truncated?"仅列最近 40 项。":"")+" 读取于 "+when;
  }
  void OnCardSelected(object sender,SelectionChangedEventArgs e){
   if(!ready)return;ClearPreview();
   var row=ResultCards.SelectedItem as ProResult;CardDetails.Visibility=Show(row!=null);if(row==null)return;
   CardTitle.Text=row.Title;CardMeta.Text=row.Meta;CardMetrics.Text=row.Metrics;CardMetrics.Visibility=Show(row.Metrics.Length!=0);
   CardHint.Text=row.Hint;PreviewButton.Visibility=Show(row.PreviewPath!=null);SaveAssetButton.Visibility=Show(row.DownloadPath!=null);
   SaveAssetButton.Content="另存 "+row.Format?.ToUpperInvariant()+"…";LoadCardButton.Visibility=Show(row.Layer!=null);
  }
  void OpenCardTask(object sender,RoutedEventArgs e){
   if(target is not Target t||ResultCards.SelectedItem is not ProResult row)return;
   try{CheckTarget(t);OpenKnownPage("workspace=tasks&project="+Uri.EscapeDataString(t.Pid)+"&task="+Uri.EscapeDataString(row.TaskId));}
   catch(Exception ex){Report(ex);}
  }
  void CheckSelection(Target t,ProResult row){CheckTarget(t);if(!ReferenceEquals(ResultCards.SelectedItem,row))throw new InvalidOperationException("选择或工程成果版本已变化；已停止原操作。");}
  async Task VerifyAsset(Target t,ProResult row){
   CheckSelection(t,row);
   var values=await ApiAt(t.Origin,"/v1/projects/"+t.Pid+"/assistant-results/"+row.TaskId,t.Token);
   CheckSelection(t,row);
   var bound=ResultCatalog.ReadOne(t.Pid,row.TaskId,values);
   if(row.ArtifactId==null||bound.ArtifactId!=row.ArtifactId||bound.DownloadPath!=row.DownloadPath||bound.PreviewPath!=row.PreviewPath)
    throw new InvalidOperationException("成果已移除或更新。请刷新目录，重新选择。");
  }
  async Task<byte[]> ReadAsset(Target t,ProResult row,string path,string media,int limit){
   await VerifyAsset(t,row);
   using var deadline=CancellationTokenSource.CreateLinkedTokenSource(t.Token);deadline.CancelAfter(TimeSpan.FromSeconds(35));var ct=deadline.Token;
   // Only a locally reconstructed project + task scoped asset path can get here.
   using var req=new HttpRequestMessage(HttpMethod.Post,t.Origin+"/api/geospace/request"){
    Content=new StringContent(JsonSerializer.Serialize(new{method="GET",path}),Encoding.UTF8,"application/json")};
   using var response=await http.SendAsync(req,HttpCompletionOption.ResponseHeadersRead,ct);response.EnsureSuccessStatusCode();
   int maxEnvelope=4*((limit+2)/3)+8192;
   if(response.Content.Headers.ContentLength>maxEnvelope)throw new InvalidOperationException("文件超过侧栏读取上限，请在完整工作台导出。");
   using var input=await response.Content.ReadAsStreamAsync(ct);
   using var limited=new MemoryStream();byte[] chunk=new byte[65536];int n;
   while((n=await input.ReadAsync(chunk.AsMemory(),ct))>0){
    if(limited.Length+n>maxEnvelope)throw new InvalidOperationException("文件超过侧栏读取上限，请在完整工作台导出。");
    limited.Write(chunk,0,n);
   }
   limited.Position=0;
   using var json=await JsonDocument.ParseAsync(limited,cancellationToken:ct);var r=json.RootElement;
   if(r.GetProperty("status").GetInt32()!=200||ResultCatalog.Str(r,"encoding")!="base64"||
      !string.Equals(ResultCatalog.Str(r,"media_type")?.Split(';')[0].Trim(),media,StringComparison.OrdinalIgnoreCase))
    throw new InvalidOperationException("成果已失效或接口返回的文件类型不符；请刷新目录。");
   var encoded=ResultCatalog.Str(r,"data");if(string.IsNullOrEmpty(encoded)||encoded.Length>((limit+2)/3)*4)throw new InvalidOperationException("文件为空或超过侧栏上限。");
   var bytes=Convert.FromBase64String(encoded);
   if(bytes.Length==0||bytes.Length>limit)throw new InvalidOperationException("文件为空或超过侧栏上限。");
   await VerifyAsset(t,row);return bytes;
  }
  async void PreviewCard(object sender,RoutedEventArgs e){
   if(target is not Target t||ResultCards.SelectedItem is not ProResult row||row.PreviewPath==null)return;
   await Guard("正在读取所选成果的 PNG 预览…",async()=>{
    ClearPreview();var bytes=await ReadAsset(t,row,row.PreviewPath,"image/png",8*1024*1024);CheckSelection(t,row);
    ResultCatalog.CheckPng(bytes);using var stream=new MemoryStream(bytes,false);
    var bitmap=new BitmapImage();bitmap.BeginInit();bitmap.CacheOption=BitmapCacheOption.OnLoad;bitmap.DecodePixelWidth=720;bitmap.StreamSource=stream;bitmap.EndInit();bitmap.Freeze();
    PreviewImage.Source=bitmap;PreviewImage.Visibility=Visibility.Visible;Status.Text="已显示真实 PNG 预览；未向地图添加图层。";
   },t);
  }
  async void SaveCardAsset(object sender,RoutedEventArgs e){
   if(target is not Target t||ResultCards.SelectedItem is not ProResult row||row.DownloadPath==null||row.Format==null)return;
   await Guard("等待选择保存位置…",async()=>{
    var fmt=row.Format;var d=new SaveFileDialog{Title="另存所选专题图（请选择新文件）",DefaultExt="."+fmt,AddExtension=true,
     Filter=fmt.ToUpperInvariant()+" (*."+fmt+")|*."+fmt,FileName="geospace-"+row.TaskId+"."+fmt,OverwritePrompt=false};
    d.FileOk+=(_,args)=>{
     if(File.Exists(d.FileName)||!string.Equals(Path.GetExtension(d.FileName),"."+fmt,StringComparison.OrdinalIgnoreCase)){
      args.Cancel=true;System.Windows.MessageBox.Show("请使用未占用的 ."+fmt+" 文件名；不会覆盖已有文件。","另存专题图");
     }
    };
    var owner=Window.GetWindow(this);
    if((owner==null?d.ShowDialog():d.ShowDialog(owner))!=true){Status.Text="未保存文件。";return;}
    CheckSelection(t,row);
    if(!string.Equals(Path.GetExtension(d.FileName),"."+fmt,StringComparison.OrdinalIgnoreCase)||File.Exists(d.FileName))
     throw new InvalidOperationException("请选择未占用的 ."+fmt+" 文件名；不覆盖已有文件。");
    Status.Text="正在下载工程内的版式原件…";var bytes=await ReadAsset(t,row,row.DownloadPath,ResultCatalog.Mime(fmt)!,32*1024*1024);
    CheckSelection(t,row);var directory=Path.GetDirectoryName(d.FileName)??throw new InvalidOperationException("没有目标目录。");
    var tmp=Path.Combine(directory,".geospace-"+Guid.NewGuid().ToString("N")+".part");bool created=false;
    try{
     using(var f=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None)){created=true;await f.WriteAsync(bytes.AsMemory(),t.Token);}
     CheckSelection(t,row);File.Move(tmp,d.FileName,false);
    }finally{if(created&&File.Exists(tmp))File.Delete(tmp);}
    Status.Text="已保存 "+Path.GetFileName(d.FileName)+"；未自动打开文件或更改地图。";
   },t);
  }
  async void LoadCard(object sender,RoutedEventArgs e){
   if(target is not Target t||ResultCards.SelectedItem is not ProResult row||row.Layer==null)return;
   await Guard("正在核对空间成果并加入地图…",()=>{CheckSelection(t,row);return LoadPinned(t,row.Layer,false,row.TaskId);},t);
  }
 }
}
