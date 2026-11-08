# GeoSpace GIS DSH 插件

从 0.1.38 起，默认插件包仅包含共享工作台、Agent 宿主适配器和浏览器引擎，Python GIS 运行包独立安装。独立 Web 和插件共用同一套工程/任务接口。

## 安装与启动

1. 在 DSH 安装 `geospace-dsh-gis-0.1.39.tgz`，完全退出 DSH（包括托盘）后重新启动。
2. 下载服务版本 0.22.0 的本机平台运行包，例如 `geospace-gis-0.22.0-win32-x64.zip`。将其中的 `runtimes` 目录解压到用户目录 `.geospace` 下，最终应存在 `~/.geospace/runtimes/win32-x64/manifest.json`。Linux/macOS 使用保留可执行权限的解压工具，例如 `unzip 包.zip -d ~/.geospace`。
3. 运行包也可放在其他位置，在插件主组件配置 `runtimeRoot` 为包含 `manifest.json` 的平台目录，或设置 `GEOSPACE_RUNTIME_ROOT`。运行包按服务所在系统选择，不能混用 Windows 与 Linux Python。

插件默认先查找共享运行包目录，也兼容旧版插件内 `dist/runtime/平台`。已有 `backendUrl` / `GEOSPACE_BACKEND_URL` 继续连接原服务；`serviceMode=external` 明确外接，`bundled` 表示自动管理本机独立运行包。工程数据默认保存在 `~/.geospace/gis-data`，升级插件和替换运行包保留数据。同一数据目录只由一个服务占用；Web 和插件可连接同一个已有服务。

没有运行包时，工作台的“工程 → GIS 服务检查”会显示所需目录和接入说明。浏览器分析的工程读取与成果保存仍需要 GIS 服务。

## 本机 QGIS

在“分析 → QGIS 工具库 → QGIS 环境与路径”，或“工程 → GIS 服务检查 → QGIS 环境与路径”检测安装。可选择检测出的程序，也可输入 `qgis_process` / 官方启动脚本的绝对路径，点击“验证并使用此路径”。程序能返回实际 Processing 目录后才保存，失败保留原选择；可恢复自动检测。

检测覆盖 PATH、常见 Windows / OSGeo4W 目录、macOS Applications、Linux 标准目录，以及 WSL 下常见 Windows 安装位置。自定义安装目录通过路径输入指定。WSL 下 Windows 路径应写成 `/mnt/c/...` 或 `/mnt/e/...`。QGIS 配置属于 GIS 服务所在电脑；浏览器无需上传整套 QGIS。未安装 QGIS 仍可使用内置和浏览器 GIS。

配置保存在当前 GIS 数据目录的 `qgis-executable.json`。显式保存的选择优先于启动环境变量，清除选择后恢复 `GEOSPACE_QGIS_EXECUTABLE` / 自动检测。此接入默认跳过第三方 QGIS 插件，不代表所有本机算法均可执行。

## Web 分析

现有浏览器缓冲、查询、叠加、质心、融合、凸包、包络、多部件拆分及栅格指数继续提供。本版提供 GeoLibre WASM 按度简化线要素（`vector.simplify_degrees`）与线顶点提取（`vector.vertices`）；米制简化使用 `vector.simplify`。两类工具均，支持 LineString / MultiLineString，保留 JSON 属性、标识和来源。简化容差单位明确为经纬度“度”，不等同米制简化。含 Z 坐标需先转换为二维。浏览器单任务仍限制 8 MiB 输入/输出、10,000 要素和 100,000 顶点。

## 开发与发行

```bash
npm ci --prefix packages/gis-core
npm ci --prefix plugins/dsh-geospace
npm run build --prefix plugins/dsh-geospace
cd plugins/dsh-geospace
npm pack
```

默认 npm 打包不依赖运行包是否存在，且始终排除 `dist/runtime`。构建单个平台独立运行包：

```bash
python3 plugins/dsh-geospace/scripts/build-runtime.py --platform linux-x64
python3 scripts/pack_gis_runtime.py linux-x64 --output releases
```

独立运行包解压后可由 Web 和 DSH 共用。显式旧版完整打包脚本 `scripts/pack-runtime.mjs` 保留用于兼容交付。许可见 THIRD_PARTY_NOTICES.md；旧版安装、功能演进记录归档于仓库 docs/DSH插件历史说明-2026-11-06.md。
