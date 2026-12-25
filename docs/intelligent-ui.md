# GeoSpace Intelligent UI：可信成果展示

这不是把一个外部生成式 UI 项目整套嵌入 GeoSpace，而是借鉴 [Open Intelligent UI](https://github.com/CopilotKit/OpenIntelligentUI) 与 [OpenUI](https://github.com/thesysdev/open-intelligent-ui) 的原生交互组件思路，将已有 GIS 工具、任务、版本化成果接到安全的界面组件。参考 [CopilotKit Generative UI](https://docs.copilotkit.ai/openai-agents-python/concepts/generative-ui-overview) 的 controlled component / tool-call rendering 方向。

## 三端交互约束

- GIS 助手：人读的对话 + 实际工具回执 + 工程成果架。对话里出现的卡片只对应本会话已解析任务 ID；工程成果架独立、明确展示当前工程历史。能查看统计、图层和地图预览的入口指向实际成果，不凭模型生成的文本判断任务已完成。
- QGIS 与 ArcGIS Pro：连接/工程上下文、成果、联动分层。成果清单只显示当前已绑定 GeoSpace 工程；空间回载沿用真实已发布资源快照、明确的用户操作及既有自动回载设置。
- 桌面插件使用已配置的 Web 工作台承接真正的 GIS 助手会话和完整任务详情；没有在原生插件里虚构第二个 LLM 客户端。只有深链通过工程、任务校验才允许定位。
- 所有卡片均为应用内固定组件，数据当作数据。禁止让模型输出、执行任意 HTML、JS、下载 URL、路径或隐式 GIS 写操作。模型未运行/失败时显示状态，不伪造指标、图形或下载成果。

## 只读成果契约

```
GET /v1/projects/{project_id}/assistant-results
GET /v1/projects/{project_id}/assistant-results/{task_id}
GET /v1/projects/{project_id}/assistant-results/{task_id}/preview.png
GET /v1/projects/{project_id}/assistant-results/{task_id}/asset/{png|pdf|svg|jpg}
```

目录返回最近 40 个独立工程任务，按数据库提交顺序；`truncated` 明确标志还有历史。单任务读取可查旧记录，不以最近 40 个为权限窗口。模型子任务不出现在独立任务目录；原生插件已有 `desktop-completed-outputs` 继续覆盖模型最终发布图层。状态为 queued/running/cancelling/cancelled/succeeded/failed 时照实展示；只有 succeeded 且真实产物存在才返回 artifact_id。只有当前仍存在、未重新绑定、已正式发布且与该任务 artifact ID 匹配的图层有 resource 与 output_layer_id；其他结果保持可查看，不擅自重新建立图层。

固定指标来自实际产物 JSON 中明确的受控字段。空间图层提供真实要素数或栅格维度、有效像元/目标像元、面积及坐标系等（仅存在的值）；MapLayout 提供实际格式、DPI、投影、渲染显示像元数和制图预检提示数。不能用渲染像元数替代分析统计。

单任务详情可额外返回 `table_preview`，仅对明确允许的栅格统计/分类聚合报告提供最多 **5 行×5 列** 数值预览、原始行列数和实际列名。不会自动返回数据库查询结果行、原始要素属性、几何、提示词、参数、日志或返回内部文件路径。

地图预览及下载使用受控同工程、同成功任务、同真实 map 产物的相对路径，服务器验证媒体类型、尺寸与注册资产；不接受外部 URL 或调用者提供其他 artifact ID。预览 PNG ≤8 MiB，主格式 ≤20 MiB；SVG 只作为附件下载，不作为任意 HTML 执行。API 不修改工程修订、任务状态或地图数据。原生加载前仍须核验当前项目和发布资源版本。Web gateway 只开放固定 GET 路径。

服务能力标志：`assistant_results`。旧服务没有该能力，客户端应明确提示版本不匹配，而不是显示不存在的结果。

## 实测边界

本次以合成教学数据完成真实 GIS 作业和三端界面/契约测试；另使用用户原有鄱阳湖研究样区的 MNDWI 数据进行真实结果展示，并独立核对掩膜。合成数据明确标为合成；鄱阳湖样区数字也不是全湖面积或分类精度证明。见 [专项验收](evidence/intelligent-ui-2026-12-25.md)。Windows ArcGIS Pro 的 WPF/SDK 原生运行需要目标机与许可证，不能以源文件验证替代目标机启动。正式发布门槛与以前相同。
