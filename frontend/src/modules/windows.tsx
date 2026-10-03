import type { ComponentProps, ReactNode } from "react";
import { SourcesPanel } from "../components/SourcesPanel";
import { WorkflowPanel } from "../components/WorkflowPanel";
import { ToolboxPanel } from "../components/ToolboxPanel";
import { webTool } from "./webTools";

type UtilityProps = {
  sources: ComponentProps<typeof SourcesPanel>;
  workflow: ComponentProps<typeof WorkflowPanel>;
  toolbox: ComponentProps<typeof ToolboxPanel>;
};
type UtilityContribution = {
  title: string;
  size: {width: number; height: number};
  render: (props: UtilityProps) => ReactNode;
};
export const utilityContributions: Record<keyof UtilityProps, UtilityContribution> = {
  sources: {title: "在线数据源", size: {width: 820, height: 620}, render: props => <SourcesPanel {...props.sources} />},
  workflow: {title: "四步流程 / 模板与历史", size: {width: 980, height: 700}, render: props => <WorkflowPanel {...props.workflow} />},
  toolbox: {title: "注册工具箱", size: {width: 520, height: 560}, render: props => <ToolboxPanel {...props.toolbox} />},
};
export function ContributedWindow({id, renderTool, ...props}: UtilityProps & {id: string; renderTool: () => ReactNode}) {
  const utility = Object.hasOwn(utilityContributions, id) ? utilityContributions[id as keyof UtilityProps] : undefined;
  if (utility) return utility.render(props);
  if (webTool(id)) return renderTool();
  return <p className="message error">未知窗口扩展：{id}</p>;
}
