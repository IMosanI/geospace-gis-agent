# GeoSpace 桌面 GIS 联动协议（开发预览）

本文是 QGIS、ArcGIS Pro 与 GeoSpace 的宿主适配约定。三端共享工程与服务，而非同步编辑本机 GIS 原文件。地图状态、数据传输和任务执行各有独立生命周期。

## 逻辑结构

```mermaid
flowchart LR
    Q["QGIS Processing / 插件"] -->|已同意的元数据、显式图层快照| G["独立 Web 网关"]
    A["ArcGIS Pro .pyt / .NET 侧栏"] -->|已同意的元数据、显式图层快照| G
    W["GeoSpace 工作台与 Agent"] <-->|工程上下文、模型、任务| G
    G <--> S["Python GIS 服务"]
    S -->|已完成且仍绑定的空间成果| G
    G -->|经核验的复制件| Q
    G -->|经核验的复制件| A
```

宿主使用原生地图操作；GIS 服务负责项目资源、模型运行和成果持久化。默认所有命令只连接本机独立 Web（HTTP 回环）；原生软件不需要共享同一 Python 环境；本联动元数据协议不发送实际要素或像元，显式分析/预览走原有流程。

## 1. 会话与只读上下文

所有路径均位于已有本机网关 `POST /api/geospace/request` 的白名单内：

```json
{
  "method": "POST",
  "path": "/v1/projects/<project-id>/desktop-sessions/<uuid-v4>",
  "body": {
    "host": "qgis",
    "host_version": "3.40.6",
    "sequence": 1,
    "active_layer": {
      "id": "opaque-layer-id",
      "name": "教学设施",
      "kind": "vector",
      "crs": "EPSG:4326",
      "feature_count": 6,
      "selected_count": 2,
      "fields": [{"name": "capacity", "type": "Integer"}]
    },
    "view": {"crs": "EPSG:4326", "extent": [103.9, 30.5, 104.2, 30.8]},
    "capabilities": ["context", "model.run"]
  }
}
```

| 操作 | 方法及相对路径 | 语义 |
|---|---|---|
| 发布/续期 | POST `/v1/projects/{pid}/desktop-sessions/{sid}` | 显式启用后发布；递增 sequence，重复相同快照可重试但不延长 TTL |
| 列举 | GET `/v1/projects/{pid}/desktop-sessions` | 仅本工程活跃会话；返回 `sessions` |
| 关闭 | POST `/v1/projects/{pid}/desktop-sessions/{sid}/close` | 空对象；清除元数据并短期拒绝延迟的旧请求 |
| 读取工程上下文 | GET `/v1/projects/{pid}/context?detail=summary` | 活跃时附加 `desktop_sessions`；这是辅助理解当前用户操作的元数据 |

`sid` 是随机 UUIDv4；关闭或失效后换新 ID。会话存活期 90 秒，客户端用低频心跳和变更快照更新。服务重启不恢复会话；旧序列或已关闭会话被拒绝，项目之间隔离。记录仅存活于当前服务进程，不随工程或研究复算包导出。限长、限会话数、拒绝非有限坐标和非法字段；元数据不含字段实际值、数据源 URI、路径、原始要素或遥感像元。显示名称也应由宿主和用户审查，不应存放账号密钥等个人信息。

可选 `active_layer.geospace_layer_id` 与 `geospace_resource_version` 必须一起提供，且仅代表最后绑定过的工程快照。服务返回 `binding_state`：

- `unbound`：仅桌面元数据，尚未绑定工程资源。
- `matched`：项目里仍有匹配的资源版本；不是对本机后续编辑或选择集与快照内容一致的证明。
- `stale`：该图层已移除或版本不匹配，应显式重新发送数据。

这些状态均不是执行指令；要分析桌面要素，必须明确发送整层或选择集快照。桌面范围当前仅用于展示，不自动修改工程视图。双向相机/选择联动和几何编辑不属于本阶段。

## 2. 成果监测、回载与并发保护

GET `/v1/projects/{pid}/desktop-completed-outputs` 返回 `layers`，仅包括最近已成功的单任务空间发布和成功模型运行的明确空间输出，且图层仍绑定相应成果。失败模型的中间产物、普通源图层、未发布文档、被重新绑定的成果不进入自动回载列表。

宿主以工程 ID、图层 ID、资源 ID/版本识别成果。开启自动回载之前建立当前成功成果的基线，只关注之后出现的新版本；切换工程重新建立基线。默认关闭自动回载，不覆盖已有源数据或原始编辑。下载失败不标记成功；可使用手动回载确认。宿主接收的是具备原生 GIS 格式的文件或副本，当前不承诺无损复制所有符号样式、版式与编辑操作。

图层内容响应包含本次解析的精确 `resource`。GeoTIFF 下载路由可指定 `expected_kind`、`expected_id`、`expected_version`（三者一起）；网关先从指定工程查证图层与期望的不可变资源再流式下载，失配以 409 拒绝。桌面客户端在下载前后检查绑定，写入独立临时文件、完成后原子替换缓存，不把下载中途文件当作成果。

## 3. 原生 Processing / ModelBuilder 使用已审核 GeoSpace 模型

原生工具箱仅为已保存模型提供受限、可检查的运行入口。首先在 GeoSpace 工作台确认模型 DAG、工具参数和输入图层，然后用原生审查工具获取输入节点到资源三元组的回执：

```json
{"input":{"kind":"dataset","id":"<resource-id>","version":"sha256:<digest>"}}
```

模型运行包含明确的工程、模型 ID、模型 revision、请求幂等键，以及审查时的 `expected_inputs`。在已有 `POST /v1/projects/{pid}/model-runs` 中，此字段可选；原生工具必须传入。服务在事务中重新编译图和解析输入：版本失配或输入绑定发生变化返回 409，不创建新运行。编译器产生的固定资源别名，仅当恰好来自已审查输入节点的实际连线且资源相同时才允许。未连线的固定输入、外部资源不能混入原生回执。其他 Web 调用不传该字段，保留旧协议。

原生包装限定已审核的 12 个本地内置工具。在 0.2.1 中另允许固定注册的 vector.buffer/QGIS 实现，仍由实时服务预检环境与参数；不允许通用 qgis.run 或未验收的 ArcPy 实现。拒绝任意脚本、浏览器执行、外部云或数据库工具。工具的运行版本记录在 ModelRun；服务仅在明确模型运行终态 succeeded 后提供最终空间结果。QGIS 提供原生 Processing 类型输出（矢量及栅格），ArcGIS Pro Python 工具箱提供对应类型的输出，实际桌面 SDK 安装与运行需分别验收。模型输入仍为 GeoSpace 工程快照，而非在本机原生 ModelBuilder 中无损重写一个任意工作流。

## 4. 验收与安全边界

- 会话和结果发现不得修改项目修订号、视图、输入图层、源文件或模型。
- 模型提交/完成与文件回载分别验证；测试错误场景包括旧序列、非法 URI、项目切换、断线、输入变更、错误输出类型和传输失败。
- 元数据发布和自动回载属于独立的显式开关；关停清理，在本机 GUI 线程操作地图对象，后台线程只传递序列化数据。
- 不运行模型生成的任意原生 GIS 脚本，不把 ArcPy 环境、账号或加密凭据放进项目文件。
- 当前是本机单用户协作架构，随机会话 ID 不是认证令牌，不用于互联网多租户或远程批处理。不要把服务直接开放到公网。

相关：[桌面适配器](../integrations/desktop/README.md) · [项目架构](../docs/architecture.md) · [开发与验证](../docs/development.md)。

## 第二阶段地图范围联动

真正的跨端地图范围使用独立[地图联动协议](map-link.md)，将发布者与跟随者方向显式隔离。第一阶段的桌面元数据及版本化快照协议保持兼容；地图联动消息不是模型绑定或主机编辑命令。
