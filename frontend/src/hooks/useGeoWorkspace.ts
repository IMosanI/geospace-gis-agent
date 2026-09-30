import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import {
  DEFAULT_QUERY,
  exportPayload,
  queryInput,
  validateUpload,
  type QueryForm,
} from "../lib/workflow";
import type {
  Artifact,
  DatasetDescriptor,
  FeatureCollection,
  LogEntry,
  Position,
  Run,
  Tool,
  ToolDecision,
} from "../types";

export function useGeoWorkspace() {
  const runRevision = useRef(0),
    decisionRevision = useRef(0),
    dataRevision = useRef(0),
    catalogRevision = useRef(0),
    serviceRevision = useRef(0),
    logId = useRef(0);
  const [point, setPoint] = useState<Position | null>(null);
  const [distance, setDistanceState] = useState("1");
  const [unit, setUnitState] = useState<"km" | "m">("km");
  const [prompt, setPromptState] = useState("");
  const [toolId, setToolIdState] = useState("vector.buffer");
  const [query, setQueryState] = useState<QueryForm>(DEFAULT_QUERY);
  const [tools, setTools] = useState<Tool[]>([]);
  const [service, setService] = useState<"checking" | "online" | "offline">(
    "checking",
  );
  const [jevConfigured, setJevConfigured] = useState(false);
  const [decision, setDecision] = useState<ToolDecision | null>(null);
  const [decisionBusy, setDecisionBusy] = useState(false),
    [decisionError, setDecisionError] = useState("");
  const [run, setRun] = useState<Run | null>(null),
    [artifact, setArtifact] = useState<Artifact | null>(null);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [datasets, setDatasets] = useState<DatasetDescriptor[]>([]),
    [dataset, setDataset] = useState<DatasetDescriptor | null>(null);
  const [datasetId, setDatasetId] = useState(""),
    [inputData, setInputData] = useState<FeatureCollection | null>(null);
  const [dataBusy, setDataBusy] = useState(false),
    [dataError, setDataError] = useState("");
  const [attributeView, setAttributeView] = useState<"input" | "result">(
    "input",
  );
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
    runRevision.current++;
    setRun(null);
    setArtifact(null);
    setError("");
    setBusy(false);
  }, []);
  const clearDecision = useCallback(() => {
    decisionRevision.current++;
    setDecision(null);
    setDecisionError("");
    setDecisionBusy(false);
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
      clearDecision();
      clearResult();
    },
    [clearDecision, clearResult],
  );
  const setToolId = useCallback(
    (next: string) => {
      setToolIdState(next);
      clearDecision();
      clearResult();
    },
    [clearDecision, clearResult],
  );
  const setQuery = useCallback(
    (patch: Partial<QueryForm>) => {
      setQueryState((previous) => ({ ...previous, ...patch }));
      clearResult();
    },
    [clearResult],
  );
  const clearArtifact = useCallback(() => {
    clearResult();
    addLog("已清除分析成果");
  }, [clearResult, addLog]);
  const refreshCatalog = useCallback(async () => {
    const revision = ++catalogRevision.current;
    try {
      const result = await api.datasets();
      if (revision === catalogRevision.current) {
        setDatasets(result.datasets);
        setDataError("");
      }
    } catch (cause) {
      if (revision === catalogRevision.current)
        setDataError(cause instanceof Error ? cause.message : "目录读取失败");
    }
  }, []);
  const selectDataset = useCallback(
    async (id: string) => {
      const revision = ++dataRevision.current;
      clearResult();
      clearDecision();
      setDatasetId(id);
      setDataset(null);
      setInputData(null);
      setQueryState(DEFAULT_QUERY);
      setDataError("");
      setDataBusy(!!id);
      setAttributeView("input");
      if (!id) return;
      try {
        const [description, features] = await Promise.all([
          api.dataset(id),
          api.features(id),
        ]);
        if (revision !== dataRevision.current) return;
        setDataset(description);
        setInputData(features);
        addLog(
          "已加载数据：" +
            description.name +
            " · " +
            description.feature_count +
            " 条",
          "success",
        );
      } catch (cause) {
        if (revision !== dataRevision.current) return;
        setDataError(cause instanceof Error ? cause.message : "数据加载失败");
      } finally {
        if (revision === dataRevision.current) setDataBusy(false);
      }
    },
    [clearResult, clearDecision, addLog],
  );
  const importData = useCallback(
    async (name: string, text: string, bytes: number, revision: number) => {
      const features = validateUpload(text, bytes);
      if (revision !== dataRevision.current) return;
      const description = await api.upload(name, features);
      setDatasets((previous) => [
        description,
        ...previous.filter((item) => item.id !== description.id),
      ]);
      // Uploads remain in the server catalog even when the user's selection has changed.
      void refreshCatalog();
      if (revision !== dataRevision.current) return;
      setDatasetId(description.id);
      setDataset(description);
      setInputData(features);
      setQueryState(DEFAULT_QUERY);
      setAttributeView("input");
      addLog(
        "导入成功：" +
          description.name +
          " · " +
          description.feature_count +
          " 条",
        "success",
      );
    },
    [refreshCatalog, addLog],
  );
  const startImport = useCallback(() => {
    const revision = ++dataRevision.current;
    clearResult();
    clearDecision();
    setDataBusy(true);
    setDataError("");
    return revision;
  }, [clearResult, clearDecision]);
  const uploadFile = useCallback(
    async (file: File) => {
      const revision = startImport();
      try {
        if (file.size > 5 * 1024 * 1024)
          throw new Error("文件超过 5 MiB 上传限制。");
        await importData(file.name, await file.text(), file.size, revision);
      } catch (cause) {
        if (revision === dataRevision.current) {
          const message = cause instanceof Error ? cause.message : "导入失败";
          setDataError(message);
          addLog("导入失败：" + message, "error");
        }
      } finally {
        if (revision === dataRevision.current) setDataBusy(false);
      }
    },
    [startImport, importData, addLog],
  );
  const loadSample = useCallback(async () => {
    const revision = startImport();
    try {
      const response = await fetch("/examples/demo-facilities.geojson");
      if (!response.ok) throw new Error("合成样例加载失败");
      const text = await response.text();
      await importData(
        "合成设施样例（非真实研究数据）",
        text,
        new Blob([text]).size,
        revision,
      );
    } catch (cause) {
      if (revision === dataRevision.current)
        setDataError(cause instanceof Error ? cause.message : "样例加载失败");
    } finally {
      if (revision === dataRevision.current) setDataBusy(false);
    }
  }, [startImport, importData]);
  const reset = useCallback(() => {
    clearResult();
    clearDecision();
    dataRevision.current++;
    setDataBusy(false);
    setPoint(null);
    setDistanceState("1");
    setUnitState("km");
    setPromptState("");
    setToolIdState("vector.buffer");
    setQueryState(DEFAULT_QUERY);
    setDatasetId("");
    setDataset(null);
    setInputData(null);
    setDataError("");
    setLogs([]);
  }, [clearResult, clearDecision]);
  const refreshService = useCallback(async () => {
    const revision = ++serviceRevision.current;
    setService("checking");
    try {
      await api.health();
      const response = await api.tools();
      const status = await api.decisionStatus().catch(() => null);
      if (revision !== serviceRevision.current) return;
      setTools(response.tools || []);
      setJevConfigured(status?.configured ?? false);
      setService("online");
      void refreshCatalog();
    } catch {
      if (revision !== serviceRevision.current) return;
      setService("offline");
      setTools([]);
      setJevConfigured(false);
    }
  }, [refreshCatalog]);
  useEffect(() => {
    void refreshService();
    return () => {
      serviceRevision.current++;
      runRevision.current++;
      decisionRevision.current++;
      dataRevision.current++;
      catalogRevision.current++;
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
    addLog("已提交 Jev 工具识别" + (dataset ? "（含选定数据元信息）" : ""));
    try {
      const result = await api.decide(goal, dataset?.id);
      if (revision !== decisionRevision.current) return;
      setDecision(result);
      if (tools.some((tool) => tool.id === result.choice)) {
        setToolIdState(result.choice);
        clearResult();
      }
      addLog(
        "Jev 返回：" + result.choice,
        result.choice === "unsupported" ? undefined : "success",
      );
    } catch (cause) {
      if (revision !== decisionRevision.current) return;
      const message = cause instanceof Error ? cause.message : "Jev 识别失败";
      setDecisionError(message);
      addLog("Jev 识别失败：" + message, "error");
    } finally {
      if (revision === decisionRevision.current) setDecisionBusy(false);
    }
  }, [prompt, dataset, tools, clearResult, addLog]);
  const execute = useCallback(
    async (onSuccess: (result: Artifact) => void) => {
      let input: Record<string, unknown>;
      try {
        if (service !== "online") throw new Error("服务未连接，请重试连接。");
        if (!tools.some((tool) => tool.id === toolId))
          throw new Error("服务未注册当前工具。");
        if (toolId === "vector.buffer") {
          if (!point) throw new Error("请先在地图上选择中心点。");
          const numeric = Number(distance);
          if (!Number.isFinite(numeric) || numeric <= 0)
            throw new Error("缓冲距离须大于 0。");
          input = {
            geometry: { type: "Point", coordinates: point },
            distance: numeric,
            unit,
          };
        } else {
          if (!dataset || dataBusy) throw new Error("请先选择并加载数据。");
          input =
            toolId === "data.describe"
              ? { dataset_id: dataset.id }
              : queryInput(dataset.id, query);
        }
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "参数错误");
        return;
      }
      const revision = ++runRevision.current;
      setBusy(true);
      setError("");
      setArtifact(null);
      setRun(null);
      addLog("已提交任务：" + toolId);
      try {
        const created = await api.createRun(toolId, input, prompt);
        if (revision !== runRevision.current) return;
        setRun(created);
        let completed = created;
        for (
          let attempt = 0;
          !["succeeded", "failed"].includes(completed.status) && attempt < 30;
          attempt++
        ) {
          await new Promise((resolve) => window.setTimeout(resolve, 800));
          if (revision !== runRevision.current) return;
          completed = await api.run(created.id);
          if (revision !== runRevision.current) return;
          setRun(completed);
        }
        if (completed.status !== "succeeded" || !completed.artifact_id)
          throw new Error(completed.error || "任务尚未完成。");
        const result = await api.artifact(completed.artifact_id);
        if (revision !== runRevision.current) return;
        if (
          (toolId === "vector.buffer" &&
            (result.type !== "Feature" ||
              result.geometry?.type !== "Polygon")) ||
          (toolId === "vector.query" && result.type !== "FeatureCollection") ||
          (toolId === "data.describe" && result.type !== "DatasetSummary")
        )
          throw new Error("服务返回的成果类型与工具不一致。");
        setArtifact(result);
        setAttributeView("result");
        addLog(
          "分析成功 · " +
            completed.id +
            (result.type === "FeatureCollection"
              ? " · 命中 " + result.features.length + " 条"
              : ""),
          "success",
        );
        onSuccess(result);
      } catch (cause) {
        if (revision !== runRevision.current) return;
        const message = cause instanceof Error ? cause.message : "分析失败";
        setError(message);
        addLog("分析失败：" + message, "error");
      } finally {
        if (revision === runRevision.current) setBusy(false);
      }
    },
    [
      point,
      distance,
      unit,
      prompt,
      service,
      tools,
      toolId,
      dataset,
      dataBusy,
      query,
      addLog,
    ],
  );
  const download = useCallback(() => {
    if (!artifact) return;
    const json = artifact.type === "DatasetSummary";
    exportPayload(
      artifact,
      (json ? "summary-" : "result-") + (run?.id || "result"),
      json,
    );
    addLog("已导出完整成果 · " + (run?.id || "result"), "success");
  }, [artifact, run, addLog]);
  const downloadInput = useCallback(() => {
    if (inputData) {
      exportPayload(inputData, "dataset-" + datasetId);
      addLog("已导出完整源数据", "success");
    }
  }, [inputData, datasetId, addLog]);
  return {
    point,
    distance,
    unit,
    prompt,
    toolId,
    query,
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
    datasets,
    dataset,
    datasetId,
    inputData,
    dataBusy,
    dataError,
    attributeView,
    setAttributeView,
    selectPoint,
    setDistance,
    setUnit,
    setPrompt,
    setToolId,
    setQuery,
    selectDataset,
    uploadFile,
    loadSample,
    refreshCatalog,
    clearArtifact,
    reset,
    refreshService,
    identify,
    execute,
    download,
    downloadInput,
    addLog,
  };
}
