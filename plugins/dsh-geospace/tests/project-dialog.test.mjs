import test from 'node:test';
import assert from 'node:assert/strict';
import { act, compileComponent, deferred, domHarness, React } from './helpers/react-dom.mjs';

const ProjectDialog = await compileComponent(new URL('../src/workbench/ProjectDialog.tsx', import.meta.url), 'ProjectDialog');

async function openProject(t, onCreate = async () => {}) {
  const view = await domHarness(); t.after(() => view.cleanup());
  const closed = [];
  function Harness() {
    const [open, setOpen] = React.useState(true);
    return open ? React.createElement(ProjectDialog, { onCreate, onClose: () => { closed.push(true); setOpen(false); } }) : null;
  }
  await view.render(React.createElement(Harness));
  return { ...view, closed, dialog: () => view.container.querySelector('dialog'), input: () => view.container.querySelector('input'), form: () => view.container.querySelector('form'), submitButton: () => view.container.querySelector('button[type="submit"]') };
}

test('project creation opens a native dialog with selected default name and never calls window.prompt', async t => {
  const view = await openProject(t);
  assert.ok(view.dialog() instanceof view.window.HTMLDialogElement);
  assert.equal(view.dialog().open, true);
  const header = view.dialog().querySelector(".gs-panel-header");
  assert.ok(header.classList.contains("gs-floating-header"));
  assert.equal(view.modalCalls.length, 1);
  assert.equal(view.input().value, '新建 GIS 工程');
  assert.equal(view.input().selectionStart, 0);
  assert.equal(view.input().selectionEnd, view.input().value.length);
  assert.deepEqual(view.promptCalls, []);
  await view.click([...view.container.querySelectorAll('button')].find(button => button.textContent === '取消'));
  assert.equal(view.dialog(), null);
  assert.equal(view.closed.length, 1);
});

test('valid project submission trims only surrounding whitespace and closes after acceptance', async t => {
  const submitted = [], view = await openProject(t, async name => { submitted.push(name); });
  await view.setInput(view.input(), '  香港  专题工程  ');
  const event = await view.submit(view.form());
  assert.equal(event.defaultPrevented, true);
  assert.deepEqual(submitted, ['香港  专题工程']);
  assert.equal(view.closed.length, 1);
  assert.equal(view.dialog(), null);
  assert.deepEqual(view.promptCalls, []);
});

test('whitespace-only names disable creation and forced submission makes no request', async t => {
  const submitted = [], view = await openProject(t, async name => { submitted.push(name); });
  await view.setInput(view.input(), ' \t  ');
  assert.equal(view.submitButton().disabled, true);
  await view.submit(view.form());
  assert.deepEqual(submitted, []);
  assert.equal(view.closed.length, 0);
  assert.equal(view.dialog().open, true);
});

test('failed creation keeps the dialog and entered name, displays the error and permits retry', async t => {
  const submitted = [], view = await openProject(t, async name => { submitted.push(name); if (submitted.length === 1) throw new Error('服务暂不可用'); });
  await view.setInput(view.input(), '  保留的工程名称  ');
  await view.submit(view.form());
  assert.equal(view.dialog().open, true);
  assert.equal(view.closed.length, 0);
  assert.equal(view.input().value, '  保留的工程名称  ');
  assert.equal(view.input().disabled, false);
  assert.equal(view.submitButton().disabled, false);
  assert.equal(view.container.querySelector('[role="alert"]').textContent, '服务暂不可用');
  await view.submit(view.form());
  assert.deepEqual(submitted, ['保留的工程名称', '保留的工程名称']);
  assert.equal(view.closed.length, 1);
  assert.equal(view.dialog(), null);
});

test('pending creation disables editing and closing and ignores repeated submission or cancel', async t => {
  const pending = deferred(), submitted = [], view = await openProject(t, name => { submitted.push(name); return pending.promise; });
  await view.submit(view.form());
  assert.equal(view.input().disabled, true);
  assert.ok([...view.container.querySelectorAll('button')].every(button => button.disabled));
  assert.equal(view.submitButton().textContent, '正在创建…');
  await view.submit(view.form());
  await view.click(view.container.querySelector('[aria-label="关闭新建工程"]'));
  const cancelled = await view.event(view.dialog(), new view.window.Event('cancel', { cancelable: true }));
  assert.equal(cancelled.defaultPrevented, true);
  assert.equal(submitted.length, 1);
  assert.equal(view.closed.length, 0);
  assert.equal(view.dialog().open, true);
  await act(async () => { pending.resolve(); await pending.promise; });
  assert.equal(view.closed.length, 1);
  assert.equal(view.dialog(), null);
});
