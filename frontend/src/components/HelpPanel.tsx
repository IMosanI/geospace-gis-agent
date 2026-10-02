import { useEffect, useRef } from "react";
import { X } from "lucide-react";
export function HelpPanel({
  section,
  onClose,
}: {
  section: "project" | "usage" | "shortcuts" | "limits";
  onClose: () => void;
}) {
  const dialog = useRef<HTMLElement>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  useEffect(() => {
    returnFocus.current = document.activeElement as HTMLElement;
    dialog.current?.querySelector<HTMLButtonElement>("button")?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Tab" || !dialog.current) return;
      const focusable = Array.from(
        dialog.current.querySelectorAll<HTMLElement>(
          "button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])",
        ),
      ).filter((element) => !element.hasAttribute("disabled"));
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      returnFocus.current?.focus();
    };
  }, []);
  const content = {
    project: [
      "当前项目",
      "GeoSpace 是空间数据分析工作台。导入的 WGS84 GeoJSON 存入服务数据目录，支持点/数据缓冲、摘要、精确查询与面掩膜相交；底图为 OpenStreetMap 在线瓦片。",
    ],
    usage: [
      "操作说明",
      "在项目菜单或浏览器导入 GeoJSON、加载合成样例。从处理菜单打开独立工具窗，选择来源与条件后显式运行；底部切换源数据/成果属性并导出完整文件。从流程入口或处理菜单打开四步模板窗口，设置来源/目标筛选和缓冲距离，运行后查看各步真实产物；刷新后可从已保存流程取回记录。Jev 建议只打开对应工具窗口。",
    ],
    shortcuts: [
      "快捷键",
      "Esc 优先关闭菜单或说明、取消地图选点，再关闭拥有焦点的工具窗并保留草稿；窗口菜单与底部窗口条可恢复窗口。菜单内使用上下方向键选择项目，Enter 执行。左右侧标签栏可通过 Tab 聚焦和 Enter 操作。",
    ],
    limits: [
      "当前能力边界",
      "导入限 5 MiB / 10000 条，仅 Point/MultiPoint/LineString/MultiLineString/Polygon/MultiPolygon；拒绝 GeometryCollection、空几何、非法拓扑、非有限坐标及其他 CRS。数字仅接受有限值及安全整数（±9007199254740991 内）；大整数 ID/属性请用字符串。bbox 须有正面积。属性表显示前 200 条；导出包含全部。数据与任务保存在服务端，刷新可从目录重选；可从已保存流程取回任务及步骤，但不自动续跑或恢复完整工程。数据缓冲最多 1000 条来源、100 km，要求同一 UTM 分带/半球、纬度 -80—84°、范围跨度不超过 5°；面掩膜相交只接受面或空掩膜。修改输入保留上次运行成果并标记输入已修改；查看成果才显式切换地图与属性。",
    ],
  }[section];
  return (
    <div
      className="help-backdrop"
      onPointerDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        ref={dialog}
        className="help-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={content[0]}
      >
        <div className="dock-heading">
          <strong>{content[0]}</strong>
          <button
            className="icon-button"
            aria-label="关闭说明"
            onClick={onClose}
          >
            <X size={16} />
          </button>
        </div>
        <p>{content[1]}</p>
        <button className="wide-button secondary" onClick={onClose}>
          关闭
        </button>
      </section>
    </div>
  );
}
