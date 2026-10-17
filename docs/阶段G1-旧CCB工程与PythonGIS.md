# G1 旧CCB工程兼容与Python GIS核心

2026-10-17，状态：实施中。承接F3，Web优先；本批不推进手机实机。

## 已核对的旧契约

只读审查 E:/.Down/ccb 活跃源码：opencode/packages/app/src/pages/session/geo-preview.tsx 的 ProjectFile/saveProject/loadProject、geo-theme.ts 的 LayerEntry，以及 geoagent-tools/python_mcp/server.py。不涉及pi废案。

旧工程为version=1的JSON，记录center/zoom及图层path、kind、可见性、矢量/栅格/WMS样式；没有原始数据、底图或绘制内容。新导入创建独立工程，保留排序与视图，矢量/栅格源先显示为缺源，通过现有文件重绑定恢复；不把旧Windows路径当Web服务可任意读取的文件。WMS定义保留并明确重连，不能当TIFF。旧数值分级配置与栅格波段在源数据恢复后验证。

旧Python有run_python(code,timeout)与python_env_info。新实现复用包内Python、统一工具目录、工程ResourceRef、持久任务和产物发布。输入为工程资源快照，工作目录独立，支持报告、GeoJSON和GeoTIFF输出；不提供在线pip安装。子进程隔离用于超时/取消，不宣称OS沙箱。助手仅提交待确认代码，人工在工作台查看后执行；恢复中断的脚本不得自动重放有副作用的代码。

## 分步交付

1. 旧CCB JSON导入：验证结构/版本，事务创建工程与幂等回执，保留缺源层及旧样式，定向验证后提交，最终合并状态进行Web导入与重新绑定验证。
2. Python环境与执行：工程资源输入、有限输出日志、超时/取消、报告/矢量/栅格结果、人工确认及重启边界，独立可移动窗口和助手接入，定向测试后提交。
3. 完整回归、隔离DSH Web实际操作与产物核验，更新进度/兼容说明并打包发布。用户Desktop配置和原工程库不作测试目标。

## 验收记录

旧工程结构与重绑定已实现，新增12项后端检查；工程包/重绑定定向合计35通过。JSON通过认证Host代理进入POST /v1/project-packages/legacy；WMS不访问上游，导入为断开。保留点颜色/半径及线色，五级旧分类保留字段/方法并提示色带映射。Web合并验收及Python继续实施，不据此认定47项全部迁移。
