# C2增量：QGIS通用执行与参数窗口

2026-10-09。主代理实现核心和界面；GPT-6.1 Sol子代理完成初版44项契约测试后遇到额度限制，运行回归、界面和后续核验由主代理接手。此阶段没有虚构独立review通过。

## 交付

新增qgis.processing模块与qgis.run逻辑工具，共24项逻辑工具、8模块。QGIS安装目录仍是358项元数据，不将它们计为全部验证可运行算法。原vector.buffer的Python/QGIS双实现和米制专用窗口保留。

算法帮助接口添加geospace_execution契约，区分资源、布尔、数值/距离、枚举、字段、坐标系、波段、空间输出和不支持类型。只有已安装native算法、可接入的必需参数与空间输出能够进入通用执行。可选未支持参数明示不接受，脚本/表达式/SQL/任意文件或连接参数不能借默认值混入执行。非空间表输出不冒充空间图层。

QGIS工具库增加打开参数窗口。常用算法/参数有中文名称；源图层先显示，字段跟随所属输入，多个图层和枚举无需JSON编辑器，高级选项折叠。同工程图层引用转为sources/rasters和bindings；移除或类型不兼容的引用不能提交。原生缓冲区仍优先打开专用米制工具。提交失败重试在同窗口和同输入下保留request_key。

输入路径和全部输出路径由服务分配在私有临时目录；执行通过JSON标准输入，资源路径不进入shell拼接。结果矢量经带CRS的FlatGeobuf读取并转为共同WGS84资源，栅格保留真实CRS/网格。选定空间输出与Run/Task/Layer按已有事务发布，其他输出不冒充已发布产物。

矢量默认区域UTM或显式米制投影；距离值按所用投影平面的米单位，局部精度优先自动区域UTM或专用缓冲区。栅格须共享真实CRS，改变网格需先显式重投影；校准值、NoData与单位进入私有输入TIFF，scale/offset只用一次。DEM坡度/坡向/阴影要求米制网格；非米制或未知高程单位需核对并明确Z_FACTOR。已知坡度/坡向输出声明degree并写入真实TIFF单位。

## 验证

- 完整后端952项通过；其中QGIS通用新增53例，覆盖合法类型、注入/路径覆盖、资源完整绑定、真实FGB与GeoTIFF、字段/波段/距离/枚举/CRS、不可用引擎、工程归属与失败发布回滚。模块开关/计数同步验证。
- 插件43项检查及build/pack通过，包含4个通用表单回归；0.1.9安装到隔离DSH 0.2.0-rc.2，实际载入代码确认环境origin覆盖。
- 真正QGIS4.0.3执行：质心3点、按group融合2要素、自裁剪3要素、图层合并3要素、按value筛选1要素、重投影3要素、8×8米制DEM坡度。坡度均值63.4349518°，与arctan(2)解析值一致，单位degree，PNG可读。
- 上述7项通过DSH认证代理提交持久任务、获得产物及结果层；2源层加7结果层，共9层；匿名请求401。算法ID、版本、参数、绑定和源资源版本可追溯。输出IDs遵从QGIS重新编号策略，不承诺保持输入Feature.id一一对应。
- 直接CLI/DSH证据位于忽略目录.state/c1-api-evidence/qgis-generic-direct-proof.json和dsh-qgis-generic-proof.json，完整回归为.state/qgis-generic-regression.xml。全部输入为合成数据，不计正式实验。
- 制图提交a64c3b6的[CI 37805420692](https://github.com/IMosanI/geospace-gis-agent/actions/runs/37805420692)三job成功。

测试过程中WSL重启后原端口出现冲突/通信问题，改用专属18768端口；DSH进程设置GEOSPACE_BACKEND_URL，仍经相同loopback-origin白名单。没有修改Windows网络配置或终止浏览器。已安装相同版本包不会可靠刷新内容，因此本阶段最终验证版本升为0.1.9。未读取或修改用户模型凭据。

## 范围与门禁

每类最多8个输入资源、64参数/32KiB参数对象、1e12以内数值绝对值及100km距离；每个选定输出最多16MiB，另须通过共同矢量/栅格资源与JSON约束。临时输出转换不能绕过工程资源成员门禁。默认UTM有同区域、同半球和数量限制；不适用时提示选择显式米制坐标系。

本轮验证7个代表算法，不宣称全部358算法都成功；更多算法按其参数类型和数据条件逐项扩展/验收。脚本、表达式、文件、SQL、非空间表及复杂参数仍未开放。Windows原生进程树完整取消尚未验证，任务发布有租约隔离；浏览器窗口拖动/交互、真实主模型自然语言和完整47项仍未完成。

用户确认沿用DSH当前默认主模型；GIS插件复用宿主会话/Agent，不另选或强制模型，Jev保持可选辅助。隔离验证宿主的模型端到端调用未作为本轮通过项。

依据[QGIS命令行官方文档](https://docs.qgis.org/3.44/en/docs/user_manual/processing/standalone.html)、[qgis_process官方实现](https://github.com/qgis/QGIS/blob/master/src/process/qgsprocess.cpp)及本机4.0.3真实list/help/run。距离参数与父层CRS的关联依据[QGIS API](https://qgis.org/pyqgis/4.0/core/QgsProcessingParameterDistance.html)。
