# H7 ArcGIS Pro侧栏实机验收

2026-11-02，实施中。基线：独立Web0.3.0 / GIS0.20.0，Pro3.0.1 / .NET6侧栏0.1.0此前仅编译和DAML校验，不作为GUI验收结论。

本轮验收：插件发现/加载、独立测试工程中活动图层和选择集快照、嵌入助手真实对话分析、模型校验保存→Web人工运行、矢量/栅格成果回载到Pro地图。同步检查空选择集、重复回载、跨CRS定位、侧栏隐藏/恢复，按真实问题修复。

本机仅新建GeoSpace插件发现目录Documents/ArcGIS/AddIns/ArcGISPro/{DE5A2BB1-8936-499B-B9B2-6A6898D52F01}，未覆盖其他插件。测试服务18781与原独立应用数据隔离；测试工程/下载位于E盘validation。模型沿用现有默认配置，密钥仅测试进程环境，不提交。源课程数据只读。

完成后在此记录逐项结果、截图、修复和发行摘要；未验证项保持待验收。

## 首轮界面发现

Pro3.0.1已实际加载插件，嵌入WebView2连接18781并显示工程助手。初次活动图层发送失败，只有空引用提示、服务端无新增图层；不能沿用H6命令行实测作为此项通过证据。已增加GP空返回/工具箱缺失的可读错误、私有诊断日志，以及工具箱自身目录依赖定位，继续复验。修正窄侧栏中发送按钮被模型名挤成竖排和原生按钮拥挤问题。

原生新建工程模态窗口被computer-use接口拒绝激活，使用独立临时SDK fixture按公开Project.CreateAsync和Geodatabase/LayerFactory接口创建测试工程与图层，完成后移出临时fixture插件。此准备步骤不冒称人工界面操作；核心业务按钮仍逐一实际点击。

首批修正已构建：独立Web0.3.1、Pro侧栏0.1.1；本机.NET编译0警告0错误、宿主6项与公共客户端4项检查通过。工具箱在全新原生Python进程中不借助测试脚本修改sys.path也可导入并列举工程。活动图层传入仍等待界面复验，不提前标成功。

私有日志确认空引用来自Pro3.0 SDK execute_helper.eval_modal，调用了CancelableProgressor重载并传空进度器。已改用显式CancellationToken异步重载及GPThread，排除模态helper；依据Pro3.0 ExecuteToolAsync公开契约。当前阶段不能把改代码/编译通过写成传入成功，等待真实按钮复测。

SDK契约核对：https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic9383.html 明确区分异步执行重载与锁定应用的进度器重载。私有诊断日志保留原始故障栈，公开证据仅记录错误类型/阶段，不提交本机日志或会话原文。

## GP异步复验与显示修正

显式六参数GPThread调用已通过真实侧栏按钮复验：2个合成点传入当前GeoSpace工程，属性value为80和120；空选择集明确拒绝且服务端图层数不增加。随后发现完整GP异常堆栈会挤占对话区域，现将主状态限制为可读短消息，完整错误保留于本机诊断日志。成果回载增加语义名称、可见/置顶、当前二维MapView按图层范围定位和按数据路径去重；这些显示改动继续进行实机复验。

定位使用Pro3.0公开MapView.getLayerExtent及Camera.setExtent接口，交由宿主处理地图投影，避免将WGS84源包围框直接当作地图坐标。参考：https://pro.arcgis.com/en/pro-app/3.0/arcpy/mapping/mapview-class.htm 。
