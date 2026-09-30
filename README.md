# GeoSpace：跨平台 GIS Agent 毕业设计

本仓库研究并实现分层解耦的跨平台 GIS Agent 服务架构：大模型规划地理任务，Jev 在合法候选中选择工具、数据和执行环境，GIS 引擎执行分析，地理校验器检查结果。最终目标是支持 WebGIS、QGIS 桌面端和移动 PWA，并完成遥感解析、空间查询、缓冲区、InSAR 成果解析与地图制图。

当前版本完成 **M1 最小闭环**，并提前完成 M2 的 Jev 真实接口可行性验证：在 WebGIS 地图上选点、设置缓冲距离，服务生成真实的米制缓冲区 GeoJSON，前端显示并可下载结果。多工具 Jev 路由与后续分析链按照[项目进度计划表](docs/项目进度计划表.md)逐步接入；未实现功能不计为已完成。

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

检查命令：

```bash
cd /home/mosan/geospace
PYTHONPATH=.deps:backend python3 -m pytest -q backend/tests
cd frontend
npm run build
```

当前已验证：后端 10 项测试通过、前端 TypeScript/Vite 构建通过；实际 HTTP 提交返回成功任务与 Polygon 成果，距离属性为 1000 米；浏览器中点标记和缓冲区面均已显示。靠近 180° 经线或极点、目前无法正确绘制的请求返回 HTTP 422。完整请求与响应见[接口协议说明](protocols/README.md)。

2026-09-30 完成 TUI 工作台重构，桌面 1440 px 与手机 390 px 视口已检查。100 km 任务在侧栏关闭、底部成果展开后完整定位；手机执行区保持可见。导出操作已触发，但内置浏览器未返回下载落盘路径，详见验收记录。

## 当前实现与限制

| 模块 | 已实现 |
|---|---|
| 后端 | 工具注册与查询、参数及坐标校验、真实点缓冲区计算、任务与成果查询、Jev 工具语义识别接口 |
| WebGIS | TUI 工作台、顶部展开菜单、两侧可调停靠面板、底部属性与记录、地图选点、缓冲区显示与导出、Jev 判断及窄屏抽屉 |
| 协议 | M1 请求、上下文、工具描述及 GeoJSON 结果约定 |

后端任务与成果暂存于内存，服务重启会清空；当前仅支持普通区域的点缓冲区。可能跨 180° 经线或达到极点的请求会被拒绝，并返回原因。完整自然语言规划、Jev 多工具与跨终端路由、QGIS 桌面端、多源数据和其他 GIS 工具属于后续里程碑。当前 Jev 仅判断任务描述是否匹配已注册工具，明确的 GIS 参数仍需由用户填写。
