// What people do that a test usually doesn't: two devices at once, a Studio that goes away for a moment, words nobody expects,
// pressing anything, and a first day with nothing in it.   node people.cjs GROUP… URL (through box.py --run)
//   devices restart odd press          with the usual made-up material
//   leave typing twice                 what earlier bugs had in common: something arrives, or is drawn again, in the middle of what she does
//   first                              with VP_EMPTY=1
const { chromium, unfold, hands } = require('./hands.cjs'), fs = require('fs'), path = require('path');
const args = process.argv.slice(2), base = args.pop(), seed = JSON.parse(process.env.VP_SEED), box = process.env.VP_BOX, dir = process.env.VP_SHOTS;
let bad = 0; const ok = (n, pass, info = '') => { if (!pass) bad++; console.log(pass ? 'PASS' : 'FAIL', '[people]', n, pass ? '' : JSON.stringify(info)?.slice(0, 1800)) };
const wait = ms => new Promise(r => setTimeout(r, ms)), until = async (f, s = 15) => { for (const e = Date.now() + s * 1000; Date.now() < e;) { const v = await Promise.resolve(f()).catch(() => null); if (v) return v; await wait(250) } return null };
const api = async (u, o) => (await fetch(base + u, o)).json(), post = (u, b) => fetch(base + u, { method: 'POST', body: JSON.stringify(b) });
const scan = fs.readFileSync(path.join(__dirname, 'scan.js'), 'utf8');
(async () => {
  const br = await chromium.launch({ channel: 'chrome', args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
  const person = async (w = 1366, h = 768) => { const c = await br.newContext({ viewport: { width: w, height: h }, ...(w < 500 ? { isMobile: true, hasTouch: true } : {}) }), p = await c.newPage(); p.setDefaultTimeout(9000); p.setDefaultNavigationTimeout(45000);      // a locked or busy computer opens pages slowly
    { const go = p.goto.bind(p); p.goto = async (u, o) => { const t = Date.now(), pend = new Map(), a = q => pend.set(q, q.url()), z = q => pend.delete(q); p.on('request', a); p.on('requestfinished', z); p.on('requestfailed', z); const tell = setTimeout(() => console.log('NOTE [people] slow to open:', u.replace(base, ''), 'still waiting for', [...pend.values()].map(x => x.replace(base, '')).slice(0, 4).join(' ')), 9000); try { return await go(u, o) } finally { clearTimeout(tell); p.off('request', a); p.off('requestfinished', z); p.off('requestfailed', z); if (Date.now() - t > 9000) console.log('NOTE [people] opened after', Date.now() - t) } } }
    p.errs = []; p.on('pageerror', e => p.errs.push(e.message)); return p };
  const line = who => p => p.locator('.sbshot textarea.lt').nth(who), body = p => p.locator('body').innerText(), scene = seed.scenes['The lighthouse message'];
  const lines = async () => (await api('/api/make/' + seed.cartoon)).shotlist.flatMap(s => s.lines.map(l => l.text));
  // The scene has arrived: until then the page can't be used, and its script box folds when it does.
  const ready = async p => { await p.waitForFunction(() => { const s = document.getElementById('scene'); return s && !s.hidden && !s.inert && document.getElementById('text').value }); await wait(200) };
  const G = {
    // The same cartoon and the same scene on a laptop and a phone. Nobody's words may vanish without a word about it.
    async devices() {
      const a = await person(), b = await person(390, 844);
      for (const p of [a, b]) { await p.goto(base + '/#project/' + seed.cartoon); await line(0)(p).waitFor() } await wait(800);
      await line(0)(a).fill('From the laptop.'); ok('the laptop saves its line', await until(async () => (await lines())[0] === 'From the laptop.'), await lines());
      await line(1)(b).fill('From the phone.'); await wait(4000); const now = await lines(), said = await body(b);
      ok('the phone, which had the older version, does not wipe the laptop’s line', now[0] === 'From the laptop.', now);
      ok('the phone’s line is saved, or it says why not', now[1] === 'From the phone.' || /newer version|changed on another/i.test(said), [now, said.slice(0, 200)]);
      ok('and its words are still on its screen', await line(1)(b).inputValue() === 'From the phone.', await line(1)(b).inputValue());
      for (const p of [a, b]) { await p.goto(base + '/device'); await p.goto(base + '/#scene/' + scene); await ready(p); await unfold(p.locator('#scriptBox')) }
      await a.locator('#text').fill('KEEPER: Laptop words.\nGULL: Yes.'); await until(async () => (await api('/api/scenes/' + scene)).text.includes('Laptop words'));
      await b.locator('#text').fill('KEEPER: Phone words.\nGULL: Yes.'); ok('the older scene is refused and says so', await until(async () => /changed on another device/.test(await b.locator('#saved').innerText())), await b.locator('#saved').innerText());
      await b.getByRole('button', { name: 'Keep mine' }).click(); ok('Keep mine keeps the phone’s', await until(async () => (await api('/api/scenes/' + scene)).text.includes('Phone words')));
      ok('no script errors on either', !a.errs.length && !b.errs.length, [a.errs, b.errs]);
    },
    // Every install restarts the Studio. Whatever is typed or recorded in those seconds has to arrive afterwards.
    async restart() {
      const p = await person(), off = path.join(box, 'off'), away = async f => { fs.writeFileSync(off, ''); await until(async () => { try { await fetch(base + '/login', { signal: AbortSignal.timeout(400) }); return false } catch { return true } }, 6); await f(); await wait(2500); fs.unlinkSync(off); await until(() => fetch(base + '/login').then(() => true), 10) };
      await p.goto(base + '/#project/' + seed.cartoon); await line(0)(p).waitFor(); await wait(700);
      await away(async () => { await line(0)(p).fill('Typed while it was away.'); await wait(1500); ok('cartoon: the page doesn’t claim it is saved', !/^Saved/.test(await p.locator('#sbSaved').innerText()), await p.locator('#sbSaved').innerText()) });
      ok('cartoon: the words arrive by themselves', await until(async () => (await lines())[0] === 'Typed while it was away.', 25), await lines());
      const rec = p.locator('[data-rec]').first(); await rec.scrollIntoViewIfNeeded(); await rec.click(); await p.locator('.rec').waitFor(); await wait(2000);
      await away(async () => { await p.locator('.rec').click(); ok('a recording that can’t be sent is offered as a file', await until(async () => /download|save.*file|keep.*recording/i.test(await body(p)) && /not saved|wasn.t saved/i.test(await body(p)), 12), (await body(p)).slice(-500)) });
      await p.goto(base + '/device'); await p.goto(base + '/#scene/' + scene); await ready(p); await unfold(p.locator('#scriptBox'));
      await away(async () => { await p.locator('#text').fill('KEEPER: Written while it was away.\nGULL: Good.'); await wait(2500); ok('scene: the page says that it isn’t saved yet', /Not saved/.test(await p.locator('#saved').innerText()), await p.locator('#saved').innerText()) });
      ok('scene: the words arrive by themselves', await until(async () => (await api('/api/scenes/' + scene)).text.includes('Written while it was away'), 25), await p.locator('#saved').innerText());
      ok('no script errors', !p.errs.length, p.errs);
    },
    // Names and lines somebody may well type. They come back as typed, everywhere, and never as part of the page.
    // The microphone gives nothing (another app has it, or Stop came first): she is told so, nothing empty is sent or offered to keep.
    async mic() {
      for (const [what, first] of [['', ''], [' but the start of its file', '1a45dfa39f4286810142f7810142f2810442f381084282847765626d42878104428581021853806701ffffffffffffff1549a96699'.padEnd(220, '0')]]) {      // a phone sent 110 bytes: a recorder with nothing to record still opens its file
      const p = await person(), sent = []; await p.addInitScript(h => { window.vpFirst = new Uint8Array((h.match(/../g) || []).map(x => parseInt(x, 16))) }, first); p.on('request', q => /\/(record|upload)\b/.test(new URL(q.url()).pathname) && sent.push(q.url()));
      await p.addInitScript(() => { window.MediaRecorder = class extends EventTarget { constructor() { super(); this.state = 'inactive'; this.mimeType = 'audio/webm' } start() { this.state = 'recording' } stop() { this.state = 'inactive'; setTimeout(() => { this.ondataavailable?.({ data: new Blob([window.vpFirst]) }); this.onstop?.() }, 50) } static isTypeSupported() { return true } } });
      await p.goto(base + '/#project/' + seed.cartoon); await p.locator('[data-rec]').first().click(); await p.locator('.rec').waitFor(); await wait(600); await p.locator('.rec').click();
      ok(`a line without any sound${what}: the page says to check the microphone`, await until(() => p.getByText(/microphone didn’t send any sound/).first().isVisible(), 8), await p.locator('#sbSaved').innerText()); ok('and offers no empty recording to keep', !await p.locator('#project .line-copy').count() && !sent.length, sent);
      ok('and it can be recorded again', await until(() => p.locator('[data-rec]').first().isEnabled(), 8));
      await p.goto(base + '/device'); await p.goto(base + '/#scene/' + scene); await until(() => p.locator('#sceneScript .sl').count()); await p.locator('#scene [data-go=rehearse]').click(); if (!await p.locator('#mode').isVisible()) await p.locator('#runSettings summary').click(); await p.locator('#mode').selectOption('tap'); await p.locator('#rec').selectOption('yes'); await p.locator('#start').click();
      await until(() => p.evaluate(() => /KEEPER/i.test(document.getElementById('who').textContent)), 15); for (let k = 0; k < 8 && !await p.locator('#start').isVisible(); k++) { await p.keyboard.press('Space'); await wait(700) }
      ok(`a run without any sound${what} says so too`, await until(() => p.locator('#result').getByText(/microphone didn’t send any sound/).isVisible(), 20), await p.locator('#result').innerText()); ok('and sends nothing empty', !sent.length, sent); ok('no script errors without a microphone', !p.errs.length, p.errs); await p.context().close() }
    },
    async odd() {
      const p = await person(), W = ['Zoë & Mia’s 100% “REAL” <b>story</b> 🎬', '"/><img src=x onerror="window.hit=1">', 'صباح الخير — 今日は — ñandú', 'a'.repeat(60), '{{title}} ${name} \\n %s'];
      for (const [n, t] of W.entries()) {
        const mk = await (await post('/api/make/new', { title: t })).json(), info = await api('/api/make/' + mk.id);
        const r = await (await post(`/api/make/${mk.id}/board`, { revision: info.revision, shots: [{ who: ['keeper', 'gull'], where: 'bg', bg: 'harbor', framing: 'full', prompt: t, lines: [{ who: 'keeper', text: t }] }] })).json();
        const sc = await (await post('/api/scenes', { title: t, text: 'KEEPER: ' + t + '\nGULL: Fine.', me: 'KEEPER' })).json(); ok(`${n + 1}: it can be saved`, mk.id && r.board && sc.id, [mk, r.error, sc]);
        const same = s => s.replace(/\s+/g, ' ').trim();
        await p.goto(base + '/device'); await p.goto(base + '/#project/' + mk.id); await line(0)(p).waitFor(); ok(`${n + 1}: the line comes back as typed`, same(await line(0)(p).inputValue()) === same(t), await line(0)(p).inputValue());
        ok(`${n + 1}: so does the title`, same(await p.locator('#pjTitle').inputValue()) === same((await api('/api/make/' + mk.id)).title) && same(t).startsWith(same(await p.locator('#pjTitle').inputValue())), await p.locator('#pjTitle').inputValue());
        for (const u of ['/#home', '/#make', '/#scenes', '/#scene/' + sc.id, '/#activity', '/projects']) { await p.goto(base + '/device'); await p.goto(base + u); await wait(600); await p.evaluate(scan); const out = (await p.evaluate(() => vpScan(false))).filter(f => /sideways|off the side|covered/.test(f.kind)); if (out.length || await p.evaluate(() => window.hit)) ok(`${n + 1}: ${u} stays in shape`, false, [out.slice(0, 3), await p.evaluate(() => window.hit)]) }
      }
      ok('nothing typed was ever run as code', !await p.evaluate(() => window.hit)); ok('no script errors', !p.errs.length, p.errs);
    },
    // Anything that can be pressed gets pressed, in an order nobody planned (but the same each time). Then: no errors, and nothing stuck.
    async press() {
      let s = +(process.env.VP_LUCK || 7); const luck = n => (s = s * 16807 % 2147483647) % n;
      const p = await person(), stuck = [], missed = []; let count = 0; p.on('dialog', d => (d.type() === 'beforeunload' ? d.accept() : d.dismiss()).catch(() => { }));
      for (const u of ['/#home', '/#scene/' + scene, '/#project/' + seed.cartoon, '/#library', '/#take/' + seed.takes.a, '/projects#' + seed.projects['Spring show'], '/edit?edit=' + seed.edit, '/academy']) {
        await p.goto(base + '/device'); await p.goto(base + u); await wait(1500); const before = p.errs.length, trail = [];
        for (let k = 0; k < 28; k++) {
          const r = luck(100000); let did;
          if (hands) {
            did = await p.evaluate(r => { document.querySelectorAll('[data-hand]').forEach(e => delete e.dataset.hand); const top = [...document.querySelectorAll('dialog[open]')].pop() || document, c = [...top.querySelectorAll('button,summary,select,input[type=checkbox],textarea,input[type=text]')].filter(e => e.checkVisibility() && !e.disabled && !e.closest('[inert]') && !/delete|record|take me out|file/i.test(e.textContent + (e.type || '') + (e.ariaLabel || ''))); if (!c.length) return null; const e = c[r % c.length]; e.dataset.hand = 1; return { what: e.tagName + ' ' + (e.type || ''), n: (e.ariaLabel || e.textContent || e.id).trim().slice(0, 40), to: e.tagName === 'SELECT' ? r % e.options.length : 0 } }, r).catch(() => null);
            if (did) { const e = p.locator('[data-hand]').first(); try { if (/^SELECT/.test(did.what)) await e.selectOption({ index: did.to }, { timeout: 1500 }); else { await e.click({ timeout: 1500 }); if (/text/i.test(did.what)) await p.keyboard.type(' x') } } catch (x) { missed.push(u + ' ' + did.n) } did = did.n }
          } else did = await p.evaluate(r => { const top = [...document.querySelectorAll('dialog[open]')].pop() || document, c = [...top.querySelectorAll('button,summary,select,input[type=checkbox],textarea,input[type=text]')].filter(e => e.checkVisibility() && !e.disabled && !e.closest('[inert]') && !/delete|record|take me out|file/i.test(e.textContent + (e.type || '') + (e.ariaLabel || ''))); if (!c.length) return null; const e = c[r % c.length], n = (e.ariaLabel || e.textContent || e.id).trim().slice(0, 40); if (e.tagName === 'SELECT') { e.selectedIndex = r % e.options.length; e.dispatchEvent(new Event('change', { bubbles: true })) } else if (/TEXT/i.test(e.tagName + e.type)) { e.focus(); e.value += ' x'; e.dispatchEvent(new Event('input', { bubbles: true })) } else e.click(); return n }, r).catch(() => 'moved on');
          trail.push(did); count++; await wait(110); if (p.errs.length > before) break;
          if (!p.url().startsWith(base)) break;
        }
        await wait(1500); if (p.errs.length > before) ok(`pressing about on ${u}`, false, [p.errs.slice(before), trail.slice(-6)]);
        if (await p.locator('dialog[open]').count()) { await p.keyboard.press('Escape'); await wait(400); if (await p.locator('dialog[open]').count()) stuck.push(u + ' ' + await p.locator('dialog[open]').last().innerText().then(t => t.slice(0, 80))) }
      }
      ok(`${count} things pressed without a script error`, !p.errs.length, p.errs.slice(0, 4)); ok('every window that opened closes with Esc', !stuck.length, stuck);
      if (missed.length) console.log('NOTE [people] could not be pressed by hand (it moved, changed or was behind something):', missed.length, missed.slice(0, 12).join(' | '));
      ok('the Studio still has everything', (await api('/api/make')).some(c => c.id === seed.cartoon) && (await api('/api/scenes')).some(c => c.id === scene) && (await api('/api/takes')).length >= 3);
    },
    // She presses something, the answer is slow, and she is already somewhere else. Nothing may land on the wrong item.
    async leave() {
      const make = async t => { const m = await (await post('/api/make/new', { title: t })).json(), d = await api('/api/make/' + m.id); await post(`/api/make/${m.id}/board`, { revision: d.revision, shots: [{ who: ['gull'], where: 'bg', bg: 'harbor', framing: 'full', prompt: '', lines: [{ who: 'gull', text: t + ' line.' }] }] }); return m.id };
      const other = await make('Quiet harbor'), otherScene = seed.scenes['Robot at the bus stop'], STAY = 'main section:not([hidden]) button';
      // Several windows share the work, each with its own slow connection: every button gets its turn. (Every few buttons once hid a bug behind the one that was left out.)
      const window_ = async () => { const p = await person(); p.slow = 0; p.on('dialog', d => (d.type() === 'beforeunload' ? d.accept() : d.dismiss()).catch(() => { })); await p.route(u => u.pathname.startsWith('/api/') && u.pathname !== '/api/jobs', async r => { const w = p.slow; if (w) await wait(w); await r.continue().catch(() => { }) }); return p }, lanes = await Promise.all([0, 1, 2, 3].map(window_));
      const words = p => p.evaluate(() => [...document.querySelectorAll('main section:not([hidden]) input:not([type=file]):not([type=range]),main section:not([hidden]) textarea,main section:not([hidden]) h1,main section:not([hidden]) h2')].filter(e => e.checkVisibility()).map(e => (e.id || e.className) + '=' + (e.value ?? e.textContent).trim()).join('\n'));
      const buttons = (p, k) => p.evaluateHandle(([k, sel]) => { const seen = new Set(), a = [...document.querySelectorAll(sel)].filter(e => { const t = e.id || e.textContent.trim() || e.getAttribute('aria-label'); if (!e.checkVisibility() || e.disabled || /delete|record|take me out/i.test(e.textContent) || seen.has(t)) return false; seen.add(t); return true }); const names = a.map(e => e.id || e.textContent.trim() || e.getAttribute('aria-label')); return k === null ? names : a[names.indexOf(k)] }, [k, STAY]);
      for (const [from, to, file, wants] of [['/#project/' + seed.cartoon, '/#project/' + other, '/api/make/' + other, 'Quiet harbor line.'], ['/#scene/' + scene, '/#scene/' + otherScene, '/api/scenes/' + otherScene, 'Robot at the bus stop'], ['/#take/' + seed.takes.a, '/#take/' + seed.takes.b, null, ''], ['/projects#' + seed.projects['Spring show'], '/projects#' + seed.projects['Park film'], null, 'Park film']]) {
        for (const p of lanes) await p.goto(base + '/device').then(() => p.evaluate(() => sessionStorage.clear()));      // a project opened by an earlier press shows only its own things
        const first = lanes[0]; first.slow = 0; await first.goto(base + '/device'); await first.goto(base + to); await wait(1800); const clean = await words(first), kept = file && JSON.stringify(await api(file)); let tried = 0; ok(to.split('/')[1] + ': the other one shows its own words', clean.includes(wants) && clean.length > 5, clean);
        // A window each has its own copy of what is being left: four of them changing one cartoon would only test that they notice each other.
        for (const p of lanes) p.from = from.includes('project') ? '/#project/' + (await (await post(`/api/make/${seed.cartoon}/copy`, { revision: (await api('/api/make/' + seed.cartoon)).revision, title: 'Left early' })).json()).id : from.includes('scene') ? '/#scene/' + (await (await post('/api/scenes', { text: (await api('/api/scenes/' + scene)).text, title: 'Left early', me: 'KEEPER' })).json()).id : from;
        for (const [where, name] of [[to, 'the next one shows only its own things'], ...(to[1] === '#' ? [['/#home', 'Home stays Home']] : [])]) {
        await first.goto(base + '/device'); await first.goto(base + first.from); await wait(1500); const turns = await (await buttons(first, null)).jsonValue(), n = turns.length, late = [], none = []; tried = 0;
        await Promise.all(lanes.map(async p => { for (let k; (k = turns.shift()) !== undefined;) {
          p.slow = 0; await p.goto(base + '/device'); await p.goto(base + p.from); await wait(1100);
          const h = await until(async () => (await buttons(p, k)).asElement(), 4); if (!h) { none.push(k); continue } const said = (await h.innerText()).trim().slice(0, 40) || k;
          p.slow = 900; const errs = p.errs.length; await h.click({ timeout: 1200 }).catch(() => { }); await wait(120); for (let z = 0; z < 3 && await p.locator('dialog[open]').count(); z++) { await p.keyboard.press('Escape'); await wait(80) }
          await p.evaluate(u => { location.hash = u }, where.split('#')[1]); await wait(300); const leave = p.locator('dialog[open] button').filter({ hasText: /Save and continue|Discard/ }).first(); if (await leave.count()) await leave.click().catch(() => { });
          if (await p.getByText('Finish this first').count()) { tried++; if (!p.url().endsWith(p.from)) ok(from + ': told to finish first, and stays there', false, p.url()); continue }      // a performance is running: that is the promise
          if (!where.startsWith(new URL(p.url()).pathname + '#')) { p.slow = 0; tried++; continue }      // it opened another page of the Studio, as a link does
          p.slow = 0; tried++; if (where !== to) { await wait(4000); const at = await p.evaluate(() => [location.hash, ...[...document.querySelectorAll('main>section:not([hidden]),main section.place:not([hidden])')].filter(e => e.checkVisibility()).map(e => e.id)]); if (at[0] !== '#home' || !at.includes('home') || at.length > 2 || p.errs.length > errs) late.push([said, at, p.errs.slice(errs)]); continue }
          const same = await until(async () => await words(p) === clean, 8); await wait(1100); const now = await words(p);
          if (!same || now !== clean || p.errs.length > errs) late.push([said, p.errs.slice(errs), now.split('\n').filter(x => !clean.includes(x)).slice(0, 3), clean.split('\n').filter(x => !now.includes(x)).slice(0, 3)]);
        } }));
        ok(`${from.split('/')[1]}: whatever was pressed before, ${name}`, !late.length, late);
        if (file) ok(to.split('/')[1] + ': nothing pressed before changed the other one', JSON.stringify(await api(file)) === kept); ok(`${from.split('/')[1]}: every button (${tried} of ${n}) pressed and left at once`, tried > 0 && none.length <= Math.max(1, n / 3), none); if (none.length) console.log('NOTE [people] an earlier press used these up:', none.join(' | ').slice(0, 200)) }
      }
      // The same for what is deleted or started with a name: the answer comes when she is somewhere else, and she stays there.
      const q = await window_(), own = async t => (await (await post('/api/scenes', { text: (await api('/api/scenes/' + scene)).text, title: t, me: 'KEEPER' })).json()).id, gone = await own('Goes away'), stays = await own('Stays open'), toon = await make('Goes away'), left = '/#scene/' + stays;
      const late = async (name, at, press, sure) => { q.slow = 0; await q.goto(base + '/device'); await q.goto(base + at); await wait(1300); await q.evaluate(() => document.querySelectorAll('details').forEach(d => d.open = true)); q.slow = 1500; await q.locator(press).click(); await sure(); await wait(100); await q.evaluate(u => { location.hash = u }, left.slice(1)); q.slow = 0; await wait(5000);
        const v = await q.evaluate(() => [location.hash, document.querySelector('#title').value, document.querySelector('#scene').checkVisibility()]); ok(name + ' and gone at once: she stays where she went', v[0] === left.slice(1) && v[1] === 'Stays open' && v[2], v) };
      const yes = t => () => q.locator('dialog[open]').getByRole('button', { name: t }).click();
      const both = async f => { try { await f() } catch (e) { ok('late answers can be tried', false, e.message.split('\n')[0]) } };
      await both(async () => { await late('a scene deleted', '/#scene/' + gone, '#delScene', yes('Delete scene')); await q.locator('#title').fill('Stays open and saved'); ok('and what she writes there is still saved', await until(async () => (await api('/api/scenes/' + stays)).title === 'Stays open and saved', 10)) });
      await post('/api/scenes', { ...(await api('/api/scenes/' + stays)), title: 'Stays open' });
      await both(() => late('a cartoon deleted', '/#project/' + toon, '#pjDelete', yes('Delete cartoon'))); await both(() => late('a take deleted', '/#take/' + seed.takes.c, '#tkDelete', yes('Delete take'))); await both(() => late('a cartoon started', '/#make', '#newProj', async () => { await q.locator('dialog[open] input').fill('Brand new'); await yes('Start cartoon')() }));
      for (const p of lanes) ok('no script errors', !p.errs.length, p.errs);
    },
    // From one box straight into the next, as everybody fills in a page: what she types there has to land there. A page that draws itself
    // again when the first box is done takes the second one away under her hand. The same for a button pressed right after typing.
    async next() {
      const pages = [['/#scene/' + scene], ['/#project/' + seed.cartoon], ['/#library'], ['/#take/' + seed.takes.a], ['/projects#' + seed.projects['Spring show'], '#editProject'], ['/projects', '#newProject'], ['/academy'], ...['cut', 'titles', 'sound', 'media'].map(t => ['/edit?edit=' + seed.edit, `.tool-tabs [data-show=${t}]`])], lost = []; let tried = 0, pressed = 0;
      const Q = `[...document.querySelectorAll('input,textarea')].filter(e=>e.checkVisibility()&&!e.disabled&&!e.readOnly&&!e.closest('[inert],dialog')&&/^(text|number|textarea)$/.test(e.type))`;
      await Promise.all(pages.map(async ([url, first]) => {
        const p = await person(), back = async () => { await p.goto(base + '/device'); await p.goto(base + url); await wait(url.startsWith('/edit') ? 2600 : 1300); if (first) { await p.locator(first).click(); await wait(400) } if (first?.includes('titles')) for (const id of ['#addTitle', '#addCaption']) { await p.locator('#playhead').evaluate(e => { e.value = 0; e.dispatchEvent(new Event('input', { bubbles: true })) }); await p.locator(id).click(); await wait(300) } await p.evaluate(() => document.querySelectorAll('main details').forEach(d => d.open = true)); await wait(300) };
        await back(); const n = Math.min(await p.evaluate(Q + '.length'), 14);
        for (let i = 0; i < n - 1; i++) {
          const a = await p.evaluateHandle(`${Q}[${i}]`), b = await p.evaluateHandle(`${Q}[${i + 1}]`); if (!a.asElement() || !b.asElement()) break; const name = await b.evaluate(e => e.getAttribute('aria-label') || e.labels?.[0]?.innerText.trim().slice(0, 40) || e.id || e.placeholder.slice(0, 30));
          const word = async (h, k) => await h.evaluate(e => e.type === 'number') ? String(k) : 'Word' + k;
          try {
            await a.asElement().click({ timeout: 2500 }); await p.keyboard.press('Control+A'); await p.keyboard.type(await word(a, 1)); await b.evaluate(e => e.scrollIntoView({ block: 'center' })); const r = await b.asElement().boundingBox(), w = await word(b, 2); await p.mouse.click(r.x + r.width / 2, r.y + r.height / 2); await wait(250); await p.keyboard.press('Control+A'); await p.keyboard.type(w); await wait(500); tried++;
            const at = await p.evaluate(() => { const e = document.activeElement; return [e.value, e.getAttribute('aria-label') || e.labels?.[0]?.innerText.trim().slice(0, 40) || e.id || e.placeholder?.slice(0, 30)] }); if (at[1] !== name || at[0] !== w) lost.push([url, first || '', name, at]);
          } catch (e) { lost.push([url, name, e.message.slice(0, 80)]) }
        }
        await p.context().close(); if (p.errs.length) lost.push([url, p.errs.slice(0, 2)]);
      }));
      ok(`what she types in the next box lands there (${tried} pairs of boxes)`, !lost.length && tried > 25, [tried, ...lost]);
      for (const slow of [0, 1600]) {      // a new title, and at once a line of the storyboard: both are kept, however long the title takes
        const p = await person(); await p.route('**/api/make/*/script', async r => { await wait(slow); await r.continue() }); await p.goto(base + '/#project/' + seed.cartoon); await line(0)(p).waitFor(); await wait(600); await p.locator('#pjTitle').click(); await p.keyboard.press('Control+A'); await p.keyboard.type('Lamp ' + slow); await line(0)(p).scrollIntoViewIfNeeded(); await line(0)(p).click(); await p.keyboard.press('Control+A'); await p.keyboard.type('Line ' + slow);
        const now = async () => { const m = await api('/api/make/' + seed.cartoon); return [m.title, m.shotlist[0].lines[0].text] }; ok(`a title and the line typed right after it are both kept (${slow} ms)`, await until(async () => (await now()).join() === `Lamp ${slow},Line ${slow}`, 12), [await now(), await p.locator('#sbSaved').innerText()]); await p.context().close() }
      const p = await person(); await p.goto(base + '/edit?edit=' + seed.edit); await wait(2600); await p.locator('.tool-tabs [data-show=titles]').click(); await p.locator('#playhead').evaluate(e => { e.value = 0; e.dispatchEvent(new Event('input', { bubbles: true })) }); await p.locator('#addTitle').click(); await p.getByLabel('Text 1 words').click(); await p.keyboard.type('!'); const r = await p.getByRole('button', { name: 'Whole edit' }).boundingBox();
      await p.mouse.move(r.x + r.width / 2, r.y + r.height / 2); await p.mouse.down(); await wait(90); await p.mouse.up(); await wait(500); ok('and a button pressed right after typing is pressed', await p.locator('#textItems').getByLabel('Shows for (s)').inputValue() === '6', await p.locator('#textItems').getByLabel('Shows for (s)').inputValue());
    },
    // The jobs strip and its notice: what is said about a job, and that nothing is left under it.
    // She presses, and just then the page redraws itself. The press still counts, and the page goes on by itself afterwards.
    async held() {
      const none = { waiting: [], running: [], failed: [], done: [], finished: [] }, row = (id, show, open, more) => ({ id, kind: 'editor_export', label: show, show, open, created: new Date().toISOString(), usual_s: 300, gone_s: 5, ...more }), film = row('h-film', 'Film: Boat cut', '/edit?edit=x&film=1', { finished: new Date().toISOString() }), more = row('h-more', 'Film: Second cut', '/edit?edit=y&film=1', { finished: new Date().toISOString() }), going = row('h-going', 'Film: Third cut', '/edit?edit=z');
      const answer = { here: { ...none, running: [going] }, rog: { ...none, available: true, rog_seen: true, rog_age: '1 min' } }, p = await person(), cleared = []; await p.route('**/api/jobs', r => r.fulfill({ json: answer })); await p.route('**/api/jobs/clear-finished', r => { cleared.push(1); answer.here = { ...answer.here, done: [] }; return r.fulfill({ json: { ok: true, cleared: 1 } }) });
      const hold = async (what, during) => { await what.waitFor({ timeout: 20000 }); await what.scrollIntoViewIfNeeded(); await wait(300); const q = await what.boundingBox(); await p.mouse.move(q.x + q.width / 2, q.y + q.height / 2); await p.mouse.down(); await during(); await wait(500); await p.mouse.up(); await wait(900) }, asked = () => p.waitForResponse(r => /\/api\/jobs$/.test(r.url()), { timeout: 40000 });
      answer.here = { ...answer.here, done: [film] }; await p.goto(base + '/#home'); await hold(p.locator('[data-clearall]'), asked); ok('Clear all finished is heard while the list redraws', cleared.length === 1, cleared.length); ok('and the list goes on: nothing finished is left', await until(async () => !await p.locator('[data-clearall]').count(), 5));
      await p.goto(base + '/#library'); await p.reload(); const strip = p.getByRole('link', { name: 'See all' }).first(), text = () => p.evaluate(() => document.querySelector('.vp-jobs')?.innerText || ''); await strip.waitFor({ timeout: 20000 }); const was = await text(); ok('the strip counts on by itself', await until(async () => await text() !== was, 6), was); await hold(strip, () => wait(2300)); ok('See all is heard while the strip counts', p.url().endsWith('#activity'), p.url());
      await p.goto(base + '/#library'); await p.reload(); await wait(2500); answer.here = { ...answer.here, done: [film, more, { ...going, finished: new Date().toISOString() }], running: [row('h-next', 'Film: Fourth cut', '/edit?edit=w')] }; const news = t => p.locator('.vp-job-news>div', { hasText: t }); await news('Third cut').waitFor({ timeout: 20000 });
      answer.here = { ...answer.here, done: [...answer.here.done, row('h-next', 'Film: Fourth cut', '/edit?edit=w', { finished: new Date().toISOString() })], running: [row('h-last', 'Film: Fifth cut', '/edit?edit=v')] }; await hold(news('Third cut').getByRole('button', { name: 'Dismiss' }), asked);
      ok('Dismiss is heard while another film is announced', await until(async () => !await news('Third cut').count() && await news('Fourth cut').count() === 1, 5), await p.locator('.vp-job-news').innerText()); ok('no script errors', !p.errs.length, p.errs); await p.context().close();
    },
    // The Library fetches its lists again by itself. What she starts while that answer is on its way is not swept away by it.
    async library() {
      const none = { waiting: [], running: [], failed: [], done: [], finished: [] }, jobs = { here: { ...none, running: [{ id: 'l-going', kind: 'editor_export', label: 'Film: Third cut', show: 'Film: Third cut', open: '/edit?edit=z', created: new Date().toISOString(), usual_s: 300, gone_s: 5 }] }, rog: { ...none, available: true, rog_seen: true, rog_age: '1 min' } };
      const nova = { key: 'nova', name: 'Nova', size: 'teen', rounds: [], ready: true, state: 'ready', image: '', look: 'a tall girl', voice: 'a warm voice' }, p = await person(), kept = []; let hold = false, asked = 0, answers = []; await p.route('**/api/jobs', r => r.fulfill({ json: jobs }));
      await p.route('**/api/library', async r => { const x = await r.fetch(), d = await x.json(); d.characters = [...d.characters, { ...nova }]; if (hold) { asked++; await new Promise(go => answers.push(go)) } await r.fulfill({ json: d }) });
      await p.route('**/api/library/character-edit', r => { const b = r.request().postDataJSON(); kept.push(b.look); nova.look = b.look; return r.fulfill({ json: { ok: true } }) });
      const open = () => p.evaluate(() => document.querySelector('details[data-k="c:nova"]')?.open), onItsWay = async () => { asked = 0; hold = true; return until(async () => asked > 0, 25) }, arrives = async () => { hold = false; answers.splice(0).forEach(go => go()); await wait(1200) };
      await p.goto(base + '/#library'); const card = p.locator('details[data-k="c:nova"]>summary'), box = p.locator('[data-clook="nova"]'); await card.waitFor({ timeout: 20000 }); await wait(500);
      ok('the Library asks again by itself', await onItsWay()); await card.scrollIntoViewIfNeeded(); await wait(200); const q = await card.boundingBox(); await p.mouse.move(q.x + 40, q.y + q.height / 2); await p.mouse.down(); await arrives(); await p.mouse.up(); await wait(500); ok('a press is heard while the lists are fetched again', await open() === true, await open());
      if (!await open()) await card.click(); ok('it asks again by itself once more', await onItsWay()); await box.click(); await p.keyboard.press('Control+A'); await p.keyboard.type('a girl in a red'); nova.name = 'Nova Star'; await arrives(); await p.keyboard.type(' raincoat');
      ok('words she types while the lists are fetched again stay', await box.inputValue() === 'a girl in a red raincoat', await box.inputValue()); ok('and she is still in the box', await box.evaluate(e => e === document.activeElement)); await wait(9000); ok('also when the next one is due', await box.inputValue() === 'a girl in a red raincoat' && await box.evaluate(e => e === document.activeElement), await box.inputValue());
      await box.evaluate(e => e.blur()); ok('her words are saved when she leaves the box', await until(async () => kept.at(-1) === 'a girl in a red raincoat', 5), kept); ok('and the lists go on by themselves', await until(async () => /Nova Star/.test(await card.innerText()), 25), await card.innerText()); ok('with her words in them', await box.inputValue() === 'a girl in a red raincoat', await box.inputValue()); ok('no script errors', !p.errs.length, p.errs); await p.context().close();
    },
    async notices() {
      const none = { waiting: [], running: [], failed: [], done: [] }, jobs = (here = {}, rog = {}) => ({ here: { ...none, ...here }, rog: { ...none, finished: [], available: true, rog_seen: false, rog_age: '2 h', ...rog } });
      const p = await person(); let answer = jobs(); await p.route('**/api/jobs', r => r.fulfill({ json: answer })); await p.route('**/api/editor/export', r => r.fulfill({ json: { id: 'j-film', where: 'here', label: 'Film' } }));
      const said = () => p.evaluate(() => [...document.querySelectorAll('.vp-job-news>div')].map(e => e.innerText.replace(/\s+/g, ' ').trim()));
      await p.goto(base + '/edit'); await wait(2500); const film = { id: 'j-film', kind: 'editor_export', label: 'Film', show: 'Film: Boat cut', open: '/edit?edit=x&film=1', finished: new Date().toISOString() };
      answer = jobs({ done: [film] }); await p.evaluate(() => fetch('/api/editor/export', { method: 'POST', body: '{}' })); ok('a job that was done before the page looked is still announced', await until(async () => (await said()).some(t => /Ready: Film: Boat cut/.test(t)), 8), await said());
      const cards = ['a', 'b', 'c', 'd'].map(n => ({ id: 'j-' + n, kind: 'take_card', label: 'Check card: ' + n, show: 'Check card: ' + n, open: '/#take/' + n, clip: n, finished: new Date().toISOString() }));
      answer = jobs({ waiting: cards, done: [film] }); await p.evaluate(() => dispatchEvent(new Event('focus'))); await p.reload(); await wait(2500); answer = jobs({ done: [film, ...cards] }); await p.reload(); await wait(2500); ok('and four check cards don’t push the film out of sight', (await said()).some(t => /Film: Boat cut/.test(t)), await said()); await p.context().close();
      for (const [w, h] of [[390, 844], [1366, 768]]) for (const at of ['/#make', '/#library', '/projects']) {
        const q = await person(w, h); await q.route('**/api/jobs', r => r.fulfill({ json: jobs({}, { waiting: [{ id: 7, kind: 'say', label: 'Lantern keeper voices', show: 'Lantern keeper voices and lines', age: '5 s', age_s: 5, est: '4 min', est_min: 4 }] }) })); await q.goto(base + at); await q.locator('.vp-laptop button').first().waitFor({ timeout: 9000 }).catch(() => { }); await wait(500);
        const under = await q.evaluate(async () => { const box = document.querySelector('.vp-laptop>div'); if (!box) return 'the notice never came'; const top = () => box.getBoundingClientRect().top, bad = []; for (const e of document.querySelectorAll('main button,main a[href]')) { if (!e.checkVisibility() || e.closest('[inert]')) continue; e.scrollIntoView({ block: 'center', behavior: 'instant' }); const r = e.getBoundingClientRect(), b = box.getBoundingClientRect(); if (r.bottom > b.top + 2 && r.right > b.left && r.left < b.right && r.top < b.bottom) bad.push(e.innerText.trim().slice(0, 30) || e.id) } return bad.join(', ') });
        ok(`nothing stays under the notice about Dad’s Laptop on ${at} (${w} wide)`, !under, under); await q.context().close();
      }
    },
    // A window that has to wait for an answer first: by the time it opens she may be in another window, or somewhere else.
    // It has to open at once or not at all. Every button of every page gets its turn, and Esc closes whatever it opened.
    async windows() {
      const pages = ['/#home', '/#scenes', '/#scene/' + scene, '/#takes', '/#take/' + seed.takes.a, '/#make', '/#project/' + seed.cartoon, '/#library', '/projects#' + seed.projects['Spring show'], '/edit?edit=' + seed.edit, '/academy'], SEL = 'button:not(.vp-look)';
      const lanes = await Promise.all([0, 1, 2, 3].map(async () => { const p = await person(); p.slow = 0; p.on('dialog', d => (d.type() === 'beforeunload' ? d.accept() : d.dismiss()).catch(() => { })); await p.route(u => u.pathname.startsWith('/api/') && u.pathname !== '/api/jobs', async r => { if (p.slow) await wait(p.slow); await r.continue().catch(() => { }) }); return p }));
      const names = p => p.evaluate(sel => { const seen = new Set(); document.querySelectorAll('details').forEach(d => d.open = true); return [...document.querySelectorAll(sel)].filter(e => { const t = e.id || e.textContent.trim() || e.ariaLabel; if (!e.checkVisibility() || e.disabled || e.closest('dialog,[inert]') || /delete|record|take me out/i.test(e.textContent + (e.ariaLabel || '')) || seen.has(t)) return false; seen.add(t); return true }).map(e => e.id || e.textContent.trim() || e.ariaLabel) }, SEL);
      const open = p => p.evaluate(() => [...document.querySelectorAll('dialog[open]')].filter(d => [...d.querySelectorAll('button')].filter(b => b.checkVisibility()).length !== 1).map(d => d.innerText.trim().replace(/\s+/g, ' ').slice(0, 50)));      // a notice with one button may come at any time
      const turns = [], late = [], stuck = []; for (const u of pages) { const p = lanes[0]; await p.goto(base + '/device'); await p.goto(base + u); await wait(u.startsWith('/edit') ? 2500 : 1300); for (const k of await names(p)) turns.push([u, k]) }
      const all = turns.length; let tried = 0, windows = 0;
      await Promise.all(lanes.map(async p => { for (let t; (t = turns.shift());) {
        const [u, k] = t, press = async () => { await p.goto(base + '/device').catch(() => { }); await p.goto(base + u); await wait(u.startsWith('/edit') ? 2200 : 900); await names(p); const h = (await p.evaluateHandle(([k, sel]) => [...document.querySelectorAll(sel)].find(e => e.checkVisibility() && !e.disabled && !e.closest('dialog') && (e.id || e.textContent.trim() || e.ariaLabel) === k), [k, SEL])).asElement(); if (!h) return false; p.slow = 700; await h.click({ timeout: 1200 }).catch(() => { }); await wait(150); return true };
        p.slow = 0; if (!await press()) continue; tried++;
        if ((await open(p)).length) { windows++; await p.keyboard.press('Escape'); await wait(400); if ((await open(p)).length) stuck.push([u, k, await open(p)]); p.slow = 0; continue }
        const look = p.locator('.vp-look').first(); if (!p.url().endsWith(u) || !await look.isVisible().catch(() => false)) { p.slow = 0; continue }
        await look.click({ timeout: 1000 }).catch(() => { }); if (!await p.locator('.vp-look-pop[open]').count()) { p.slow = 0; continue }
        await wait(2600); const now = await open(p); p.slow = 0; if (now.length > 1) late.push([u, k, now.filter(x => !/^Choose your look/i.test(x))]);
      } }));
      ok('no window opens over another one she has opened meanwhile', !late.length, late); ok('Esc closes a window that is still waiting', !stuck.length, stuck); ok(`every button had its turn (${tried} of ${all}, ${windows} windows)`, tried > all * .8 && windows > 5, [tried, all, windows]);
      ok('no script errors', !lanes.some(p => p.errs.length), lanes.flatMap(p => p.errs).slice(0, 4));
    },
    // Every box she can type in, letter by letter, while the Studio keeps changing (run it with VP_WEATHER=busy).
    async typing() {
      let boxes = 0; const lost = [];
      await Promise.all([['/#scene/' + scene, '/#take/' + seed.takes.a, '/projects#' + seed.projects['Spring show']], ['/#project/' + seed.cartoon, '/edit?edit=' + seed.edit], ['/#library', '/academy', '/#home', '/#make']].map(async list => {
        const p = await person(); p.on('dialog', d => d.accept().catch(() => { }));
        for (const u of list) {
          await p.goto(base + '/device'); await p.goto(base + u); await wait(1700); if (/^.projects/.test(u)) await p.locator('#editProject').click(); for (const s of await p.locator('main details:not([open]) > summary:visible').all()) await s.click({ timeout: 700 }).catch(() => { }); await wait(300);
          const find = k => p.evaluateHandle(k => [...document.querySelectorAll('textarea,input:not([type]),input[type=text],input[type=search]')].filter(e => e.checkVisibility() && !e.disabled && !e.readOnly && !e.closest('[inert]')).sort((a, b) => /^pj(Title|Script)$/.test(a.id) - /^pj(Title|Script)$/.test(b.id))[k], k);      // a new title or script locks the storyboard, so those come last
          for (let k = 0; k < 7; k++) { const h = (await find(k)).asElement(); if (!h) break; const id = await h.evaluate(e => e.id || e.ariaLabel || e.className || e.placeholder);
            try { await h.click({ timeout: 1500 }) } catch { continue } await p.keyboard.press('Control+End'); boxes++; for (const c of ' zebra') { await p.keyboard.press(c === ' ' ? 'Space' : c); await wait(230) } await wait(900);
            const now = await p.evaluate(() => { const e = document.activeElement; return { value: e.value ?? '', at: e.selectionStart, long: (e.value ?? '').length } }); if (!now.value.endsWith('zebra') || now.at !== now.long) lost.push([u, id, now.value.slice(-60), now.at]) }
        }
        if (p.errs.length) lost.push(p.errs)
      })); ok(`${boxes} boxes keep every letter and the cursor while things arrive`, boxes > 12 && !lost.length, lost);
    },
    // The page is there, its content isn't yet, and she starts at once. What she wrote may not be wiped when the rest arrives.
    async early() {
      let boxes = 0; const lost = [], held = [];
      await Promise.all([['/#scene/' + scene, '/#take/' + seed.takes.a, '/#library'], ['/#project/' + seed.cartoon, '/projects#' + seed.projects['Spring show'], '/#make'], ['/edit?edit=' + seed.edit, '/academy', '/#home']].map(async list => {
        const p = await person(); p.on('dialog', d => d.accept().catch(() => { })); await p.route(u => u.pathname.startsWith('/api/'), async r => { await wait(1600); await r.continue().catch(() => { }) });
        const start = async (u, other) => {
          await p.goto(base + '/device'); await p.goto(base + (other || u)); if (other) { await wait(4500); await p.evaluate(h => { location.hash = h }, u.slice(1)) } await wait(250);
          const free = await p.evaluate(() => [...document.querySelectorAll('textarea,input:not([type]),input[type=text]')].filter(e => e.checkVisibility() && !e.disabled && !e.readOnly && !e.closest('[inert]')).slice(0, 3).map(e => (e.dataset.early = 1, e.id))); if (!free.length) held.push(u);
          for (const id of free) { if (!id) continue; const e = p.locator('#' + CSS_(id)); if (!await e.click({ timeout: 300 }).then(() => true, () => false)) continue; boxes++; await p.keyboard.press('Control+End'); await p.keyboard.type('zebra'); const has = await e.inputValue(); await wait(150); if (has.includes('zebra')) e.want = true; await wait(3800); const now = await e.inputValue().catch(() => 'gone'); if (has.includes('zebra') && !now.includes('zebra')) lost.push([u, other ? 'after another one' : 'first visit', id, now.slice(0, 40)]); break }
        };
        const CSS_ = s => s.replace(/[^\w-]/g, '\\$&');
        for (const u of list) await start(u); if (list[0].startsWith('/#scene')) await start('/#scene/' + scene, '/#scene/' + seed.scenes['Robot at the bus stop']); if (list[0].startsWith('/#project')) await start('/#project/' + seed.cartoon, '/#library');
        if (p.errs.length) lost.push(p.errs)
      })); console.log('NOTE [people] nothing to type in until it is loaded:', held.join(' ')); ok(`early typing is kept (${boxes} boxes could be used that early)`, !lost.length, lost);
    },
    // Her answer box is filled from the settings, which come late. By then she has typed.
    async late() {
      const p = await person(); await p.route('**/api/settings', async r => { await wait(2500); await r.continue().catch(() => { }) });
      await p.goto(base + '/#take/' + seed.takes.a); await until(() => p.locator('#castName').isVisible()); await wait(700); await p.locator('#castName').fill('Sample Person'); await wait(3200);
      ok('the name for a casting copy stays as typed', await p.locator('#castName').inputValue() === 'Sample Person', await p.locator('#castName').inputValue()); ok('no script errors', !p.errs.length, p.errs);
      // The cursor is already in the box, she is still thinking, and only then the Studio's answer comes: what she types stands there alone.
      const thinks = async (name, box, open, answer, slow, method) => { const q = await person(); let came; const landed = new Promise(r => { came = r }); await q.route(answer, async r => { if (r.request().method() !== method) return r.continue(); const a = await r.fetch(); await wait(slow); await r.fulfill({ response: a }).catch(() => { }); came() });
        await open(q); await q.locator(box).click(); await q.keyboard.press('Control+A'); await Promise.race([landed, wait(12000)]); await wait(500); await q.keyboard.type('My own words', { delay: 20 }); const now = await q.locator(box).inputValue(); await wait(1500); ok(`${name}: typed after the answer came, it says only that`, now === 'My own words' && await q.locator(box).inputValue() === now && !q.errs.length, [now, await q.locator(box).inputValue(), q.errs]); await q.context().close() };
      await thinks('the title of a new scene', '#title', async q => { await q.goto(base + '/#scene/new'); await wait(900); await q.locator('#text').fill('INT. HARBOR - DAY\n\nLILY\nHello there.'); await wait(100) }, '**/api/scenes', 1500, 'POST');
      await thinks('the name for a casting copy', '#castName', async q => { await q.goto(base + '/#take/' + seed.takes.a); await q.locator('#castName').waitFor() }, '**/api/settings', 2500, 'GET');
      await thinks('the title of a cartoon', '#pjTitle', async q => { await q.goto(base + '/#project/' + seed.cartoon); await line(0)(q).waitFor(); await wait(900); await line(0)(q).fill('A line that is being saved'); await wait(1000) }, '**/api/make/*/board', 1500, 'POST');
      // Deleting takes a while, and the page looks every five seconds how the take is doing: it must not ask for a take that is going, and it says that it is deleted.
      { const s = await (await post('/api/scenes', { title: 'Going away', text: 'ANN: Hello.', me: 'ANN' })).json(), q = await person(), asked = []; let going = false;
        const up = await (await fetch(base + '/api/takes/upload', { method: 'POST', headers: { 'X-Ext': 'mp4', 'X-Scene': s.id }, body: fs.readFileSync(path.join(process.env.VP_BOX, 'media', 'take.mp4')) })).json(), id = (await api('/api/takes')).find(t => /going-away/.test(t.id)).id;
        await q.route('**/api/takes/' + id, async r => { if (going) asked.push(r.request().url()); const a = await r.fetch(); if (!a.ok()) return r.fulfill({ response: a }); await r.fulfill({ response: a, json: { ...await a.json(), lines_state: 'checking' } }) });
        await q.route('**/api/takes/delete', async r => { going = true; const a = await r.fetch(); await wait(7000); await r.fulfill({ response: a }) });
        await q.goto(base + '/#take/' + id); await q.locator('#tkDelete').click(); await q.locator('dialog[open]').getByRole('button', { name: 'Delete take' }).click();
        ok('a take that is being deleted is not asked for again', await until(() => q.evaluate(() => location.hash === '#takes'), 12) && !asked.length, [asked, up]); ok('and she is back at her takes, where it is gone', await until(() => q.evaluate(() => /The lighthouse message/.test(document.body.innerText) && !/Going away/.test([...document.querySelectorAll('main a,main button')].filter(e => e.checkVisibility()).map(e => e.innerText).join())), 6), await q.evaluate(() => document.body.innerText.slice(0, 300)));
        await q.unroute('**/api/takes/' + id); const late = []; q.on('request', r => { if (r.url().endsWith('/api/takes/' + id)) late.push(r.url()) }); await q.evaluate(() => location.hash = '#home'); await wait(3000); ok('and Home doesn’t ask for it either, or offer it', !late.length && await q.evaluate(id => document.getElementById('home').checkVisibility() && ![...document.querySelectorAll('#home a')].some(a => a.href.includes(id)), id), late); await q.context().close() }
      const q = await person(); await q.goto(base + '/#scene/new'); await wait(900); await q.locator('#text').fill('INT. HARBOR - DAY\n\nLILY\nHello there.'); await q.locator('#title').click(); await wait(3000); await q.locator('#text').click(); ok('a title she leaves empty is filled in when she goes on', await until(async () => /harbor/i.test(await q.locator('#title').inputValue()), 6), await q.locator('#title').inputValue()); await q.context().close();
    },
    // An impatient double click makes one of a thing, not two.
    async twice() {
      const p = await person(), n = { cartoons: async () => (await api('/api/make')).length, projects: async () => (await api('/api/productions')).productions.length, edits: async () => (await api('/api/editor')).edits.length, jobs: async () => { const j = await api('/api/jobs'); return new Set([j.here.running, j.here.waiting, j.here.done, j.here.failed, j.rog.running, j.rog.waiting, j.rog.finished, j.rog.failed].flatMap(x => (x || []).map(r => r.id))).size } };
      const once = async (name, what, go, most = 1) => { const was = await n[what](); await go(); await wait(2500); const now = await n[what](); ok(`${name}: pressed twice, made once`, now - was >= 1 && now - was <= most, [was, now]) };
      await p.goto(base + '/#make'); await wait(900); await once('a script', 'cartoons', async () => { await p.locator('[data-script="make"]:visible').first().click(); await p.locator('#scriptSource').fill('KEEPER: Twice?\nGULL: Once.'); await p.locator('#scriptRead').click(); await p.locator('#scriptReview').waitFor(); await p.locator('#scriptTitle').fill('Pressed twice'); await p.locator('#scriptCommit').dblclick() });
      await p.goto(base + '/device'); await p.goto(base + '/#project/' + seed.cartoon); await line(0)(p).waitFor(); await wait(700); await once('a copy of a cartoon', 'cartoons', async () => { await p.locator('#sbSaveAs').click(); await p.locator('dialog[open] input').fill('A second one'); await p.locator('dialog[open]').getByRole('button', { name: 'Save' }).dblclick() });
      await p.goto(base + '/projects'); await wait(900); await once('a project', 'projects', async () => { await p.locator('#newProject').click(); await p.locator('#f-title').fill('Pressed twice'); await p.locator('#saveProject').dblclick() });
      await p.goto(base + '/device'); await p.goto(base + '/edit?edit=' + seed.edit); await wait(2500); await once('an export', 'jobs', async () => { await p.locator('#export').click(); await p.getByRole('button', { name: 'Queue export' }).dblclick() });
      ok('no script errors', !p.errs.length, p.errs);
    },
    // One change, then another of a different kind: whatever she did last, the timeline still takes her hand.
    async mixed() {
      const p = await person(1366, 900), t = p.frameLocator('#vloFrame'), c = t.locator('[data-testid=timeline-clip]').first(), tab = async n => { const m = p.locator(`[data-show=${n}]`); if (await m.isVisible()) await m.click(); await wait(150) };
      const long = () => p.locator('#clips .clip').first().locator('.clip-inout input').nth(1).inputValue().then(Number);
      const change = {
        nothing: async () => { }, 'a title': async () => { await tab('titles'); await p.locator('#addTitle').click() },
        'the words of a title': async () => { await tab('titles'); await p.locator('#addTitle').click(); await p.getByLabel('Text 1 words').fill('PAPER BOAT'); await p.keyboard.press('Tab') },
        'the name of the film': async () => { await tab('cut'); await p.locator('[data-pick=film]').click(); await p.locator('#title').fill('Boat'); await p.locator('#title').blur() },
        'the shape of the film': async () => { await tab('cut'); await p.locator('[data-pick=film]').click(); const now = await p.locator('#format').inputValue(); await p.locator('#format').selectOption(now === 'vertical' ? 'landscape' : 'vertical') },
        'the volume of the voices': async () => { await tab('sound'); await p.locator('#dialogueVolume').fill('40'); await p.locator('#dialogueVolume').press('Tab') },
      };
      for (const [name, f] of Object.entries(change)) {
        await p.goto(base + '/device'); await p.goto(base + '/edit'); await until(async () => !/^Loading/.test(await p.locator('#status').innerText())); for (const n of [0, 1]) { await tab('media'); await p.getByRole('button', { name: 'Add to edit' }).nth(n).click() }
        await c.waitFor(); await wait(600);
        const steps = () => p.locator('#undo').isEnabled(), plain = await p.evaluate(() => JSON.stringify([...document.querySelectorAll('#title,#format,#dialogueVolume,#textItems textarea')].map(e => e.value))); try { await f(); await wait(200); const now = await p.evaluate(() => JSON.stringify([...document.querySelectorAll('#title,#format,#dialogueVolume,#textItems textarea')].map(e => e.value))); if (name !== 'nothing' && (now === plain || !await steps())) throw Error('nothing changed') } catch (e) { ok('a trim after ' + name, false, 'could not change it: ' + e.message.slice(0, 200)); continue } await tab('cut'); await wait(500); await p.locator('#vloFrame').scrollIntoViewIfNeeded(); await c.click(); await wait(300);
        const was = await long(), h = await t.locator('[data-testid=timeline-clip-resize-handle-right]').first().boundingBox(), x = h.x + h.width / 2, y = h.y + h.height / 2;
        await p.mouse.move(x, y); await p.mouse.down(); await p.mouse.move(x - 60, y + 2, { steps: 14 }); await p.mouse.up();
        ok('a trim after ' + name, await until(async () => await long() < was - .2, 5), [was, await long(), await p.locator('#vloStatus').innerText()]);
      }
      ok('no script errors', !p.errs.length, p.errs);
    },
    // December 25th: nothing in it yet. Every page has to say what to do, and the first scene and cartoon have to work.
    async first() {
      for (const [w, h] of [[390, 844], [1366, 768]]) {
        const p = await person(w, h); for (const u of ['/', '/#scenes', '/#takes', '/#make', '/#library', '/#activity', '/projects', '/edit', '/academy']) {
          p.errs = []; await p.goto(base + '/device'); await p.goto(base + u); await wait(1300); await p.evaluate(scan); const out = (await p.evaluate(t => vpScan(t), w < 500)).map(f => f.kind + ': ' + f.what.slice(0, 50) + ' ' + f.info.slice(0, 40)), t = await body(p), next = await p.evaluate(() => [...document.querySelectorAll('main button,main a[href],main label.btn,button.go,a.go')].filter(e => e.checkVisibility() && !e.disabled).length);
          if (dir) await p.screenshot({ path: `${dir}/first-${w}-${u.replace(/\W/g, '') || 'home'}.png`, fullPage: true });
          ok(`${w} wide, empty ${u}`, !out.length && !p.errs.length && next > 0 && !/undefined|NaN|null\b/.test(t), [out.slice(0, 4), p.errs, next, (t.match(/.{20}(undefined|NaN|null\b).{10}/) || [])[0]]);
        }
        await p.context().close();
      }
      const p = await person(); await p.goto(base + '/#scenes'); await p.goto(base + '/#scene/new'); await p.locator('#text').fill('MAYA: Is it on?\nJONAH: It is on.'); ok('a first scene is kept', await until(async () => (await api('/api/scenes')).length === 1));
      await p.goto(base + '/#make'); await p.locator('[data-script="make"]:visible').first().click(); await p.locator('#scriptSource').fill('MAYA: Is it on?\nJONAH: It is on.'); await p.locator('#scriptRead').click(); await p.locator('#scriptReview').waitFor(); ok('a first script is read, with nobody in the Library yet', /2 dialogue lines/.test(await p.locator('#scriptStatus').innerText()), await p.locator('#scriptStatus').innerText());
      ok('no script errors', !p.errs.length, p.errs);
    },
  };
  for (const g of args) { const t = Date.now(); try { await G[g]() } catch (e) { ok(g + ' can be finished', false, e.message.slice(0, 300)) } finally { try { fs.unlinkSync(path.join(box, 'off')) } catch { } } console.log(`   ${g}: ${Math.round((Date.now() - t) / 1000)} s`) }
  console.log(bad ? bad + ' FAILED' : 'ALL PASS'); await br.close(); process.exit(bad ? 1 : 0);
})().catch(e => { console.log('FAIL', e.message); process.exit(1) });
