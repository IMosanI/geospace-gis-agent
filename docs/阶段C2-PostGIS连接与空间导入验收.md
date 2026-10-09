# 阶段 C2：PostGIS 连接、空间查询与地图导入验收

日期：2026-10-09。项目主体仍为跨平台 GIS Agent 服务架构；主模型沿用 DSH 当前默认，Jev 仅辅助。本阶段完成数据库核心接入，不代表全部 47 项迁移、UI 或五类自然语言任务已通过最终验收。

## 已实施的模块与流程

新增 `data.postgis` 模块，注册 `db.status / db.tables / db.table_info / db.query / db.export` 五项逻辑能力；加上此前工具，共 29 项逻辑工具、9 个模块。连接凭据由人的专用连接入口提交；Agent 只使用工程拥有的 `ConnectionRef`。模块注册契约补充 provider，默认实现来自注册项，PostGIS 不冒充 Python 计算。QGIS 保持其原有替代实现和算法目录。

DSH 组合插件版本 `0.1.10`。独立“数据库”窗口含新建/重新连接、断开、刷新/搜索空间表、schema/几何/SRID、字段/主键/行数/WGS84范围、SQL查询、导入选项及结果表；任务记录可重新打开表格结果。空间表导入后复用 Project/Layer/Resource/Task 的图层、定位、分析、下载及制图。窗口代码和参数契约已经检查；实际鼠标操作和整体视觉仍待用户/浏览器验收。

## CCB 六项数据库工具的迁移对应

| 冻结需求 | 新入口 / 实现 | 本阶段证据 |
|---|---|---|
| CCB-TOOL-001 db_connect | 工程连接 API、DSH 人工凭据窗 | 实际 PostGIS 连接及重新连接；未向模型开放密码参数 |
| CCB-TOOL-002 db_status | db.status | 真实持久任务；状态指凭据可用，查询会单独连接并验证服务 |
| CCB-TOOL-003 db_list_tables | db.tables、空间表浏览与搜索 | geometry/geography 元信息实际读取；刷新与搜索已编码 |
| CCB-TOOL-004 db_table_info | db.table_info | 只读角色实际读取字段、PK、行数、SRID和WGS84范围 |
| CCB-TOOL-005 db_query | db.query | SELECT/CTE、聚合、空间函数、限额、精度及拒绝写入回归 |
| CCB-TOOL-006 db_export_layer | db.export、导入当前地图、成果下载 | 投影表筛选→WGS84 FeatureCollection→持久图层与来源 |

CCB-GIS-013 图形入口已完成上述界面代码，真实浏览器交互尚未标为通过。旧工具的任意服务器 output 路径改为统一产物下载，避免与宿主文件系统绑定；本阶段查询默认100行、最大1000行，空间导入默认1000、最大10000要素，截断会明确提示。

## 服务和凭据边界

- 连接描述按工程持久化，每工程最多16项。密码只保留在 GIS 服务父进程内存，不写连接描述、Task、Run、SQLite、Agent上下文或前端持久存储。不会自动读取本机密码文件，隐式 PGSERVICE 配置会被拒绝。服务重启后需重新连接。
- 重连维持 ID、创建时间和原数据库身份；改变主机、端口、库、账号或 SSL 模式请新建连接，避免排队任务指向其他数据库。失败重连保留原有效凭据。
- 默认主机为127.0.0.1/localhost/::1；远程主机由服务进程 `GEOSPACE_DB_HOSTS` 显式配置。支持 disable/require/verify-full；远程身份、多用户权限与证书部署不属于已验收范围。
- 独立 GIS worker 不接收密码。父进程启动临时 loopback broker，worker 仅提供已有 Task lease；broker 从持久化任务读取操作和输入，不接受调用者传入 SQL。开始和返回前都检查状态/租约，最终产物仍受原子发布事务与取消门禁保护。该 broker 不出现在 DSH 代理路由中。内部客户端禁用HTTP代理、拒绝重定向，租约不经主机的Web代理传输。
- 用户 SQL 以 PostgreSQL AST 检查单条 SELECT，导入WHERE仅允许一个条件，额外HAVING/WINDOW等子句会拒绝而非忽略；禁止写 CTE、DDL、锁、自定义OPERATOR、系统表、多语句、未允许函数、带 schema 的函数及不支持类型转换；事务只读，语句5秒、锁等待1秒、空闲事务8秒。应使用只读账号；只读事务和 AST 规则不等于数据库操作系统沙箱，也不承诺任意视图/UDF的全部副作用隔离。
- 服务端检查单行 JSON 大小后才传输，游标限制客户端累计内存；结果超过2MiB拒绝，操作检查10秒预算。保留大整数和无法无损转为 Web 数值的 Decimal 为字符串，重复查询列名必须用别名，避免属性被覆盖。

## 空间和来源约束

目前支持具有一个已注册 geometry/geography 列的空间表和视图；字段上限200、空间列目录上限1000。行计数和范围为实际查询结果，受语句时限约束。只读角色在 information_schema 看不到主键的问题已修复，采用选定表的只读目录元信息读取主键顺序。

输出实际转换为 EPSG:4326，保留原表 SRID、连接版本和结果 snapshot hash；未知 SRID 必须明确指定，混合 SRID 或冲突语义会被拒绝。NULL/空几何跳过，合法零命中产生空集合。主键使用类型保留的元组身份；无主键使用内容 hash 加重复出现序号，不能视为跨快照的稳定数据库主键。

数据库操作使用工程 Task API；旧同步 Run/Workflow 不承担项目连接权限与租约，因此会先拒绝。导出的空间快照可继续进入旧矢量/栅格任务图和新工程任务，不另建 Agent 循环。

## 验证结果

| 验证 | 结果 |
|---|---|
| 完整后端回归 | 1021通过，其中69项数据库检查（54契约/隔离/租约/进程检查＋15实际PostGIS检查）；217条依赖/旧路径警告，无失败 |
| DSH插件 | 47检查通过、build及pack通过；0.1.10实际安装与服务装载 |
| 原Web兼容 | 73检查和构建通过；构建仍有已有大包提示 |
| 实际数据库 | 独立 PostgreSQL18.6 / PostGIS3.6.2；只读gis_reader账号；唯一测试schema；用户数据库与配置未读取或修改 |
| 实际DSH认证与权限 | 匿名401；自身隔离宿主登录后的API成功；其他工程使用连接引用422 |
| 实际链路 | 7持久Task：5数据库工具＋buffer＋thematic；3合成设施筛2学校→2个1km缓冲面→PNG地图；2数据图层；重复提交同Task ID；重连维持连接ID |
| 数学/数据边界 | 3857→4326真实坐标、geography、未知/混合SRID、空间视图、空结果、超大行拒绝、精确大ID/Decimal、SQL百分号文字和无主键重复行通过 |

地图PNG已人工查看，其图形、标题、指北针与比例尺可辨认；这是结果产物检查，不是工作台UI截图验收。上述数据均为合成数据，不计作正式遥感/InSAR研究实验。主模型未在此次探针中调用，用户的DSH默认模型选择仍须在自然语言阶段验收。

## 可复现证据与下一步

源码：`backend/app/database/`、`backend/tests/test_database*.py`、`scripts/prepare_postgis_tests.py`、`scripts/postgis_semantic_probe.py`。本地证据在 Git 忽略的 `.state/postgis-regression.xml`、`.state/postgis-focused.log`、`.state/c1-api-evidence/dsh-postgis-proof.json`及同名PNG；凭据测试文件不提交。

CI 为 backend job 新建 PostGIS18-3.6 服务及专用只读角色，临时配置写入忽略目录。没有修改用户的数据库服务、DSH默认模型或主机认证配置；隔离测试DSH配置在安装前已备份。

后续优先：GeoServer工作区/图层/发布/WMS核心；Python受控执行/环境与预览剩余迁移；地图与属性表易用性；使用DSH默认主模型验证五类自然语言任务。复杂QGIS参数、正式样本、桌面与移动实际适配继续按计划。手机实测保持后置。

## 参考契约

- [PostgreSQL read-only transaction](https://www.postgresql.org/docs/current/sql-set-transaction.html)
- [Psycopg transaction management](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)
- [PostGIS official container versions](https://github.com/postgis/docker-postgis)

## 独立复查

GPT-6.1 Sol只读risk reviewer最终Go，独立执行54项数据库契约/进程/IPC检查通过。其发现的五项问题均已修复：显式自定义操作符绕过、WHERE额外子句被忽略、无PK空间view依赖ctid、近2MiB结果编码膨胀、HTTP代理影响内部broker。主代理补真实view和子进程传输回归。此Go不覆盖浏览器、主模型、移动端及尚未实施的其余模块。
