# 低空空域安全分析外部插件（零核心代码修改扩展）

本目录是一个标准的 **GeoSpace 第三方外部插件** 示例，展示如何在**不修改任何核心代码**的前提下扩展空间分析能力并自动接入 Web 工作台、移动端 PWA、模型构建器以及 MCP / CLI AI 助手。

## 启用方式

启动后端服务时通过环境变量指定插件扫描目录即可：

```bash
export GEOSPACE_PLUGIN_DIRS=/home/mosan/geospace/examples/plugins
```

启用后：
- `GET /v1/modules` 会列出 `lowaltitude.airspace`（`source: "external"`）；
- `POST /v1/tools/search` 可按“低空 / 无人机 / 禁飞区 / airspace”检索到 `lowaltitude.airspace_check`；
- 独立子进程 Worker 自动继承 `GEOSPACE_PLUGIN_DIRS` 并安全隔离执行该插件算子；
- 可通过 `GEOSPACE_DISABLED_MODULES=lowaltitude.airspace` 在启动阶段按需停用。
