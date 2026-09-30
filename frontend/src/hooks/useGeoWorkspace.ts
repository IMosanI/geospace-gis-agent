import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import type {
  BufferFeature,
  LogEntry,
  Position,
  Run,
  Tool,
  ToolDecision,
} from "../types";

export function useGeoWorkspace() {
  const runRevision = useRef(0);
  const decisionRevision = useRef(0);
  const logId = useRef(0);
  const serviceRevision = useRef(0);
  const [point, setPoint] = useState<Position | null>(null);
  const [distance, setDistanceState] = useState("1");
  const [unit, setUnitState] = useState<"km" | "m">("km");
  const [prompt, setPromptState] = useState("");
  const [tools, setTools] = useState<Tool[]>([]);
  const [service, setService] = useState<"checking" | "online" | "offline">(
    "checking",
  );
  const [jevConfigured, setJevConfigured] = useState(false);
  const [decision, setDecision] = useState<ToolDecision | null>(null);
  const [decisionBusy, setDecisionBusy] = useState(false);
  const [decisionError, setDecisionError] = useState("");
  const [run, setRun] = useState<Run | null>(null);
  const [artifact, setArtifact] = useState<BufferFeature | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const addLog = useCallback((message: string, tone?: LogEntry["tone"]) => {
    const entry = {
      id: ++logId.current,
      time: new Date().toLocaleTimeString("zh-HK", { hour12: false }),
      message,
      tone,
    };
    setLogs((previous) => [entry, ...previous].slice(0, 80));
  }, []);
  const clearResult = useCallback(() => {
    runRevision.current += 1;
    setRun(null);
    setArtifact(null);
    setError("");
    setBusy(false);
  }, []);
  const selectPoint = useCallback(
    (next: Position | null) => {
      setPoint(next);
      clearResult();
      addLog(
        next
          ? "已选择中心点 " + next[1].toFixed(5) + ", " + next[0].toFixed(5)
          : "已清除中心点",
      );
    },
    [clearResult, addLog],
  );
  const setDistance = useCallback(
    (next: string) => {
      setDistanceState(next);
      clearResult();
    },
    [clearResult],
  );
  const setUnit = useCallback(
    (next: "km" | "m") => {
      setUnitState(next);
      clearResult();
    },
    [clearResult],
  );
  const setPrompt = useCallback(
    (next: string) => {
      setPromptState(next);
      decisionRevision.current += 1;
      setDecision(null);
      setDecisionError("");
      setDecisionBusy(false);
      clearResult();
    },
    [clearResult],
  );
  const clearArtifact = useCallback(() => {
    clearResult();
    addLog("已清除分析成果");
  }, [clearResult, addLog]);
  const reset = useCallback(() => {
    runRevision.current += 1;
    decisionRevision.current += 1;
    setPoint(null);
    setDistanceState("1");
    setUnitState("km");
    setPromptState("");
    setRun(null);
    setArtifact(null);
    setDecision(null);
    setDecisionError("");
    setError("");
    setBusy(false);
    setDecisionBusy(false);
    setLogs([]);
  }, []);
  const refreshService = useCallback(async () => {
    const revision = ++serviceRevision.current;
    setService("checking");
    try {
      await api.health();
      const response = await api.tools();
      const status = await api.decisionStatus().catch(() => null);
      if (serviceRevision.current !== revision) return;
      setTools(response.tools || []);
      setJevConfigured(status?.configured ?? false);
      setService("online");
    } catch {
      if (serviceRevision.current !== revision) return;
      setService("offline");
      setTools([]);
      setJevConfigured(false);
    }
  }, []);
  useEffect(() => {
    void refreshService();
    return () => {
      serviceRevision.current += 1;
      runRevision.current += 1;
      decisionRevision.current += 1;
    };
  }, [refreshService]);
  const identify = useCallback(async () => {
    const goal = prompt.trim();
    if (!goal) {
      setDecisionError("请先输入任务描述。");
      return;
    }
    const revision = ++decisionRevision.current;
    setDecision(null);
    setDecisionError("");
    setDecisionBusy(true);
    addLog("已提交 Jev 工具识别");
    try {
      const result = await api.decide(goal);
      if (decisionRevision.current !== revision) return;
      setDecision(result);
      addLog(
        "Jev 返回：" + result.choice,
        result.choice === "unsupported" ? undefined : "success",
      );
    } catch (cause) {
      if (decisionRevision.current !== revision) return;
      const message = cause instanceof Error ? cause.message : "Jev 识别失败";
      setDecisionError(message);
      addLog("Jev 识别失败：" + message, "error");
    } finally {
      if (decisionRevision.current === revision) setDecisionBusy(false);
    }
  }, [prompt, addLog]);
  const execute = useCallback(
    async (onSuccess: (feature: BufferFeature) => void) => {
      if (!point) {
        setError("请先在地图上选择中心点。");
        return;
      }
      const numericDistance = Number(distance);
      if (!Number.isFinite(numericDistance) || numericDistance <= 0) {
        setError("缓冲距离须大于 0。");
        return;
      }
      if (service !== "online") {
        setError("服务未连接，请重试连接。");
        return;
      }
      if (!tools.some((tool) => tool.id === "vector.buffer")) {
        setError("服务未注册 vector.buffer 工具。");
        return;
      }
      const revision = ++runRevision.current;
      setBusy(true);
      setError("");
      setArtifact(null);
      setRun(null);
      addLog("提交缓冲任务：" + numericDistance + " " + unit);
      try {
        const created = await api.createRun(
          point,
          numericDistance,
          unit,
          prompt,
        );
        if (runRevision.current !== revision) return;
        setRun(created);
        let completed = created;
        if (created.status !== "succeeded" && created.status !== "failed") {
          for (let attempt = 0; attempt < 30; attempt++) {
            await new Promise((resolve) => window.setTimeout(resolve, 800));
            if (runRevision.current !== revision) return;
            completed = await api.run(created.id);
            if (runRevision.current !== revision) return;
            setRun(completed);
            if (
              completed.status === "succeeded" ||
              completed.status === "failed"
            )
              break;
          }
        }
        if (completed.status !== "succeeded" || !completed.artifact_id)
          throw new Error(completed.error || "任务尚未完成。");
        const result = await api.artifact(completed.artifact_id);
        if (runRevision.current !== revision) return;
        if (result.type !== "Feature" || result.geometry?.type !== "Polygon")
          throw new Error("成果不是有效的 Polygon 要素。");
        setArtifact(result);
        addLog("缓冲区计算成功 · " + completed.id, "success");
        onSuccess(result);
      } catch (cause) {
        if (runRevision.current !== revision) return;
        const message = cause instanceof Error ? cause.message : "分析失败";
        setError(message);
        addLog("缓冲区计算失败：" + message, "error");
      } finally {
        if (runRevision.current === revision) setBusy(false);
      }
    },
    [point, distance, unit, prompt, service, tools, addLog],
  );
  const download = useCallback(() => {
    if (!artifact) return;
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(artifact, null, 2)], {
        type: "application/geo+json",
      }),
    );
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "buffer-" + (run?.id || "result") + ".geojson";
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    addLog("已导出 GeoJSON · " + (run?.id || "result"), "success");
  }, [artifact, run, addLog]);
  return {
    point,
    distance,
    unit,
    prompt,
    tools,
    service,
    jevConfigured,
    decision,
    decisionBusy,
    decisionError,
    run,
    artifact,
    busy,
    error,
    logs,
    selectPoint,
    setDistance,
    setUnit,
    setPrompt,
    clearArtifact,
    reset,
    refreshService,
    identify,
    execute,
    download,
    addLog,
  };
}
