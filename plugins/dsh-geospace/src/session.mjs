// Uses only the public Session Controller contract; no private conversation imports.
export async function submitGisPrompt(ctx, { savedId, cwd, text, signal, remember, bind, navigate = false }) {
  signal?.throwIfAborted();
  await ctx.sessions.refresh();
  const catalog = ctx.sessions.list.getSnapshot();
  const id = savedId && catalog.ids.includes(savedId) ? savedId : await ctx.sessions.create({ cwd });
  remember(id);
  await ctx.sessions.using(id, { source: 'controllerOperation', signal }, async reference => {
    await bind(id);
    const session = reference.binding.session;
    const submission = session.beginSubmission({ mode: 'queue', text, attachments: [] });
    try {
      const receipt = await session.prompt([{ type: 'text', text }], 'queue', signal, submission.requestId);
      if (!receipt.ok) throw new Error(receipt.error.message || '主模型尚未配置或会话提交失败');
    } catch (error) {
      submission.abandon();
      throw error;
    }
    // Navigation is an explicit caller choice; workbench submission stays in place.
    if(navigate)ctx.uiWorkspace.openSession(id);
  });
  return id;
}
