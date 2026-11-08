const statuses={pending:'待执行',queued:'排队',running:'执行中',cancelling:'正在取消',cancelled:'已取消',succeeded:'完成',failed:'失败',skipped:'已跳过'};
const waiting={dependencies:'等待上游步骤',capacity:'等待执行名额',browser:'等待浏览器执行确认',service:'等待 GIS 服务执行'};
export function stepStatus(step){return waiting[step.waiting_reason]||statuses[step.status]||step.status;}
