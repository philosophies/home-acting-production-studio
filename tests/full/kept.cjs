// No rehearsal and no take is lost without a word: the browser closes, the Wi-Fi goes, she stops a monologue.
// python tests/full/box.py --run node tests/full/kept.cjs [closed mono wifi two nowhere quiet jump back]     Chrome's own test microphone.
const {chromium} = require('playwright'), fs = require('fs'), os = require('os'), net = require('net'), path = require('path'), {spawnSync} = require('child_process');
const base = process.argv.at(-1).replace(/\/$/, ''), takes = path.join(process.env.VP_BOX, 'selftape/takes'), asked = process.argv.slice(2, -1);
const wait = ms => new Promise(r => setTimeout(r, ms)); let bad = 0;
const ok = (n, v, i = '') => { if (!v) bad++; console.log(v ? 'PASS' : 'FAIL', n, i === '' ? '' : '-> ' + JSON.stringify(i).slice(0, 400)) };
const until = async (f, s = 20) => { for (const e = Date.now() + s * 1000; Date.now() < e;) { let v; try { v = await f() } catch {} if (v) return v; await wait(150) } return null };
const seconds = f => spawnSync('ffmpeg', ['-v', 'error', '-i', path.join(takes, f), '-f', 's16le', '-ac', '1', '-ar', '8000', '-'], {maxBuffer: 1 << 28}).stdout.length / 16000;
const post = async (u, b) => (await fetch(base + u, {method: 'POST', body: JSON.stringify(b)})).json();
// The parts run side by side, so a recording is known by the scene it is a run of, or by the page that sent it: never by being new in the folder.
const runs = async id => (await (await fetch(base + '/api/scenes/' + id)).json()).runs || [];
const TWO = 'INT. LIGHTHOUSE - NIGHT\n\nKEEPER: Someone left a bottle on the rocks.\nGULL: Open it, open it!\nKEEPER: It is a note about the lamp.\nGULL: That is tonight!\n';
const MONO = 'INT. ROOM - DAY\n\nMAYA\nI kept every letter you sent me. I read them on the roof when it was too loud inside. Then they stopped, and I never asked you why.\n';
const args = ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'];
const homes = []; const device = async (dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vp-kept-'))) => { homes.push(dir); const c = await chromium.launchPersistentContext(dir, {channel: 'chrome', args, viewport: {width: 1366, height: 768}}); c.dir = dir; return c };
const page = async (c, init) => { const p = await c.newPage(); if (init) await p.addInitScript(init); p.setDefaultTimeout(12000); p.setDefaultNavigationTimeout(40000); p.says = []; p.sent = []; p.on('response', async r => { if (r.url().endsWith('/api/upload') && r.ok()) p.sent.push((await r.json()).id) }); p.on('dialog', d => { p.says.push(d.type()); d.accept() }); p.on('pageerror', e => ok('no error in the page', false, e.message)); return p };
const scene = (title, text, me) => post('/api/scenes', {title, text, me}).then(d => d.id);
const begin = async (p, id) => {
  await p.goto(base + '/#scene/' + id); await until(() => p.locator('#sceneScript .sl').count()); await p.locator('#scene [data-go=rehearse]').click();
  if (!await p.locator('#mode').isVisible()) await p.locator('#runSettings summary').click();
  await p.locator('#mode').selectOption('tap'); await p.locator('#rec').selectOption('yes'); await p.locator('#start').click(); await until(() => p.locator('#next').isVisible()); await until(async () => /Your line/.test(await p.locator('#status').innerText()), 40);
};
const send = p => p.getByRole('button', {name: 'Send it again'}), left = p => p.locator('#recovery p:visible').count();
const G = {
  async closed() {
    const id = await scene('Closed', TWO, 'KEEPER'); let c = await device(), p = await page(c); await begin(p, id); await wait(6000); await c.close();
    c = await device(c.dir); p = await page(c); await p.goto(base + '/#home');
    ok('closed: Home says a rehearsal is still on this device', !!await until(() => p.locator('#homeLeft a').count()), await p.locator('#homeLeft').innerText().catch(() => 'nothing'));
    await p.evaluate(() => document.body.dataset.workspace = 'friends'); ok('closed: not while a project with friends is open', !await p.locator('#homeLeft a').isVisible().catch(() => false)); await p.evaluate(() => delete document.body.dataset.workspace);
    await p.locator('#homeLeft a').click().catch(() => {}); ok('closed: the scene offers to send it', !!await until(() => send(p).isVisible())); await send(p).click().catch(() => {});
    const now = await until(() => p.sent[0]); const s = now ? seconds(now) : 0; ok('closed: the Studio gets what was recorded, but for the last second or two', s > 4 && s < 12, {seconds: s});
    ok('closed: its lines are checked and it is a run of that scene', !!await until(async () => (await runs(id)).some(r => r.take === now), 40)); ok('closed: nothing is left on the device', await until(async () => !await left(p)) !== null);
    await p.reload(); await wait(2500); ok('closed: and it is not offered again', !await left(p)); await c.close();
  },
  async mono() {
    const id = await scene('Letters', MONO, 'MAYA'), c = await device(); const p = await page(c); await begin(p, id); await wait(8000); await p.locator('#stop').click();
    const now = await until(() => p.sent[0]); const s = now ? seconds(now) : 0; ok('monologue ended with Stop: saved whole', s > 7 && s < 12, {seconds: s}); ok('monologue ended with Stop: checked', !!await until(async () => (await runs(id)).length === 1, 40));
    await until(() => p.locator('#result .kpis').count(), 40); await begin(p, id); await wait(700); await p.locator('#stop').click(); const said = await until(async () => { const t = await p.locator('#status').innerText(); return /isn’t kept/.test(t) && t }, 6); await wait(1500);
    ok('stopped at once: she is told it is not kept, and it is not', !!said && p.sent.length === 1 && (await runs(id)).length === 1, {said, sent: p.sent.length}); await p.reload(); await wait(2500); ok('stopped at once: nothing is left on the device', !await left(p)); await c.close();
  },
  async wifi() {
    const id = await scene('No Wi-Fi', MONO, 'MAYA'), c = await device(), p = await page(c); await begin(p, id); await wait(6000); await c.setOffline(true); await p.locator('#next').click();
    ok('Wi-Fi gone at the end: it can be sent again, or downloaded', !!await until(() => send(p).isVisible()) && await p.locator('#recovery a[download]').isVisible()); await send(p).click().catch(() => {}); await wait(1500); ok('Wi-Fi still gone: it is offered once, not twice', await left(p) === 1, await left(p));
    await c.setOffline(false); await p.reload(); ok('after a reload it is still there', !!await until(() => send(p).isVisible())); await send(p).click().catch(() => {});
    const now = await until(() => p.sent[0]); const s = now ? seconds(now) : 0; ok('Wi-Fi back: the Studio has all of it, once', s > 5 && s < 11 && p.sent.length === 1, {seconds: s, sent: p.sent.length}); ok('Wi-Fi back: it is a run of the scene', !!await until(async () => (await runs(id)).length === 1, 40));
    await until(() => p.locator('#result .kpis').count(), 40); await begin(p, id); await wait(4000); await c.setOffline(true); await p.locator('#next').click(); await until(() => send(p).isVisible()); await p.getByRole('button', {name: 'Delete it'}).click().catch(() => {}); await p.locator('dialog button', {hasText: 'Delete it'}).click().catch(() => {});
    await c.setOffline(false); await wait(500); await p.reload(); await wait(2500); ok('deleted: gone for good', !await left(p)); await c.close();
  },
  async two() {
    const id = await scene('Two windows', TWO, 'KEEPER'), c = await device(), p = await page(c), q = await page(c); await begin(p, id); await wait(3000); await q.goto(base + '/#scene/' + id); await until(() => q.locator('#sceneScript .sl').count()); await wait(2000);
    ok('a rehearsal going on in another window is not offered', !await left(q)); await c.close();
  },
  async nowhere() {
    const id = await scene('No room', MONO, 'MAYA'), c = await device(), p = await page(c, () => { indexedDB.open = () => { throw new DOMException('no', 'SecurityError') } }); await begin(p, id); await wait(4000); await c.setOffline(true); await p.locator('#next').click(); ok('no room on the device: still offered', !!await until(() => send(p).isVisible()));
    await c.setOffline(false); p.says = []; await p.evaluate(() => { setTimeout(() => location.href = '/academy', 0) }); await wait(1500); ok('no room on the device: leaving warns first', p.says.includes('beforeunload'), p.says); await p.goto(base + '/#scene/' + id).catch(() => {});
    await begin(p, id); await wait(4000); await p.locator('#next').click(); ok('no room on the device: sending works as before', !!await until(() => p.sent.length === 1)); await c.close();
  },
  async quiet() { await relay(async (via, mode, film) => {
    const c = await device(), p = await page(c); await p.goto(via + '/#takes'); await p.locator('#takeFile').waitFor({state: 'attached'}); await wait(1500); await p.locator('#takeFile').setInputFiles(film); await until(async () => /Sending… \d/.test(await p.locator('#sendState').innerText())); mode.now = 'silent';
    const says = () => p.locator('#sendState').innerText(); ok('quiet Wi-Fi: said within 30 s', !!await until(async () => /gone quiet/.test(await says()), 30), await says()); ok('quiet Wi-Fi: it can be stopped', await p.getByRole('button', {name: 'Stop sending'}).isVisible().catch(() => false));
    ok('quiet Wi-Fi: given up within 100 s, and another try is possible', !!await until(async () => /Not sent/.test(await says()), 80) && await p.locator('#takePick').isVisible(), await says()); mode.now = 'on'; await p.locator('#takeFile').setInputFiles(film); ok('quiet Wi-Fi: sending again works', !!await until(() => /#take\//.test(p.url()), 40), p.url().split('#')[1]); await c.close() }) },
  // From one scene to the next while the first is still being read: a title typed then may not be replaced by the late answer.
  async jump() {
    const first = await scene('First scene', TWO, 'KEEPER'), next = await scene('Next scene', MONO, 'MAYA'), c = await device(), p = await page(c); let held = 0;
    await p.route('**/api/parse', async r => { if (!held++) await wait(1500); await r.continue().catch(() => {}) }); await p.route('**/api/scenes/' + next, async r => { await wait(4000); await r.continue().catch(() => {}) });
    await p.goto(base + '/#scene/' + first); await until(() => held); await p.evaluate(h => { location.hash = h }, '#scene/' + next); await wait(2500);
    const could = await p.locator('#title').click({timeout: 400}).then(() => true, () => false); if (could) { await p.keyboard.press('Control+End'); await p.keyboard.type(' zebra') }
    await until(async () => /^Next scene/.test(await p.locator('#title').inputValue())); await wait(500); const now = await p.locator('#title').inputValue();
    ok('jump: nothing can be typed until the next scene is there, or it is kept', !could || now.includes('zebra'), {could, now});
    await p.locator('#title').click(); await p.keyboard.press('Control+End'); await p.keyboard.type(' two'); ok('jump: and then it can', !!await until(async () => (await (await fetch(base + '/api/scenes/' + next)).json()).title === 'Next scene two'), await p.locator('#title').inputValue()); await c.close();
  },
  async back() { await relay(async (via, mode, film) => {
    const n = async () => (await (await fetch(base + '/api/takes')).json()).length, had = await n(), c = await device(), p = await page(c); await p.goto(via + '/#takes'); await p.locator('#takeFile').waitFor({state: 'attached'}); await wait(1500); await p.locator('#takeFile').setInputFiles(film); await until(async () => /Sending… \d/.test(await p.locator('#sendState').innerText()));
    mode.now = 'wait'; await until(async () => /gone quiet/.test(await p.locator('#sendState').innerText()), 30); mode.now = 'on'; mode.go(); ok('Wi-Fi back after a quiet spell: the same sending carries on and arrives once', !!await until(() => /#take\//.test(p.url()), 60) && await n() === had + 1, {url: p.url().split('#')[1], more: await n() - had}); await c.close() }) }
};
// Between the page and the Studio: slow like Wi-Fi, and able to go silent (what is sent is lost) or to wait (it is only held up).
async function relay(f) {
  const to = new URL(base), mode = {now: 'on', go() { for (const g of this.held.splice(0)) g() }, held: []};
  const srv = net.createServer(a => { const b = net.connect(+to.port, to.hostname); a.on('error', () => {}); b.on('error', () => {}); a.on('close', () => b.destroy()); b.on('close', () => mode.now === 'on' && a.destroy()); b.on('data', d => mode.now === 'on' && a.write(d));
    a.on('data', d => { a.pause(); const on = () => { if (mode.now === 'wait') return mode.held.push(on); if (mode.now === 'on') { b.write(d); a.resume() } }; setTimeout(on, 12) }) });
  await new Promise(r => srv.listen(0, '127.0.0.1', r)); const film = path.join(process.env.VP_BOX, 'kept.mp4'); if (!fs.existsSync(film)) spawnSync('ffmpeg', ['-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=1080x1920:r=30:d=20', '-f', 'lavfi', '-i', 'sine=d=20', '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '12', '-pix_fmt', 'yuv420p', '-c:a', 'aac', film]);
  try { await f(`http://127.0.0.1:${srv.address().port}`, mode, film) } finally { srv.close() }
}
(async () => {
  await Promise.all((asked.length ? asked : Object.keys(G)).map((k, i) => wait(i * 400).then(G[k]).catch(e => ok(k + ' ran to its end', false, e.message.slice(0, 300)))));
  for (const d of new Set(homes)) try { fs.rmSync(d, {recursive: true, force: true}) } catch {}
  console.log(bad ? bad + ' failed' : 'all passed'); process.exit(bad ? 1 : 0);
})();
