import React from 'react';
import type {TaskInput, useTaskSubmission} from './useTaskSubmission.ts';

export function TaskSubmissionFooter({submission, payload, disabled, onViewTask, hint, action = '运行分析'}: {
  submission: ReturnType<typeof useTaskSubmission>;
  payload: TaskInput;
  disabled?: boolean;
  onViewTask?: (id: string) => void;
  hint: string;
  action?: string;
}) {
  const {receipt, failure, busy} = submission;
  const canRetry = failure?.body === JSON.stringify(payload);
  if (receipt) return <footer className="gs-task-submission">
    <strong role="status">已提交 · {receipt.name}</strong>
    <div>
      {onViewTask && receipt.task?.id && <button className="gs-primary" onClick={() => onViewTask(receipt.task.id)}>查看任务</button>}
      <button onClick={submission.runAgain}>再次运行</button>
    </div>
  </footer>;
  return <footer className="gs-task-submission">
    {canRetry ? <span className="gs-error" role="alert">{failure.message}。重试将沿用本次提交。</span> :
      <span role={busy?'status':undefined}>{busy?'正在提交…':hint}</span>}
    <button className="gs-primary" disabled={busy || disabled || !payload.output_name.trim()} onClick={() => void submission.run(payload)}>
      {canRetry?'重试提交':action}
    </button>
  </footer>;
}
