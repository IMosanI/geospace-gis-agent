# GeoSpace GIS Core

`@geospace/gis-core` 0.1.0 是独立 Web 与 DSH 插件共用的源码包，拥有工作台、浏览器 GIS 执行器、网关路由、服务运行时、资源引用校验和 GIS Agent 工具。Node.js 24+。

| 公共入口 | 接入契约 |
|---|---|
| `@geospace/gis-core/workbench` | `Workbench`、`WorkbenchProps` 和工程类型；宿主通过 `renderAssistant(project)` 提供对话界面 |
| `@geospace/gis-core/assistant-ui` | 复用项目限域的成果视图或工具回执卡：`AssistantStudio`、`AssistantReceipt`、`useAssistantStudio`。工作台已自带视图，精简/移动宿主才需外包一层 |
| `@geospace/gis-core/client` | GIS 请求/下载、领域类型、请求截止时间和扩展状态读取 |
| `@geospace/gis-core/styles` | 工作台样式字符串；构建器须配置 CSS text loader |
| `@geospace/gis-core/server` | `registerCore`、`clientFor`、`createManagedRuntime`、扩展管理及服务诊断 |
| `@geospace/gis-core/agent` | `registerAssistant(ctx, config, api, {defineTool})`；宿主注入工具构造器，提供 tools/connection/systemPrompt/sessionController 和事件接口 |
| `@geospace/gis-core/build` | `browserOptions`、`browserWorkers`、`workbenchStyles`、`copyHostAssets`、`bundleCore` |

宿主通过 package exports 引用，禁止导入 `src` 内部路径。DSH 会话、插槽、原生对话和插件生命周期属于 `plugins/dsh-geospace`；独立 Web 的 HTTP/会话/页面入口属于 `apps/geospace-web`。共享生产代码不导入任一宿主，也不直接导入 DSH SDK。

## 开发与构建

在仓库根目录运行：

```bash
npm ci --prefix packages/gis-core
npm test --prefix packages/gis-core
npm run typecheck --prefix packages/gis-core
npm run build --prefix packages/gis-core

npm ci --prefix apps/geospace-web
npm test --prefix apps/geospace-web
npm run build --prefix apps/geospace-web

npm ci --prefix plugins/dsh-geospace
npm test --prefix plugins/dsh-geospace
npm run build --prefix plugins/dsh-geospace
```

宿主以本地 `file:` 开发依赖接入共享包，构建时将共享代码内联到发行产物。发行包启动不安装共享源码包，也不要求插件源码或插件构建产物。GIS 依赖由本包自己的 lockfile 管理；浏览器构建沿用宿主提供的单份 React。

`copyHostAssets(dist)` 校验并复制固定摘要的 WASM 和 Agent skill；`browserWorkers()` 编译四类 Worker；`bundleCore()` 在服务端内联共享包并保留其他运行时依赖。宿主须保留 `dist/engines`、`dist/skills`，并显式传入自己拥有的 GIS `runtimeRoot`。

`contracts/` 是 Python GIS 协议的发行快照。本包不依赖仓库外的文件；测试核对快照与 `backend/app` 内容一致。更改协议时同步快照并运行本包测试。

迁入的 352 项 GIS 回归归本包所有，DSH 适配回归继续归插件所有。附加检查覆盖公共入口、禁止深层导入和宿主反向依赖；两端另有仓库外发行产物安装与启动验证。

## 刷新、类型与诊断

工程数据、窗口和布局状态分别由独立 hooks 管理。活动任务 1.5 秒刷新，空闲 10 秒，后台页面 30 秒；焦点恢复或网络恢复触发检查。请求在完成后排下一次，工程切换和卸载会取消旧读取。

`contracts.generated.ts` 从后端 Pydantic 模型生成；修改服务端模型后，在仓库根运行 `PYTHONPATH=backend .venv/bin/python scripts/generate_client_contracts.py`。后端测试检查漂移，`npm run typecheck` 检查稳定 GET 响应、领域模型与状态 hooks。动态 GIS 工具参数继续使用运行时 Schema 校验。

失败或取消任务可以打开“查看诊断”；日志按任务及执行次数保存，单次最多 32 KiB，保留最近 5 次，屏蔽凭据并保留异常类型与调用帧。模型画板区分依赖、执行名额、浏览器确认与服务等待；独立分支最多并行两项，失败时取消同级计算。
