// Every main job, start to finish, using only what is on the screen. node flows.cjs URL (through box.py --run).
// VP_VIEW=laptop|desktop. VP_FLOWS=take,edit runs only those.
const { chromium } = require('./hands.cjs'), fs = require('fs'), path = require('path');
const base = process.argv.at(-1), seed = JSON.parse(process.env.VP_SEED), box = process.env.VP_BOX, view = process.env.VP_VIEW || 'laptop';
if (!path.basename(box).startsWith('vp-fullsuite-')) throw Error('disposable Studio only');
const viewport = { laptop: { width: 1366, height: 768 }, desktop: { width: 1920, height: 1080 } }[view], media = f => path.join(box, 'media', f), only = process.env.VP_FLOWS?.split(',');
let bad = 0; const ok = (n, pass, info = '') => { if (!pass) bad++; console.log(pass ? 'PASS' : 'FAIL', `[${view}]`, n, pass ? '' : String(typeof info === 'string' ? info : JSON.stringify(info)).slice(0, 300)) };
const api = async (u, o) => (await fetch(base + u, o)).json();
const until = async (f, s = 30) => { for (const end = Date.now() + s * 1000; Date.now() < end;) { const v = await f(); if (v) return v; await new Promise(r => setTimeout(r, 300)) } return null };
const say = (p, name) => p.locator('dialog[open]').getByRole('button', { name }).click();   // always the named button, never just the first
const flows = {
  async rehearse(p) {
    await p.goto(base + '/#scene/new'); await p.locator('#sample').click(); await p.waitForTimeout(800); if (await p.locator('#parse').isVisible()) await p.locator('#parse').click();
    await p.locator('#cast').getByText('MAYA').first().click(); ok('the script is read and she picks a part', await p.locator('#castWrap').isVisible());
    await p.locator('#toRehearse').click(); if (!await p.locator('#mode').isVisible()) await p.locator('#rehearseWrap summary').click(); await p.locator('#mode').selectOption('tap'); await p.locator('#speed').fill('1.25');
    await p.locator('#start').click();
    ok('the run starts', await until(async () => !/Ready when you are/.test(await p.locator('#who').textContent()), 25), await p.locator('#status').textContent());
    for (let i = 0; i < 14 && !await p.locator('#result').evaluate(e => e.textContent.trim().length > 20); i++) { await p.keyboard.press('Space'); await p.waitForTimeout(500) }
    ok('the run ends with a line check', await until(() => p.locator('#result').evaluate(e => /match|heard|hear/i.test(e.textContent)), 60), await p.locator('#result').textContent());
    const id = (await p.evaluate(() => location.hash)).split('/')[1]; ok('the scene is saved by itself', (await api('/api/scenes/' + id)).id === id, id);
    ok('the run is in the history', await until(async () => (await api('/api/scenes/' + id)).runs?.length), id);
    await p.locator('#delScene').click(); await say(p, /Delete/);
    ok('the scene deletes', await until(async () => !(await api('/api/scenes')).some(s => s.id === id)));
  },
  async script(p) {
    await p.goto(base + '/#scenes'); await p.locator('[data-script]:visible').first().click();
    await p.locator('#scriptTitle').fill('Imported'); await p.locator('#scriptSource').fill('INT. ATTIC - DAY\n\nMAYA: Is it here?\n\nSAM: Behind you.'); await p.locator('#scriptRead').click();
    await p.locator('#scriptReview').waitFor(); await p.locator('#scriptCast select').selectOption('MAYA'); await p.locator('#scriptCommit').click();
    ok('an imported script becomes a scene', await until(async () => (await api('/api/scenes')).some(s => s.title === 'Imported')), await p.locator('#scriptStatus').textContent());
  },
  async take(p) {
    await p.goto(base + '/#takes'); const was = (await api('/api/takes')).length;
    await p.locator('#takeScene').selectOption({ label: 'Robot at the bus stop' }); await p.locator('#takeFile').setInputFiles(media('take.mp4'));
    const t = await until(async () => { const l = await api('/api/takes'); return l.length > was && l[0] }, 30); ok('a take is sent', !!t);
    const id = (await api('/api/takes')).sort((a, b) => (b.uploaded || '').localeCompare(a.uploaded || ''))[0].id;
    await p.goto(base + '/#take/' + id); ok('its check card arrives on the page', await until(() => p.locator('#tkCard .chip').count(), 90), await p.locator('#tkCard').textContent());
    await p.locator('#previewMake').click(); ok('a playable copy is made and shown', await until(async () => (await api('/api/takes/' + id)).preview, 60));
    await p.locator('#castName').fill('Sample Person'); await p.locator('#castSave').click(); await p.locator('#castMake').click(); await p.waitForTimeout(500);
    if (await p.locator('dialog[open]').count()) await p.locator('dialog[open] button').first().click();
    ok('a casting copy is made', await until(async () => (await api('/api/takes/' + id)).versions.length, 60), await p.locator('#castMsg').textContent());
    const link = p.locator('#castList a').first(); ok('the casting copy can be downloaded', await until(() => link.count(), 40) && (await p.request.get(new URL(await link.getAttribute('href'), base).href)).ok());
    await p.locator('#tkVideo').evaluate(v => { v.muted = true; v.loop = true; return v.play() }).catch(() => 0); await p.locator('#tkDelete').click(); await say(p, 'Delete take'); ok('the take deletes', await until(async () => !(await api('/api/takes')).some(t => t.id === id)));
  },
  async set(p) {
    await p.goto(base + '/#take/' + seed.takes.b); await p.locator('[data-bg=stage]').click(); if (await p.locator('dialog[open]').count()) await p.locator('dialog[open] button:not(:text("Cancel"))').first().click();
    ok('"Put me in a set" starts', await until(async () => { const j = (await api('/api/jobs')).here; return [...j.running, ...j.waiting, ...j.failed, ...j.done].some(x => /set/i.test(x.label)) }, 15));
    await until(async () => (await api('/api/jobs')).here.failed.length, 60); await p.goto(base + '/#activity'); await p.reload();
    ok('without the renderer, Activity says what to do', await until(() => p.locator('#jobList').evaluate(e => /renderer|Try again/.test(e.textContent)), 20), await p.locator('#jobList').textContent());
  },
  async cartoon(p) {
    await p.goto(base + '/#make'); await p.locator('#newProj').click(); await p.locator('dialog[open] input').fill('Night bus'); await p.locator('dialog[open] button').first().click();
    await until(() => p.evaluate(() => location.hash.startsWith('#project/'))); const id = (await p.evaluate(() => location.hash)).split('/')[1]; ok('a cartoon starts', !!id);
    await p.locator('#sbAdd').click(); await p.locator('[data-sbwa="0:gull"]').click();
    await p.locator('[data-sbbg="0:harbor"]').click(); await p.locator('[data-sbla="0"]').click(); await p.locator('[data-sblt="0:0"]').fill('Wait for me!');
    ok('the storyboard saves by itself', await until(async () => (await api('/api/make/' + id)).shotlist?.[0]?.lines?.[0]?.text === 'Wait for me!', 20), await p.locator('#sbSaved').textContent());
    const cartoon = seed.cartoon; await p.goto(base + '/#project/' + cartoon); const rec = p.locator('[data-rec]').first(); await rec.waitFor();
    // A slow microphone question, with the page redrawing behind it.
    await p.evaluate(() => { const g = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices); navigator.mediaDevices.getUserMedia = async o => { await new Promise(r => setTimeout(r, 1500)); return g(o) } });
    await rec.click(); await p.evaluate(() => dispatchEvent(new HashChangeEvent('hashchange')));
    ok('the button shows it is recording', await until(() => p.locator('.rec').count(), 6)); await p.waitForTimeout(1000);
    // Meanwhile a place arrives, and she opens a list in the storyboard. The way to stop has to stay on the page.
    await fetch(base + '/api/library/background-upload?name=pier&for=cartoon', { method: 'POST', body: fs.readFileSync(media('tall.png')) });
    await p.waitForResponse(r => r.url().includes('/api/jobs'), { timeout: 45000 }); await p.waitForTimeout(1200);
    ok('Stop stays there when something arrives', await p.locator('.rec').count() === 1);
    await p.locator('[data-sbadd]').first().click(); await p.waitForTimeout(700);
    ok('and when she changes something meanwhile', await p.locator('.rec').count() === 1 && /Stop/.test(await p.locator('.rec').textContent())); await p.locator('.rec').click();
    ok('her line records from the page', await until(async () => (await api('/api/make/' + cartoon)).shotlist[1].lines[0].recorded, 20), await p.locator('#sbSaved').textContent());
    // The page is redrawn while the photo picker is still open, as it is every 8 s while a job runs.
    await p.waitForTimeout(800); const pick = p.waitForEvent('filechooser'); await p.locator('.sbshot[data-shot="1"] label.btn').first().click(); const chooser = await pick;
    await p.evaluate(() => paintBoard()); await chooser.setFiles(media('tall.png'));
    ok('a picture chosen while the page redraws is kept', await until(async () => (await api('/api/make/' + cartoon)).shotlist[1].art, 20));
    await p.reload(); await p.locator('[data-sbmake="0"]').click(); ok('a shot picture is asked for', await until(async () => { const j = (await api('/api/jobs')).here; return [...j.running, ...j.waiting, ...j.failed].some(x => x.kind === 'place_shot') }, 15));
    await p.locator('#listenBoard').click(); ok('the storyboard preview plays', await p.locator('#rough').isVisible()); await p.locator('#endRough').click();
    await until(async () => { const j = (await api('/api/jobs')).here; return ![...j.running, ...j.waiting].some(x => x.kind === 'place_shot') }, 30);
    // The box has no renderer, so shot 1 gets her own picture instead.
    ok('it stays blocked, and says why, without a picture', await until(async () => await p.locator('#sbGo').isDisabled() && /Shot 1: make its picture/.test(await p.locator('#sbMake').textContent()), 20));
    await p.locator('[data-sbwhere="0:own"]').click(); await p.waitForTimeout(1500); const last = p.waitForEvent('filechooser'); await p.locator('.sbshot[data-shot="0"] label.btn').first().click(); await (await last).setFiles(media('tall.png'));      // through the photo picker, as she does it
    ok('then it can be made', await until(() => p.locator('#sbGo').isEnabled(), 15), await p.locator('#sbMake').textContent());
    await p.locator('#sbGo').click(); await p.waitForTimeout(600); if (await p.locator('dialog[open]').count()) await p.locator('dialog[open] button:not(:text("Cancel"))').first().click();
    const queued = await until(async () => (await api('/api/jobs')).rog.waiting.length, 10); ok('"Make the animated version" joins the ROG line', queued, await p.locator('#sbMake').textContent());
    if (queued) { await p.goto(base + '/#activity'); await p.reload(); await p.locator('[data-act=cancel][data-where=rog]').first().click(); await say(p, 'Cancel job'); ok('a waiting job cancels from Activity', await until(async () => !(await api('/api/jobs')).rog.waiting.length, 10)) }
    await p.goto(base + '/#project/' + id); await p.locator('#pjDelete').click(); await say(p, /Delete/); ok('the cartoon deletes', await until(async () => !(await api('/api/make')).some(c => c.id === id)));
  },
  async library(p) {
    await p.goto(base + '/#library'); await p.locator('#newBg summary').click(); await p.locator('#nbName').fill('moon kitchen'); await p.locator('#nbFile').setInputFiles(media('tall.png'));
    ok('a background uploads', await until(async () => (await api('/api/library')).backgrounds.some(b => b.name === 'moon_kitchen')));
    await p.locator('#newChar summary').click(); await p.locator('#ncName').fill('Buddy'); await p.locator('#ncLook').fill('a round orange cat'); await p.locator('#ncDraw').click();
    ok('a new character is asked for', await until(async () => (await api('/api/library')).characters.some(c => c.key === 'buddy')));
    await p.locator('#newVoice > summary').click(); await p.locator('#nvName').fill('pirate'); await p.locator('#nvDescribe').fill('a gruff pirate'); await p.locator('#nvMake').click();
    ok('a new voice joins the ROG line', await until(async () => (await api('/api/jobs')).rog.waiting.some(j => /pirate/.test(j.label))), JSON.stringify((await api('/api/jobs')).rog.waiting));
  },
  async edit(p) {
    await p.goto(base + '/edit'); await until(async () => !/^Loading/.test(await p.locator('#status').textContent())); const addShow = p.locator('[data-show=media]'); if (await addShow.isVisible()) await addShow.click();
    await p.locator('#assets .asset').first().getByRole('button', { name: 'Add to edit' }).click(); await until(() => p.locator('#timeline .segment').count()); ok('a clip joins the edit', await p.locator('#timeline .segment').count() === 1);
    await p.locator('[data-show=titles]').click(); await p.locator('#addTitle').click(); if (await p.locator('[data-show=cut]').isVisible()) await p.locator('[data-show=cut]').click();
    await p.locator('[data-pick=film]').click(); await p.locator('#title').fill('Suite cut'); await p.locator('#title').blur(); await p.locator('#save').click(); const e = await until(async () => (await api('/api/editor')).edits.find(x => x.plan.title === 'Suite cut')); ok('the edit saves', !!e, await p.locator('#status').textContent());
    ok('the preview plays', await (async () => { await p.locator('#playSequence').click(); return until(() => p.locator('#player').evaluate(v => v.currentTime > .3), 10) })()); await p.locator('#playSequence').click();
    await p.locator('#export').click(); await p.getByRole('button', { name: 'Queue export' }).click();
    const file = await until(() => { const d = path.join(box, 'pipeline/edits', e?.id || '-', 'exports'); return fs.existsSync(d) && fs.readdirSync(d).find(f => f.endsWith('.mp4') && !f.includes('part')) }, 90); ok('the export is made', !!file, await p.locator('#status').textContent());
    await p.locator('[data-show=edits]').click(); await p.locator('#reload').click(); const out = p.locator('#outputs a').first(); ok('the finished video can be opened from the page', await until(() => out.count(), 20) && (await p.request.get(new URL(await out.getAttribute('href'), base).href)).ok());
    await p.goto(base + '/edit?edit=' + e?.id); ok('the edit opens again', await until(async () => await p.locator('#title').inputValue() === 'Suite cut', 15));
  },
  async projects(p) {
    await p.goto(base + '/projects'); await p.locator('#newProject').click(); await p.locator('#f-title').fill('Suite project'); await p.locator('#saveProject').click();
    const pr = await until(async () => (await api('/api/productions')).productions.find(x => x.title === 'Suite project')); ok('a project saves', !!pr);
    await p.goto(base + '/projects#' + pr.id); await p.locator('#openPicker').click(); await until(() => p.locator('#pickList input').count()); await p.locator('#pickList input').first().check(); await p.locator('#linkChosen').click();
    ok('work links to it', await until(async () => (await api('/api/productions/' + pr.id)).links.length === 1));
    await p.locator('#archiveProject').click(); await p.waitForTimeout(300); if (await p.locator('dialog[open]').count()) await say(p, /Archive/); ok('it archives', await until(async () => (await api('/api/productions/' + pr.id)).archived));
    await p.locator('#deleteProject').click(); await say(p, /Delete/); ok('it deletes', await until(async () => !(await api('/api/productions')).productions.some(x => x.id === pr.id)));
  },
  async learn(p) {
    await p.goto(base + '/academy#module-1'); const n = p.locator('#module-1 textarea').first(); await n.waitFor(); await n.fill('Suite note'); await p.waitForSelector('#sync:text("Saved to studio")'); await p.reload(); await n.waitFor();
    ok('a lesson note is kept', await n.inputValue() === 'Suite note');
  },
  async look(p) {
    await p.goto(base + '/#home'); await p.locator('.vp-look').click(); await p.locator('[data-look=whimsy]').click(); await p.getByRole('button', { name: 'Done' }).click(); const seen = [];
    for (const u of ['/edit', '/projects', '/academy', '/#takes']) { await p.goto(base + u); seen.push(await p.evaluate(() => document.documentElement.dataset.look)) } ok('a look follows to every page', seen.every(x => x === 'whimsy'), seen);
  },
  async keyboard(p) {
    for (const [u, want] of [['/#takes', '#takeFile,#takePick'], ['/#library', '#nbFile'], ['/#project/' + seed.cartoon, '.sbshot[data-shot="1"] input[type=file]']]) {
      await p.goto('about:blank'); await p.goto(base + u); await p.waitForTimeout(1200); await p.evaluate(() => document.querySelectorAll('details').forEach(d => d.open = true));
      let hit = false; for (let i = 0; i < 160 && !hit; i++) { await p.keyboard.press('Tab'); hit = await p.evaluate(s => !!document.activeElement?.matches(s), want) } ok(`the keyboard reaches the file button on ${u.split('/').slice(0, 2).join('/')}`, hit);
    }
  },
  async offline(p) {
    for (const u of ['/#home', '/#scenes', '/#takes', '/#make', '/#library', '/projects', '/edit']) {
      await p.unroute('**/api/**'); await p.goto('about:blank'); await p.route('**/api/**', r => r.abort()); await p.goto(base + u); await p.waitForTimeout(1800);
      ok(`${u} says so when the Studio can't be reached`, await p.evaluate(() => /answer|reach|Wi-Fi|offline|couldn.t|could not/i.test(document.body.innerText)), (await p.evaluate(() => document.querySelector('main')?.innerText || '')).slice(0, 200));
    }
    // Not refused but silent: a computer that is asleep never answers at all.
    await Promise.all(['/#takes', '/#make', '/#scenes', '/projects', '/edit'].map(async u => { const q = await p.context().newPage(); await q.route('**/api/**', () => { }); await q.goto(base + u);
      ok(`${u} says so when the Studio never answers`, await until(() => q.evaluate(() => /answer|reach|Wi-Fi|couldn.t/i.test((document.querySelector('main') || document.body).innerText)), 27)); await q.close() }));
    p.errs.length = 0;
  },
};
(async () => {
  const br = await chromium.launch({ channel: 'chrome', args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
  for (const [name, f] of Object.entries(flows)) {
    if (only && !only.includes(name)) continue;
    const c = await br.newContext({ viewport, acceptDownloads: true }), p = await c.newPage(); p.errs = []; p.setDefaultTimeout(10000); p.on('pageerror', e => p.errs.push(e.message));
    const t = Date.now(); try { await f(p) } catch (e) { ok(name + ' can be finished on screen', false, e.message.replace(/\s+/g, ' ')); if (process.env.VP_SHOTS) await p.screenshot({ path: `${process.env.VP_SHOTS}/stuck-${view}-${name}.png` }) }
    ok(`${name}: no script errors (${((Date.now() - t) / 1000).toFixed(0)} s)`, !p.errs.length, p.errs); await c.close();
  }
  await br.close(); console.log(bad ? bad + ' FAILED' : 'ALL PASS'); process.exitCode = bad ? 1 : 0;
})();
