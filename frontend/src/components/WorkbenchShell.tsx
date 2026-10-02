import { useEffect, useRef, useState } from "react";
import type {
  CSSProperties,
  ReactNode,
  PointerEvent as ReactPointerEvent,
} from "react";
import { ChevronDown, X } from "lucide-react";

export type MenuItem = {
  label: string;
  action: () => void;
  disabled?: boolean;
  reason?: string;
  danger?: boolean;
};
export type Menu = { label: string; items: MenuItem[] };

export function MenuBar({ menus }: { menus: Menu[] }) {
  const [open, setOpen] = useState<number | null>(null);
  const root = useRef<HTMLElement>(null);
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    const onOutside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(null);
    };
    const onEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && open !== null) {
        event.preventDefault();
        event.stopPropagation();
        setOpen(null);
        buttons.current[open]?.focus();
      }
    };
    document.addEventListener("pointerdown", onOutside);
    document.addEventListener("keydown", onEscape, true);
    return () => {
      document.removeEventListener("pointerdown", onOutside);
      document.removeEventListener("keydown", onEscape, true);
    };
  }, [open]);

  const focusItem = (
    menuIndex: number,
    step: number,
    edge?: "first" | "last",
  ) => {
    const enabled = Array.from(
      root.current?.querySelectorAll<HTMLButtonElement>(
        '[data-menu="' + menuIndex + '"] .menu-item:not(:disabled)',
      ) || [],
    );
    if (!enabled.length) return;
    const current = enabled.indexOf(
      document.activeElement as HTMLButtonElement,
    );
    const next =
      edge === "first"
        ? 0
        : edge === "last"
          ? enabled.length - 1
          : current < 0
            ? step > 0
              ? 0
              : enabled.length - 1
            : (current + step + enabled.length) % enabled.length;
    enabled[next].focus();
  };

  return (
    <nav
      ref={root}
      className="menu-bar"
      aria-label="主菜单"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null))
          setOpen(null);
      }}
    >
      {menus.map((menu, index) => (
        <div className="menu-group" data-menu={index} key={menu.label}>
          <button
            ref={(element) => {
              buttons.current[index] = element;
            }}
            className={"menu-trigger" + (open === index ? " active" : "")}
            aria-haspopup="menu"
            aria-expanded={open === index}
            onClick={() => setOpen(open === index ? null : index)}
            onKeyDown={(event) => {
              if (
                event.key === "ArrowDown" ||
                event.key === "ArrowUp" ||
                event.key === "Enter" ||
                event.key === " "
              ) {
                event.preventDefault();
                setOpen(index);
                requestAnimationFrame(() =>
                  focusItem(
                    index,
                    1,
                    event.key === "ArrowUp" ? "last" : "first",
                  ),
                );
              } else if (event.key === "ArrowRight") {
                event.preventDefault();
                buttons.current[(index + 1) % menus.length]?.focus();
              } else if (event.key === "ArrowLeft") {
                event.preventDefault();
                buttons.current[
                  (index - 1 + menus.length) % menus.length
                ]?.focus();
              }
            }}
          >
            {menu.label}
            <ChevronDown size={12} />
          </button>
          {open === index && (
            <div className="menu-popup" role="menu" aria-label={menu.label}>
              {menu.items.map((item) => (
                <button
                  className={"menu-item" + (item.danger ? " danger" : "")}
                  key={item.label}
                  role="menuitem"
                  disabled={item.disabled}
                  title={item.disabled ? item.reason : undefined}
                  onClick={() => {
                    setOpen(null);
                    item.action();
                    buttons.current[index]?.focus();
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                      event.preventDefault();
                      focusItem(index, event.key === "ArrowDown" ? 1 : -1);
                    } else if (
                      event.key === "ArrowLeft" ||
                      event.key === "ArrowRight"
                    ) {
                      event.preventDefault();
                      const next =
                        (index +
                          (event.key === "ArrowRight" ? 1 : -1) +
                          menus.length) %
                        menus.length;
                      setOpen(next);
                      requestAnimationFrame(() => focusItem(next, 1, "first"));
                    } else if (event.key === "Home" || event.key === "End") {
                      event.preventDefault();
                      focusItem(
                        index,
                        1,
                        event.key === "Home" ? "first" : "last",
                      );
                    }
                  }}
                >
                  {item.label}
                  {item.disabled && (
                    <span className="menu-reason">{item.reason}</span>
                  )}
                </button>
              ))}
            </div>
          )}
        </div>
      ))}
    </nav>
  );
}

export function PanelRail({
  side,
  items,
  active,
  onSelect,
}: {
  side: "left" | "right";
  items: { id: string; label: string; icon: ReactNode }[];
  active: string | null;
  onSelect: (id: string) => void;
}) {
  return (
    <nav
      className={"panel-rail rail-" + side}
      aria-label={side === "left" ? "左侧面板" : "右侧面板"}
    >
      {items.map((item) => (
        <button
          key={item.id}
          className={active === item.id ? "active" : ""}
          title={item.label}
          aria-label={item.label}
          aria-pressed={active === item.id}
          onClick={() => onSelect(item.id)}
        >
          {item.icon}
          <span>{item.label}</span>
        </button>
      ))}
    </nav>
  );
}

export function DockPanel({
  side,
  title,
  width,
  onClose,
  onResize,
  children,
}: {
  side: "left" | "right";
  title: string;
  width: number;
  onClose: () => void;
  onResize: (width: number) => void;
  children: ReactNode;
}) {
  const resizeCleanup = useRef<(() => void) | null>(null);
  useEffect(() => () => resizeCleanup.current?.(), []);

  const startResize = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    event.preventDefault();
    resizeCleanup.current?.();
    const pointerId = event.pointerId;
    const startX = event.clientX;
    const startWidth = width;
    const move = (next: PointerEvent) => {
      if (next.pointerId !== pointerId) return;
      onResize(
        Math.min(
          420,
          Math.max(
            220,
            startWidth +
              (side === "left" ? next.clientX - startX : startX - next.clientX),
          ),
        ),
      );
    };
    const stop = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", stop);
      window.removeEventListener("pointercancel", stop);
      window.removeEventListener("blur", stop);
      document.body.classList.remove("resizing-dock");
      resizeCleanup.current = null;
    };
    resizeCleanup.current = stop;
    document.body.classList.add("resizing-dock");
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", stop);
    window.addEventListener("pointercancel", stop);
    window.addEventListener("blur", stop);
  };

  return (
    <aside
      className={"dock-panel dock-" + side + " corner-frame"}
      style={{ "--dock-width": width + "px" } as CSSProperties}
      aria-label={title}
    >
      <span className="frame-corner top-left" aria-hidden="true" />
      <span className="frame-corner top-right" aria-hidden="true" />
      <span className="frame-corner bottom-left" aria-hidden="true" />
      <span className="frame-corner bottom-right" aria-hidden="true" />
      <div className="dock-heading">
        <strong>{title}</strong>
        <button
          className="icon-button"
          aria-label={"关闭" + title}
          title="关闭面板"
          onClick={onClose}
        >
          <X size={16} />
        </button>
      </div>
      <div className="dock-content">{children}</div>
      <div
        className="resize-handle"
        role="separator"
        tabIndex={0}
        aria-orientation="vertical"
        aria-label={"调整" + title + "宽度"}
        aria-valuemin={220}
        aria-valuemax={420}
        aria-valuenow={width}
        onPointerDown={startResize}
        onKeyDown={(event) => {
          const direction = side === "left" ? 1 : -1;
          if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
            event.preventDefault();
            onResize(
              Math.min(
                420,
                Math.max(
                  220,
                  width + (event.key === "ArrowRight" ? 10 : -10) * direction,
                ),
              ),
            );
          } else if (event.key === "Home" || event.key === "End") {
            event.preventDefault();
            onResize(event.key === "Home" ? 220 : 420);
          }
        }}
      />
    </aside>
  );
}

export function StatusBar({
  coordinateRef,
  zoomRef,
  selection,
  service,
  onReconnect,
}: {
  coordinateRef: React.RefObject<HTMLSpanElement | null>;
  zoomRef: React.RefObject<HTMLSpanElement | null>;
  selection: string;
  service: string;
  onReconnect: () => void;
}) {
  return (
    <footer className="status-bar">
      <span>
        坐标 <b ref={coordinateRef}>—</b>
      </span>
      <span>
        显示 CRS <b>EPSG:3857</b>
      </span>
      <span>
        缩放 <b ref={zoomRef}>10.5</b>
      </span>
      <span className="status-selection">
        选中 <b>{selection}</b>
      </span>
      <button
        className={"status-service " + service}
        onClick={onReconnect}
        title="点击重新连接服务"
      >
        服务{" "}
        {service === "online"
          ? "已连接"
          : service === "checking"
            ? "连接中"
            : "未连接"}
      </button>
    </footer>
  );
}
