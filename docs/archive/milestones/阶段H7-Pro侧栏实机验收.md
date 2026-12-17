# H7 ArcGIS Pro侧栏实机验收

2026-11-02。独立Web0.3.1 / GIS0.20.0 / Pro适配器0.1.2。Pro3.0.1、Advanced许可、.NET6；本批未覆盖Pro3.3+。状态：真实对话及Web模型运行通过，修复后的Pro成果定位仍待界面复验。

## 已实际验证

| 环节 | 实际结果 |
| --- | --- |
| 侧栏加载 | Pro实际发现插件，WPF控件及嵌入WebView2连接隔离服务18781 |
| 活动图层传入 | 侧栏按钮发送2个合成点，value为80、120；源EPSG4326与属性保留 |
| 空选择集 | 明确拒绝，没有回退整层发送、没有新增服务图层 |
| 原生对话 | 从Pro嵌入助手实际发送请求；沿用用户现有默认主模型，工具核对ArcPy许可和输入 |
| 对话缓冲 | 任务090ab90b-78ca-42cf-ba34-f9c96a1232dc成功；ArcPy100米、不融合，2要素 |
| AI生成模型 | f2ed9d7a-1638-47b9-b139-9fd69c56fb0c首次校验通过并保存草稿，没有自动运行 |
| 人工审查运行 | Web审查value严格gt100及ArcPy100米，排列保存r2、检查后点击运行；f50baef5-3b10-41ca-83ef-f9a160b49c95四节点全部成功，仅发布1个最终图层，value120 |
| 数值/几何 | 两份缓冲投回EPSG32650检查，几何有效；100米顶点半径最大误差0.000104282米，输出4326 |
| 状态恢复 | 重开Pro、重启隔离服务后会话与草稿恢复；已发送请求未重复提交 |

输入使用独立测试工程H7-Pro-Sidebar.aprx及复制数据，不修改原课程数据。合成点仅作确定性验收，不作正式研究结论。测试工程准备通过临时SDK fixture公开API完成，准备后移出fixture插件；不冒称原生新建工程窗口已GUI验收。业务按钮和聊天提交为实际界面操作。

## 实测故障与修复

1. 原五参数ExecuteToolAsync选中了CancelableProgressor模态重载，Pro3.0内部eval_modal空引用。改为显式六参数CancellationToken异步重载及GPThread；真实图层按钮复测成功。依据[Pro3.0 SDK契约](https://pro.arcgis.com/en/pro-app/3.0/sdk/api-reference/topic9383.html)。
2. Python工具箱不自动添加自身目录，改为从自身路径定位公共客户端，原生全新解释器导入通过。
3. 窄侧栏发送按钮被模型名挤压，修正flex最小宽度；WPF控件增加间距及可访问名称。
4. 用户报告成果未显示。实际GP已加入缓冲图层，但自动定位抛出AttributeError：arcpy.mp没有MapView属性。改为检查实际视图的getLayerExtent能力，然后使用宿主相机；不再引用未导出的类型。依据[MapView](https://pro.arcgis.com/en/pro-app/3.0/arcpy/mapping/mapview-class.htm)及[Camera](https://pro.arcgis.com/en/pro-app/3.0/arcpy/mapping/camera-class.htm)公开方法，避免将地理范围直接当地图坐标。
5. 回载恢复语义名称、可见性、置顶，按本地资源路径去重；完整GP异常保留本机诊断日志，界面只显示短摘要，避免堆栈挤掉聊天区域。
6. 连接时自动填充成果下拉框、优先选中已有分析成果，并解释“刷新成果→回载至Pro地图”。GeoSpace登记成功与Pro地图已回载是两个步骤；模型草稿未运行时不会生成地图成果。

## 验证与当前边界

桌面客户端及Pro控制流6项检查通过；新增不导出MapView的Pro3.0宿主回归，验证定位、重复回载恢复隐藏图层，以及布局视图不误用相机。独立宿主6项通过；本机.NET编译0警告0错误。单测不替代实际宿主界面验证。

当前Pro最小化，computer-use恢复窗口被用户输入状态阻断，已请求恢复。新包0.1.2尚未替换当前正在运行的旧插件；修复后的实际定位、重复回载、栅格往返、隐藏/恢复侧栏继续待验收，不能将H6命令行结果或Web地图结果当作本轮Pro地图显示成功。

## 交付与操作

- C:/path/to/geospace/releases/geospace-pro-3.0-0.1.2.esriAddinX：Pro3.0/.NET6侧栏更新。
- C:/path/to/geospace/releases/geospace-arcgis-pro-0.1.2.zip：独立Python工具箱。
- C:/path/to/geospace/releases/geospace-web-0.3.1.zip：匹配紧凑助手界面的独立Web；GIS运行包0.20.0保持兼容，无需重下大包。

各ZIP CRC、关键源码/DLL与包内字节、镜像SHA256均核对。用户自行更新，彻底关闭Pro后使用新侧栏包重开；连接服务，刷新成果，选择名称，再回载。未修改用户DSH配置。既有GeoSpace测试安装包已备份于C:/path/to/geospace/validation/h7-pro/install-backup，其他插件未动。

实现提交40623a6、9d3548a、7958586；公开证据仅含合成结果、脱敏工具/任务状态与截图，不包含凭据、原始会话或本机诊断日志。数据见[evidence/h7-pro-acceptance.json](../../evidence/h7-pro-acceptance.json)，包见[evidence/h7-release.json](../../evidence/h7-release.json)。

![Web人工运行四节点模型](../../evidence/h7-model-run.png)
