import { exportArtifact } from "../lib/exportArtifact";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import {
  DEFAULT_WORKFLOW,
  buildWorkflow,
  expectedArtifact,
  polygonMask,
  resultGate,
  type WorkflowForm,
  type QueryForm,
  exportPayload,
  validateUpload,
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
  WorkflowRecord,
  WorkflowStep,
} from "../types";

export function useGeoWorkspace() {
  const resultRevision = useRef(resultGate()),
    historyRevision = useRef(0),
    decisionRevision = useRef(0),
    dataRevision = useRef(0),
    catalogRevision = useRef(0),
    serviceRevision = useRef(0),
    logId = useRef(0);
  const [point, setPoint] = useState<Position | null>(null);
  const [prompt, setPromptState] = useState("");
  const [maskId, setMaskIdState] = useState("");
  const [decisionRasterId,setDecisionRasterState]=useState("");
  const setDecisionRasterId=(id:string)=>{setDecisionRasterState(id);clearDecision()};
  const [decisionSourceId, setDecisionSourceState] = useState("");
  const workflowRevision = useRef(0);
  const [workflowForm, setWorkflowFormState] = useState<WorkflowForm>(DEFAULT_WORKFLOW);
  const [workflow, setWorkflow] = useState<WorkflowRecord | null>(null);
  const [workflowBusy, setWorkflowBusy] = useState(false);
  const [workflowError, setWorkflowError] = useState("");
  const [workflows, setWorkflows] = useState<WorkflowRecord[]>([]);
  const [historyBusy, setHistoryBusy] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [selectedStep, setSelectedStep] = useState("");
  const [stepBusy, setStepBusy] = useState(false);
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
    resultRevision.current.next();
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
      clearDecision();
      addLog(
        next
          ? "已选择中心点 " + next[1].toFixed(5) + ", " + next[0].toFixed(5)
          : "已清除中心点",
      );
    },
    [clearDecision, addLog],
  );
  const setPrompt = useCallback((next: string) => {
    setPromptState(next); clearDecision();
  }, [clearDecision]);
  const setMaskId = useCallback((id: string) => {
    setMaskIdState(id); clearDecision();
  }, [clearDecision]);
  const setDecisionSourceId = useCallback((id: string) => {
    setDecisionSourceState(id); clearDecision();
  }, [clearDecision]);
  const markViewChange = useCallback(() => { resultRevision.current.next(); setStepBusy(false); }, []);
  const publishResult = useCallback((nextRun: Run, nextArtifact: Artifact) => {
    resultRevision.current.next();
    setRun(nextRun); setArtifact(nextArtifact); setAttributeView("result");
  }, []);
  const setWorkflowForm = useCallback((patch: Partial<WorkflowForm>) => {
    setWorkflowFormState(previous => ({ ...previous, ...patch }));
    markViewChange(); clearDecision();
  }, [markViewChange, clearDecision]);
  const setWorkflowQuery = useCallback((side: "source" | "target", patch: Partial<QueryForm>) => {
    setWorkflowFormState(previous => {
      const key = side === "source" ? "sourceQuery" : "targetQuery";
      return { ...previous, [key]: { ...previous[key], ...patch } };
    });
    markViewChange(); clearDecision();
  }, [markViewChange, clearDecision]);
  const useWorkflowSample = useCallback(() => {
    setWorkflowFormState({ ...DEFAULT_WORKFLOW, sourceId: datasetId, targetId: datasetId });
    markViewChange(); clearDecision();
  }, [datasetId, markViewChange, clearDecision]);
  const refreshWorkflows = useCallback(async () => {
    const revision = ++historyRevision.current;
    setHistoryBusy(true); setHistoryError("");
    try {
      const result = await api.workflows();
      if (revision === historyRevision.current) setWorkflows(result.workflows);
    } catch (cause) {
      if (revision === historyRevision.current) setHistoryError(cause instanceof Error ? cause.message : "保存记录读取失败");
    } finally {
      if (revision === historyRevision.current) setHistoryBusy(false);
    }
  }, []);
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
      resultRevision.current.next();
      clearDecision();
      setDatasetId(id);
      setDataset(null);
      setInputData(null);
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
  // Share the existing view gate with online imports; dataset selection also owns its revision.
  const captureSnapshotView = useCallback(() => {
    const view = resultRevision.current.next(), data = dataRevision.current;
    return () => resultRevision.current.current(view) && data === dataRevision.current;
  }, []);
  const acceptSnapshot = useCallback(async (description: DatasetDescriptor, current: () => boolean) => {
    setDatasets(previous => [description, ...previous.filter(item => item.id !== description.id)]);
    void refreshCatalog();
    addLog("在线快照已保存：" + description.name + " · " + description.feature_count + " 条", "success");
    if (!current()) return false;
    // Load everything before adopting the view, so a navigation during features fetch is respected.
    const features = await api.features(description.id);
    if (!current()) return false;
    dataRevision.current++;
    clearResult(); clearDecision();
    setDatasetId(description.id); setDataset(description); setInputData(features);
    setDataBusy(false); setDataError(""); setAttributeView("input");
    return true;
  }, [refreshCatalog, addLog, clearResult, clearDecision]);
  const startImport = useCallback(() => {
    const revision = ++dataRevision.current;
    resultRevision.current.next();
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
    setPromptState(""); setMaskIdState(""); setDecisionSourceState(""); setDecisionRasterState("");
    workflowRevision.current++; setWorkflow(null); setWorkflowBusy(false); setWorkflowError(""); setSelectedStep(""); setStepBusy(false);
    setWorkflowFormState(DEFAULT_WORKFLOW);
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
      void refreshWorkflows();
    } catch {
      if (revision !== serviceRevision.current) return;
      setService("offline");
      setTools([]);
      setJevConfigured(false);
    }
  }, [refreshCatalog, refreshWorkflows]);
  useEffect(() => {
    void refreshService();
    return () => {
      serviceRevision.current++;
      resultRevision.current.next();
      decisionRevision.current++;
      dataRevision.current++;
      catalogRevision.current++;
      historyRevision.current++;
      workflowRevision.current++;
    };
  }, [refreshService]);
  const identify = useCallback(async (onChosen?: (id: string) => void) => {
    const goal = prompt.trim();
    if (!goal) {
      setDecisionError("请先输入任务描述。");
      return;
    }
    const revision = ++decisionRevision.current;
    setDecision(null);
    setDecisionError("");
    setDecisionBusy(true);
    const source = datasets.find(item => item.id === decisionSourceId);
    addLog("已提交 Jev 工具识别" + (source ? "（含选定数据元信息）" : ""));
    try {
      const mask = datasets.find(item => item.id === maskId);
      const result = await api.decide(goal, source?.id, polygonMask(mask) && source ? maskId : undefined,decisionRasterId||undefined);
      if (revision !== decisionRevision.current) return;
      setDecision(result);
      if (tools.some((tool) => tool.id === result.choice)) {
        onChosen?.(result.choice);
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
  }, [prompt, decisionSourceId, decisionRasterId, datasets, maskId, tools, addLog]);
  const loadWorkflowStep = useCallback(async (record: WorkflowRecord, step: WorkflowStep, onSuccess: (result: Artifact) => void, preserveRequest = false) => {
    if (!preserveRequest) {workflowRevision.current++; setWorkflowBusy(false);}
    clearDecision();
    const revision = resultRevision.current.next();
    setStepBusy(true);
    setWorkflow(record); setSelectedStep(step.id);
    setWorkflowError("");
    if (!step.artifact_id || !step.run_id || step.status !== "succeeded") {
      setStepBusy(false); return;
    }
    try {
      const [actualRun, result] = await Promise.all([api.run(step.run_id), api.artifact(step.artifact_id)]);
      if (!resultRevision.current.current(revision)) return;
      const dataMode = record.graph.nodes.find(node => node.id === step.id)?.input.source ? "dataset" : "point";
      if (!expectedArtifact(step.tool_id, result, dataMode))
        throw new Error("服务返回的步骤产物类型与工具不一致。");
      setRun(actualRun); setArtifact(result); setAttributeView("result");
      addLog("查看流程步骤：" + step.id + " · " + step.artifact_id);
      onSuccess(result);
    } catch (cause) {
      if (resultRevision.current.current(revision)) setWorkflowError(cause instanceof Error ? cause.message : "步骤产物读取失败");
    } finally {
      if (resultRevision.current.current(revision)) setStepBusy(false);
    }
  }, [addLog, clearDecision]);
  const executeWorkflow = useCallback(async (onSuccess: (result: Artifact) => void) => {
    let graph;
    try {
      if (service !== "online") throw new Error("服务未连接，请重试连接。");
      graph = buildWorkflow(workflowForm);
      for (const node of graph.nodes) if (!tools.some(tool => tool.id === node.tool_id)) throw new Error("服务未注册工具：" + node.tool_id);
      if (!datasets.some(item => item.id === workflowForm.sourceId) || !datasets.some(item => item.id === workflowForm.targetId))
        throw new Error("所选流程数据已不在目录中，请刷新并重选。");
    } catch (cause) {
      setWorkflowError(cause instanceof Error ? cause.message : "流程参数错误"); return;
    }
    clearResult(); clearDecision();
    const viewRevision = resultRevision.current.next();
    const revision = ++workflowRevision.current;
    setWorkflowBusy(true); setWorkflowError(""); setSelectedStep("");
    addLog("已提交四步流程（同步请求）");
    try {
      const record = await api.createWorkflow(graph);
      // Saving history is independent of which form or result is currently selected.
      if (revision !== workflowRevision.current) return;
      void refreshWorkflows();
      setWorkflow(record);
      addLog("流程 " + record.id + " · " + record.status, record.status === "succeeded" ? "success" : "error");
      if (record.status === "failed") { setWorkflowError(record.error || "流程失败；请检查各步状态。"); return; }
      const final = record.nodes.find(step => !!step.artifact_id && step.artifact_id === record.final_artifact_id);
      if (final && resultRevision.current.current(viewRevision)) await loadWorkflowStep(record, final, onSuccess, true);
    } catch (cause) {
      if (revision === workflowRevision.current) setWorkflowError(cause instanceof Error ? cause.message : "流程请求失败");
    } finally {
      if (revision === workflowRevision.current) setWorkflowBusy(false);
    }
  }, [workflowForm, service, tools, datasets, clearResult, clearDecision, addLog, refreshWorkflows, loadWorkflowStep]);
  const selectWorkflow = useCallback(async (id: string, onSuccess: (result: Artifact) => void) => {
    markViewChange(); clearDecision();
    const revision = ++workflowRevision.current;
    if (!id) {setWorkflowBusy(false); setWorkflow(null); setSelectedStep(""); return;}
    const view = resultRevision.current.next();
    setWorkflowBusy(true); setWorkflowError(""); setSelectedStep("");
    try {
      const record = await api.workflow(id);
      if (revision !== workflowRevision.current) return;
      setWorkflow(record);
      const final = record.nodes.find(step => step.artifact_id === record.final_artifact_id && step.artifact_id);
      if (final && resultRevision.current.current(view)) await loadWorkflowStep(record, final, onSuccess, true);
    } catch (cause) {
      if (revision === workflowRevision.current) setWorkflowError(cause instanceof Error ? cause.message : "保存流程读取失败");
    } finally {
      if (revision === workflowRevision.current) setWorkflowBusy(false);
    }
  }, [markViewChange, clearDecision, loadWorkflowStep]);
  const download = useCallback(() => {
    if (!artifact) return;
    const json = artifact.type === "DatasetSummary";
    exportArtifact(artifact, (json ? 'summary-' : 'result-')+(run?.id||'result'));
    addLog("已导出完整成果 · " + (run?.id || "result"), "success");
  }, [artifact, run, addLog]);
  const downloadInput = useCallback(() => {
    if (inputData) {
      exportPayload(inputData, "dataset-" + datasetId);
      addLog("已导出完整源数据", "success");
    }
  }, [inputData, datasetId, addLog]);
  return {
    decisionRasterId,setDecisionRasterId,
    captureSnapshotView, acceptSnapshot,
    maskId, setMaskId, decisionSourceId, setDecisionSourceId, clearDecision, markViewChange, publishResult,
    workflowForm, setWorkflowForm, setWorkflowQuery, useWorkflowSample,
    workflow, workflowBusy, workflowError, workflows, historyBusy, historyError,
    selectedStep, stepBusy, refreshWorkflows, executeWorkflow, selectWorkflow, loadWorkflowStep,
    point,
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
    datasets,
    dataset,
    datasetId,
    inputData,
    dataBusy,
    dataError,
    attributeView,
    setAttributeView,
    selectPoint,
    setPrompt,
    selectDataset,
    uploadFile,
    loadSample,
    refreshCatalog,
    clearArtifact,
    reset,
    refreshService,
    identify,
    download,
    downloadInput,
    addLog,
  };
}
