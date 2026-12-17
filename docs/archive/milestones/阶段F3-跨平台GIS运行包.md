# F3 跨平台GIS运行包

2026-10-17。继Windows x64内置核心后，补齐Linux x64/ARM64、macOS Intel/Apple Silicon。沿用同一GIS协议、持久任务、原生组件与Host自动启停；优先验证DSH Web中的实际使用。

## 平台与构建约束

每个平台交付独立tgz，只携带对应架构的解释器和GIS依赖，安装时检查操作系统/CPU。POSIX解释器采用python-build-standalone 20261013的CPython 3.14.8，固定上游SHA256；Windows保留3.14.4，均使用cp314普通GIL ABI。GIS依赖版本沿用F2，各平台单独固定wheel文件和摘要。用户端不执行pip，不借用系统Python或开发虚拟环境。

当前Rasterio/GDAL wheel要求Linux glibc 2.28+、macOS 15+，不将Alpine/musl算作受支持的Linux环境。将最低系统要求写入运行时清单并在启动前诊断。QGIS、PostGIS和GeoServer仍按需外接。

## 分步实施与验收

1. 提交方案与进度；固定4个平台的解释器、wheel与最低系统约束。
2. 扩展共同构建器、独立平台包、POSIX权限/符号链接处理和隔离启动；先完成Linux x64自包含包，迁移到新目录后实际运行，验证未引用开发环境。
3. 在隔离DSH Web中使用真实Linux运行包，完成新建/文件导入/分析、原生禁用停止与恢复、原工程状态保持。用户Desktop配置不改，测试profile修改前备份。
4. 原生CI矩阵分别构建Linux x64/ARM64及macOS两架构，测试从tgz解压后的解释器、真实Shapefile/TIFF、缓冲/统计/制图、停止/重启保持；保留Windows回归。未原生通过的平台不提前标通过。
5. 校验各发布包与记录摘要，更新实施计划、进度和证据，分步提交推送。macOS系统签名/交互式Desktop、其他发行版实机、移动端和主模型研究实验单独验收。

运行包必须保存解释器、原生库及wheel许可证，不能遗漏POSIX执行位或打包器跳过的符号链接目标。工程数据独立于插件安装目录，升级/停用不删除。既有显式地址继续外接，bundled模式明确使用内置。

来源：[python-build-standalone分发说明](https://gregoryszorc.com/docs/python-build-standalone/main/distributions.html)、[20261013发行版](https://github.com/astral-sh/python-build-standalone/releases/tag/20261013)、[GitHub原生runner架构](https://github.com/actions/runner-images#available-images)。

## 第一批实施记录

方案8ef27de、实现a25234c已提交推送。4个平台均已固定47个wheel与解释器，构建器、按平台独立tgz及最低系统检查完成。插件0.1.31；GIS协议/服务仍0.16.0。POSIX执行位保留、内部符号链接转实际文件，运行时禁用用户site-packages。353项插件测试与构建通过。

Linux x64真实包解压到包含空格的新目录后启动约3.6秒；解释器、标准库和GIS模块均来自包内，Shapefile/TIFF导入、缓冲/统计/PNG制图及停止/重启保持通过。独立Web已自动恢复原F2工程两图层，诊断显示CPython3.14.8和插件内置模式，进程可执行文件核对指向解压包。Web完整交互和最终包仍在验证中。

首轮[原生CI](https://github.com/IMosanI/geospace-gis-agent/actions/runs/39001541961)的Linux两架构、Apple Silicon、Windows、后端及前端通过；Intel macOS制图仍运行时被验证脚本30秒阈值提前结束。验证等待调整到服务现有180秒任务上限之后，不改变实际任务时限；需重跑确认，不能把该平台提前标通过。

仅测试profile package.json第5行改为真实Linux包，并更新其node_modules符号链接；配置/overlay/cordis.patch修改前备份为.f3-before-20261017，测试数据库也已快照。用户Desktop配置和默认模型未改。

## 最终验收与交付

插件0.1.31/GIS0.16.0。[最终CI 39002005447](https://github.com/IMosanI/geospace-gis-agent/actions/runs/39002005447)对应24ad360，8作业全部成功：1440后端（含真实PostGIS）、353插件、73旧Web和构建；3项GeoServer真服务跳过。4个POSIX目标使用各自原生runner，从tgz解压到含空格的新目录，再运行包内解释器及真实GIS任务。Windows保留独立原生回归。

| 平台 | 原生验证 | 启动就绪时间 | 完整包（十进制MB） |
|---|---|---:|---:|
| Linux x64 / Ubuntu 24.04 | 解压、依赖路径、导入、3类任务、停止/重启保持通过 | 7.1秒 | 277.6 |
| Linux ARM64 / Ubuntu 24.04 ARM | 同上 | 3.4秒 | 258.5 |
| macOS Intel / macOS 15 | 同上 | 11.6秒 | 190.5 |
| macOS Apple Silicon / macOS 15 | 同上 | 2.8秒 | 182.0 |
| Windows x64 | 原生依赖/导入/3类任务及重启保持回归通过 | 2.8秒 | 181.9 |

表中时间是CI单次观测，不是性能保证。3类任务为100米缓冲、真实标定TIFF统计和分级PNG制图，均由包内Python工作进程执行；工程图层ID在重启前后相同。解释器、标准库/内建模块与NumPy、Rasterio、Pyogrio、Pyproj、Shapely、Matplotlib、SciPy、Scikit-learn、Psycopg来源检查通过。首次制图等待遵循服务既有180秒上限，未因验收调整生产任务限制。

Web优先验收使用真正Linux自包含包，不再使用F2开发wrapper。原F2工程和两图层恢复，新建“F3 Linux 自包含 Web验收”，通过原生文件选择器导入EPSG:3857 Shapefile和带NoData/scale/offset的双波段TIFF，显式选择“GIS服务”完成100米缓冲并加入图层。DSH原生主组件关闭后原端口56068停止；恢复后新PID/端口55564，工程/图层ID和已完成任务保持，最后工程有3图层。PID可执行路径核对指向解压包。TIFF保留2波段、-9999 NoData及0.1/0.2标定比例。

期间WSL测试虚拟机发生整体重启，DSH与全部构建进程被中断；恢复独立宿主后，工程与已完成缓冲仍在。该事件不计为插件主动退出成功；原生组件停止和重新启用另行实际验证。未完成的发布包重新生成并核对摘要。第一次TIFF加入操作未等完成就切换页面，随后重新导入并等待图层可见，最终读取服务资源确认；不将中间尝试计为成功。

5个包分别只含对应runtime，安装元数据声明os/cpu，生产manifest不含development标记。所有57,766个成员按发布暂存文件逐一核对字节，无遗漏的符号链接；POSIX解释器执行位保留。E盘镜像再核对完整SHA256。发布包位于C:/path/to/geospace/releases，命名geospace-dsh-gis-0.1.31-平台.tgz，README-0.1.31.md提供选择表与摘要。Windows同步包供用户自行更新；未改Desktop配置。Web实际包与最终Linux发布负载核对，只有发布说明更新并已对齐。

[机器证据](../../evidence/f3-platform-runtime.json)包含各包摘要、CI原生结果、Linux依赖来源、任务与Web工程状态；原用户存储14个工程ID经只读查询保持。配置备份说明见上节，更新仅限隔离测试profile第5行及包链接。QGIS/PostGIS/GeoServer仍按需连接外部引擎，主模型和Jev未调用。

![Linux自包含GIS工作台诊断](../../assets/f3-linux-managed-service.png)

后续仍需：macOS Desktop交互和系统签名/下载链实机、其他发行版/旧系统、移动端；旧CCB工程兼容、Python GIS需求与47项差距核对、主模型五类任务及Jev消融。原生CI通过不等于这些研究门禁完成。
