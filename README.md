# GeoSpace：跨平台 GIS Agent 毕业设计

本仓库研究并实现分层解耦的跨平台 GIS Agent 服务架构：大模型规划地理任务，Jev 在合法候选中选择工具、数据和执行环境，GIS 引擎执行分析，地理校验器检查结果。最终目标是支持 WebGIS、QGIS 桌面端和移动 PWA，并完成遥感解析、空间查询、缓冲区、InSAR 成果解析与地图制图。

当前完成 **Web-W1 数据与查询闭环**：导入 GeoJSON、读取数据目录和属性、执行空间/属性查询与点缓冲，获取 JSON 摘要或 GeoJSON 成果。Jev 在三项真实工具中选择并切换对应表单，数据、任务和产物由 SQLite 持久化。先完善 Web 主要功能，再延伸桌面与移动端；后续分析链按[项目进度计划表](docs/项目进度计划表.md)推进。

GitHub 私有仓库：[IMosanI/geospace-gis-agent](https://github.com/IMosanI/geospace-gis-agent)。通过验收的里程碑提交持续同步。

## 工作目录

Git 仓库位于 WSL Ubuntu：`/home/mosan/geospace`。Windows 文件管理器可通过 `\\wsl.localhost\Ubuntu\home\mosan\geospace` 访问。源码和依赖保留在 Linux 文件系统，原始研究文件仍保留在 `E:\geospace`。

## 资料

- [项目实施计划书](docs/跨平台GIS-Agent项目实施计划书.md)
- [项目进度计划表](docs/项目进度计划表.md)
- [参考项目借鉴与前端设计建议](docs/参考项目借鉴与前端设计建议.md)
- [研究报告原文](docs/deep-research-report.md)
- [Jev 可行性记录](docs/jev-可行性记录.md)
- [TUI 工作台重构方案](docs/UI重构方案-TUI工作台.md)
- [TUI 工作台验收记录](docs/UI重构验收记录.md)
- [Web 阶段实施契约](docs/Web阶段实施契约.md)
- [Web-W1 验收记录](docs/Web阶段W1验收记录.md)
- [GitHub 上传记录](docs/GitHub上传记录.md)

## 启动与验证

以下命令均在 WSL Ubuntu 的 `/home/mosan/geospace` 运行。当前 WSL Python 缺少 `venv` 模块，后端依赖安装在仓库内被 Git 忽略的 `.deps/` 目录：

```bash
cd /home/mosan/geospace
python3 -m pip install --target .deps -r backend/requirements-dev.txt
PYTHONPATH=.deps:backend python3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

另开一个终端启动前端：

```bash
cd /home/mosan/geospace/frontend
npm ci
npm run dev
```

打开 `http://localhost:5173`，点击地图设置中心点，通过右侧“分析”标签或顶部“处理 → 点缓冲区”打开分析面板，输入距离和单位并运行。成功后在底部属性区查看成果，切换“运行记录”可追溯真实操作。前端开发服务器会将 `/health` 与 `/v1` 请求转发给本机后端。任务描述可交由 Jev 识别工具；数值参数仍以表单为准。

数据流程从“项目 → 导入 GeoJSON / 加载合成样例”或浏览器面板开始。选择数据后查看“源数据属性”，通过“处理 → 数据查询”设置字段、比较类型及可选 bbox。合成样例 category=字符串 hospital 命中 3 条，capacity>=数值 100 命中 4 条；它不是实际研究数据。摘要工具输出 JSON，查询输出 GeoJSON。Jev 建议可以改变当前工具，执行需再次显式点击。

检查命令：

```bash
cd /home/mosan/geospace
PYTHONPATH=.deps:backend python3 -m pytest -q backend/tests
cd frontend
npm test
npm run build
```

当前已验证：后端 137 项测试、前端 12 项工作流检查及构建通过；实际 Web 导入、属性、查询、零结果、Jev 工具切换和摘要通过。重启服务后原数据、任务与产物仍按原 ID 可取回。完整请求与响应见[接口协议说明](protocols/README.md)。

2026-09-30 完成 TUI 工作台重构，桌面 1440 px 与手机 390 px 视口已检查。100 km 任务在侧栏关闭、底部成果展开后完整定位；手机执行区保持可见。导出操作已触发，但内置浏览器未返回下载落盘路径，详见验收记录。

## 当前实现与限制

| 模块 | 已实现 |
|---|---|
| 后端 | GeoJSON 导入/目录/摘要、参数与地理校验、三工具执行、SQLite 任务/产物保存、按数据过滤的 Jev 工具选择 |
| WebGIS | TUI 工作台、导入和目录、点线面源图层、属性表、缓冲与查询表单/成果、JSON/GeoJSON 导出、Jev 建议进入对应表单 |
| 协议 | 统一任务外壳、数据描述、工具输入 Schema、Feature/FeatureCollection/DatasetSummary 产物 |

本地目录、任务和产物存于 Git 忽略的 `.state/geospace.sqlite3`，可用 `GEOSPACE_STATE_DIR` 改变目录。完整工程自动恢复尚未实现，页面刷新后重新从目录选择数据。

GeoJSON 当前限 5 MiB / 10000 要素，支持 WGS84 的六类非空点线面，其他 CRS/GeometryCollection/非法拓扑需先转换或修复。数值须有限，具有整数值的数字在 ±9007199254740991 内；更大 ID 或精确数值使用字符串，系统明确拒绝超界而不静默舍入。属性表仅显示前 200 行并标明总数，完整导出不截断。

完整自然语言规划、Jev 跨执行环境路由、多源服务连接器、遥感/InSAR 和地图制图继续实施。QGIS 与实际手机验证在 Web 功能稳定后开展。当前 Jev 负责工具选择，开放参数仍由用户填写。
