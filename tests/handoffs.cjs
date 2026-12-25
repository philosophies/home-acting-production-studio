// Work carried from one Studio page to another: Projects and Takes into Vlo, saves into the right project, the Takes list
// and the project page. On a disposable Studio (needs VP_VLO_RUNTIME with its assets folder):
//   <selftape venv python> tests/full/box.py --run node tests/handoffs.cjs        VP_ONLY=text runs only matching checks.
const { chromium } = require('playwright'), path = require('path');
const base = process.argv.at(-1), seed = JSON.parse(process.env.VP_SEED), box = process.env.VP_BOX;
if (!path.basename(box).startsWith('vp-fullsuite-')) throw Error('disposable Studio only');
let bad = 0;
const api = async (u, o) => (await fetch(base + u, o)).json(), wait = ms => new Promise(r => setTimeout(r, ms));
const until = async (f, s = 15) => { for (const end = Date.now() + s * 1000; Date.now() < end;) { const v = await f(); if (v) return v; await wait(200) } return null };
const post = (u, head, body) => api(u, { method: 'POST', headers: { 'Content-Type': 'application/json', [head]: '1' }, body: JSON.stringify(body) });
const notes = Object.fromEntries(['scope', 'shots', 'assets', 'review', 'delivery'].map(k => [k, '']));
const A = seed.takes.a, B = seed.takes.b, lighthouse = seed.scenes['The lighthouse message'], robot = seed.scenes['Robot at the bus stop'];
const project = async (title, workspace, links) => { const r = await post('/api/productions/save', 'X-Studio-Productions', { id: null, revision: 0, record: { title, workspace, status: 'planning', next: '', logline: '', notes, credits: '', links: links.map(([kind, ref]) => ({ kind, ref, note: '' })) } }); if (!r.id) throw Error('project: ' + JSON.stringify(r)); return r.id };
const both = [['take', B], ['take', A]];
const source = async id => (await api('/api/takes/' + id)).file;
const edit = async (projectId, title) => post('/api/editor/save', 'X-Studio-Editor', { id: null, revision: 0, plan: { title, format: 'vertical', schemaVersion: 2, projectId, clips: [{ source: await source(A), start: 0, end: 2, volume: 1 }] } });
const saved = async id => (await api('/api/editor')).edits.find(e => e.id === id);
const inProject = async id => (await api('/api/editor')).edits.filter(e => e.plan.projectId === id);
const status = p => p.locator('#status').textContent();
const vlo = p => p.evaluate(() => { try { return document.querySelector('#vloFrame').contentWindow.timeline.getState().clips.length } catch { return -1 } });
const clips = async (p, n) => await until(async () => await vlo(p) === n && await p.locator('#clips .clip').count() === n) !== null;
const change = p => p.evaluate(() => { const t = document.querySelector('#title'); t.onfocus?.(); t.value = 'Changed title'; t.dispatchEvent(new Event('input', { bubbles: true })) });
const save = async p => { await until(() => p.locator('#save').isEnabled()); await p.locator('#save').click(); return until(async () => /Edit saved/.test(await status(p)), 8) };
const press = (p, name) => p.locator('dialog[open]').getByRole('button', { name }).click();
const checks = {
  async 'project takes into Vlo'(p, ok) {
    const id = await project('Two takes', 'solo', both);
    await p.goto(base + '/projects#' + id); const open = p.locator('[data-stage=edit] button', { hasText: 'Start an edit with these takes' }); await open.click();
    ok('every take is ticked', await p.locator('#startEdit input:checked').count() === 2);
    await p.locator('#startEdit a').click(); await p.waitForURL('**/edit*');
    ok('both takes are on the timeline', await clips(p, 2), { vlo: await vlo(p), status: await status(p) });
    ok('it says so', /started with 2 videos/.test(await status(p)), await status(p));
    ok('it saves', await save(p), await status(p));
    const [e] = await inProject(id); ok('into the project, in the project’s order', e && JSON.stringify(e.plan.clips.map(c => c.source)) === JSON.stringify([await source(B), await source(A)]), e);
    ok('each whole take', e && e.plan.clips.every(c => c.start === 0 && c.end > 1.5), e?.plan.clips); ok('named after the project', e?.plan.title === 'Two takes', e?.plan.title);
    await p.goto(base + '/projects#' + id); ok('the project page lists the edit', await until(() => p.locator('[data-stage=edit]', { hasText: 'Made in this project' }).count()));
    ok('and the export step opens it', await p.locator('[data-stage=export] a.btn').textContent() === 'Open your edit');
    await p.locator('[data-stage=edit] .link a.btn').click(); await p.waitForURL('**/edit*'); ok('it opens again with its clips', await clips(p, 2));
  },
  async 'one take ticked, on a phone'(p, ok) {
    await p.setViewportSize({ width: 390, height: 844 }); const id = await project('Phone', 'solo', [...both, ['make', seed.cartoon]]);
    await p.goto(base + '/projects#' + id); await p.locator('[data-stage=edit] button[aria-expanded]').click();
    ok('an unfinished cartoon can’t be chosen', await p.locator('#startEdit input:disabled').count() === 1);
    await p.locator('#startEdit input:enabled').first().uncheck(); await p.locator('#startEdit input:enabled').last().uncheck();
    ok('nothing chosen, nothing to start', !await p.locator('#startEdit a').isVisible());
    await p.locator('#startEdit input:enabled').last().check(); ok('no sideways scrolling', await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await p.locator('#startEdit a').click(); await p.waitForURL('**/edit*'); ok('only that take is on the timeline', await clips(p, 1), await status(p));
  },
  async 'more than an edit holds'(p, ok) {
    const id = await project('Long', 'solo', both), q = Array.from({ length: 14 }, (_, i) => 'take=' + (i % 2 ? A : B)).join('&');
    await p.goto(base + '/edit?' + q + '&project=' + id); ok('12 clips at most', await clips(p, 12), await vlo(p)); ok('and it says what was left out', /2 didn’t fit/.test(await status(p)), await status(p));
  },
  async 'an unsaved new edit is not lost'(p, ok) {
    await p.goto(base + '/edit?source=' + encodeURIComponent(await source(A))); await clips(p, 1); await change(p); await wait(500);
    p.on('dialog', d => d.accept()); await p.goto(base + '/edit?take=' + B + '&take=' + A); await press(p, 'Bring back the unsaved one');
    ok('it comes back', await clips(p, 1) && await p.locator('#title').inputValue() === 'Changed title', await status(p));
  },
  async 'slow project lookup'(p, ok) {
    const id = await project('Slow', 'solo', both); await p.route('**/api/productions/' + id, async r => { await wait(4000); await r.continue() });
    await p.goto(base + '/projects'); await p.evaluate(i => sessionStorage.setItem('vpProject', i), id);
    await p.goto(base + '/edit?source=' + encodeURIComponent(await source(A))); ok('the take is on the timeline', await clips(p, 1));
    ok('it saves', await save(p), await status(p)); ok('into the project', (await inProject(id)).length === 1);
  },
  async 'new edit started before the project is known'(p, ok) {
    const id = await project('Early', 'solo', both); await p.route('**/api/productions/' + id, async r => { await wait(6000); await r.continue() });
    await p.goto(base + '/projects'); await p.evaluate(i => sessionStorage.setItem('vpProject', i), id);
    await p.goto(base + '/edit'); await p.locator('#assets button', { hasText: 'Add to edit' }).first().waitFor({ state: 'attached', timeout: 12000 });
    await p.evaluate(() => [...document.querySelectorAll('#assets button')].find(b => b.textContent === 'Add to edit').click());
    ok('the video is on the timeline', await clips(p, 1)); ok('it saves', await save(p), await status(p)); ok('into the project', (await inProject(id)).length === 1);
  },
  async 'an edit made outside the project'(p, ok) {
    const e = await edit(null, 'Cut alone'), id = await project('Linked', 'solo', [['edit', e.id]]);
    await p.goto(base + '/projects#' + id); await p.locator('[data-stage=edit] .link a.btn').click(); await p.waitForURL('**/edit*'); await clips(p, 1); await change(p);
    ok('it saves by itself', await until(async () => (await saved(e.id)).plan.title === 'Changed title', 12), await status(p)); ok('and stays outside', (await saved(e.id)).plan.projectId === null);
  },
  async 'a project edit with no project open'(p, ok) {
    const id = await project('Home', 'solo', both), e = await edit(id, 'Cut in project');
    await p.goto(base + '/edit?edit=' + e.id); await clips(p, 1); await change(p);
    ok('it saves by itself', await until(async () => (await saved(e.id)).plan.title === 'Changed title', 12), await status(p)); ok('and stays in its project', (await saved(e.id)).plan.projectId === id);
  },
  async 'Leave project while editing'(p, ok) {
    const id = await project('Left', 'solo', both), e = await edit(id, 'Cut in project');
    await p.goto(base + '/edit?project=' + id + '&edit=' + e.id); await clips(p, 1); await p.locator('.vp-pbar button', { hasText: 'Leave project' }).click(); await change(p);
    ok('Save edit works', await save(p), await status(p)); ok('and the edit stays in its project', (await saved(e.id)).plan.projectId === id && (await saved(e.id)).plan.title === 'Changed title');
  },
  async 'With friends'(p, ok) {
    const id = await project('Friends', 'friends', [['take', B]]);
    await p.goto(base + '/?project=' + id + '#takes'); ok('the Takes list shows the project’s take', await until(async () => await p.locator('#takeList a.card').count() === 1), await p.locator('#takeList').textContent());
    await p.locator('#takeFile').setInputFiles(path.join(box, 'media', 'take.mp4')); await p.waitForURL('**#take/*'); const sent = decodeURIComponent((await p.evaluate(() => location.hash)).split('/')[1]);
    await until(() => p.locator('#tkEdit').getAttribute('href').then(h => h.includes('source='))); await p.locator('#tkEdit').click(); await p.waitForURL('**/edit*'); await press(p, 'Add and use it');
    ok('a new take is on the timeline', await clips(p, 1), await status(p)); ok('and in the project', (await api('/api/productions/' + id)).links.some(l => l.ref === sent)); ok('and the edit saves', await save(p), await status(p));
  },
  async 'With friends, not now'(p, ok) {
    const id = await project('Friends 2', 'friends', [['take', B]]);
    await p.goto(base + '/projects'); await p.evaluate(([i, a]) => { sessionStorage.setItem('vpProject', i); sessionStorage.setItem('vpMade.' + i, JSON.stringify(['take:' + a.toLowerCase()])) }, [id, A]);
    await p.goto(base + '/edit?source=' + encodeURIComponent(await source(A))); await press(p, 'Not now');
    ok('nothing is added anywhere', await clips(p, 0) && (await api('/api/productions/' + id)).links.length === 1);
    await p.goto(base + '/edit?source=' + encodeURIComponent(await source(B))); ok('a take already in it isn’t asked about', await clips(p, 1) && !await p.locator('dialog[open]').count());
  },
  async 'the scene a take belongs to'(p, ok) {
    const chosen = () => p.locator('#takeScene').evaluate(s => s.value), id = await project('Robot film', 'solo', [['scene', robot]]);
    await p.goto(base + '/#scene/' + lighthouse); await until(() => p.evaluate(() => localStorage.getItem('st_lastScene')));
    await p.goto(base + '/projects#' + id); await p.locator('[data-stage=take] a.btn').click(); ok('the project’s scene comes first', await until(async () => await chosen() === robot), await chosen());
    await p.goto(base + '/#scene/' + lighthouse); await wait(1500); await p.evaluate(() => document.querySelector('#sendThis').click()); await wait(1500); ok('but the scene she sends from wins', await chosen() === lighthouse, await chosen());
    await p.goto(base + '/projects'); await p.evaluate(() => sessionStorage.removeItem('vpProject')); await p.goto(base + '/#takes'); ok('with no project, the last scene', await until(async () => await chosen() === lighthouse), await chosen());
  },
};
(async () => {
  const b = await chromium.launch({ channel: 'chrome', args: ['--autoplay-policy=no-user-gesture-required'] }), todo = Object.entries(checks).filter(([n]) => n.includes(process.env.VP_ONLY || ''));
  await Promise.all(Array.from({ length: 4 }, async () => { for (let t; t = todo.shift();) {
    const c = await b.newContext({ viewport: { width: 1366, height: 768 } }), p = await c.newPage(); p.setDefaultTimeout(12000);
    const ok = (n, pass, info = '') => { if (!pass) bad++; console.log(pass ? 'PASS' : 'FAIL', `[${t[0]}]`, n, pass ? '' : JSON.stringify(info)?.slice(0, 300)) };
    p.on('pageerror', e => ok('no page errors', false, (e.stack || e.message).slice(0, 300)));
    try { await t[1](p, ok) } catch (e) { ok('runs to the end', false, e.message.split('\n').slice(0, 4).join(' | ')) }
    await c.close() } }));
  await b.close(); console.log(bad ? bad + ' failed' : 'all passed'); process.exit(bad ? 1 : 0);
})();
