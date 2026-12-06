# GeoSpace 项目规则

## 上传前检查

- 上传代码前，按本次改动范围在本地运行相关测试、类型检查、构建及必要的发行验证；修复发现的问题，并报告结果和未运行的检查。
- GitHub 的 `Project checks` 和 `Standalone GIS Web` 工作流保持停用。除非用户明确要求恢复，否则不重新启用，也不新增 GitHub 自动检查来替代。
- 本地检查命令参见 `README.md` 和 `.github/workflows/`；仅文档修改无需重复完整代码测试。
