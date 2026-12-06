import {useRef, useState} from 'react';
import {api, type Task} from './api.ts';

export type TaskInput = {
  tool_id: string;
  implementation_id?: string;
  input: unknown;
  output_name: string;
  publish_layer?: boolean;
};

export function useTaskSubmission(projectId: string, onAccepted: (task: Task) => void) {
  const attempt = useRef<{body: string; key: string} | null>(null);
  const busyRef = useRef(false);
  const accepted = useRef(false);
  const [busy, setBusy] = useState(false);
  const [receipt, setReceipt] = useState<{task: Task; name: string} | null>(null);
  const [failure, setFailure] = useState<{body: string; message: string} | null>(null);

  async function run(payload: TaskInput) {
    if (busyRef.current || accepted.current) return;
    const body = JSON.stringify(payload);
    if (attempt.current?.body !== body) attempt.current = {body, key: crypto.randomUUID()};
    const key = attempt.current.key;
    busyRef.current = true;
    setBusy(true);
    setFailure(null);
    let task: Task;
    try {
      task = await api<Task>('POST', '/v1/projects/' + projectId + '/tasks', {...JSON.parse(body), request_key:key}, undefined, 30_000);
    } catch (error) {
      setFailure({body, message: error instanceof Error ? error.message : '未收到提交回执'});
      return;
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
    accepted.current = true;
    setReceipt({task, name: payload.output_name});
    onAccepted(task);
  }

  function runAgain() {
    attempt.current = null;
    accepted.current = false;
    setReceipt(null);
    setFailure(null);
  }
  return {run, runAgain, busy, receipt, failure};
}
