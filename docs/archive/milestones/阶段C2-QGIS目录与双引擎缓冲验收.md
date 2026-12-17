# C2增量：QGIS目录与双引擎米制缓冲

2026-10-08。主代理实施，GPT-6.1 Sol子代理补42项测试和只读review。完整C2与47项CCB GIS迁移仍进行中。

## 实现

新增独立providers/qgis模块：通过真实qgis_process读取算法目录与完整参数，固定Processing命令、JSON stdin传资源路径和参数。目录缓存5分钟，不修改QGIS用户配置，不加载已有插件。

GET /v1/providers、/v1/implementations报告提供者/实现；/v1/providers/qgis/algorithms与/{algorithm_id}读取实际目录及help。358目录项明确为catalog_only，不自动注册成已验收可执行工具。

TaskCreate新增可选implementation_id。vector.buffer可选择python或qgis，默认仍Python；QGIS实现要求工程源图层，并使用同一WGS84输入、区域UTM、米/千米、最大100km、dissolve和来源关系契约。native:buffer使用每象限32段，输出重新转WGS84，CRS、Polygon/数量、源索引和范围全部检查后才原子发布Artifact/Layer/Task。Run与Artifact记录实际实现，QGIS产物记录真实版本。

None及显式python在请求哈希中规范为旧默认语义，升级前的重试键可继续返回同一任务；qgis与python不会错误共用不同执行请求。不同工具不能任意选未注册实现。

DSH新增gis_qgis_tools目录/help工具、gis_tools实现描述、gis_run实现选择。工作台新增QGIS工具库，native:buffer可打开统一米制参数窗；其他条目明确显示“尚未接入统一执行与成果校验”。15项核心工具和常用枚举增加中文任务名称和说明。

## 实际验证

- QGIS4.0.3-Norrköping：实际list/help成功，native333＋pdal24＋3d1＝358，skip-loading-plugins。不把目录等同全部算法执行。
- 两个明确标记为synthetic的学校点：QGIS不融合输出2个面、融合输出1个面；Python融合输出1个面。三项均通过实际HTTP持久Task服务，queued/running/succeeded与工程结果图层存在。
- 同一区域UTM坐标下，本样例两引擎融合结果相对面积误差0、Hausdorff距离0米；仅为该合成样例的验算，不推论所有输入或版本完全相同，不作论文正式结论。
- 588项完整后端测试通过（含42提供者测试）；9插件检查与build通过。只读review Go后端范围。
- 公开可复现脚本scripts/qgis_semantic_probe.py会建立独立合成工程、数据与三任务，输出Git忽略证据文件；实际运行通过。
- 先前DSH实现539fd22的[CI 37732206071](https://github.com/IMosanI/geospace-gis-agent/actions/runs/37732206071) backend/frontend/dsh-plugin三项成功。

## 配置与平台边界

Linux服务器通过GEOSPACE_QGIS_EXECUTABLE指定qgis_process，或从PATH发现；当前本机开发可识别/mnt/c/path/to/QGIS/bin/qgis_process-qgis.bat，并通过Windows CMD桥接。源码和临时GIS文件均在ext4，处理器经WSL UNC访问临时资源；路径不插入shell命令。WSL桥接的批处理路径暂不接受空格或shell特殊字符，清晰报告不可用。

依据：[QGIS独立Processing官方文档](https://docs.qgis.org/3.44/en/docs/user_manual/processing/standalone.html)与本机4.0.3的真实list/help/run。文档版本和运行版本分开记录。

Windows桥完整进程树取消尚未验收；现有lease fence保证取消或过期任务不能晚到发布，但不据此声称Windows子进程已全部终止。输出或执行错误不向客户端发布供应商日志中的路径/凭据。

## 剩余工作

QGIS通用算法执行、多输出产物和更丰富参数面板仍待接入；358条不算已经实现358项空间分析。其他文件格式、绘制、完整制图、遥感DEM与DB/GeoServer继续迁移。主模型真实自然语言、浏览器UI、桌面/手机实机按原门禁补验收。
