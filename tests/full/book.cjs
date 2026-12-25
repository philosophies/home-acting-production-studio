// The Prompt Book: pages, tabs, steps and marks. node book.cjs URL (box.py --run). Known input first, then what has to be on the screen.
const { chromium } = require('./hands.cjs'), base = process.argv.at(-1), seed = JSON.parse(process.env.VP_SEED), scene = seed.scenes['The lighthouse message'];
let bad = 0; const ok = (n, v, got) => { if (!v) bad++; console.log(`${v ? 'PASS' : 'FAIL'} [book] ${n}${v ? '' : ' ' + JSON.stringify(got)?.slice(0, 300)}`) };
const wait = ms => new Promise(r => setTimeout(r, ms)), until = async (g, s = 12) => { for (const e = Date.now() + s * 1000; Date.now() < e;) { let v; try { v = await g() } catch { } if (v) return v; await wait(150) } return null };
const api = async (u, b) => (await fetch(base + u, b === undefined ? {} : { method: 'POST', body: JSON.stringify(b) })).json();
(async () => {
  const b = await chromium.launch({ channel: 'chrome' }), errs = [];
  const open = async (w, h, url, cookies = []) => { const c = await b.newContext({ viewport: { width: w, height: h }, hasTouch: w < 1000, isMobile: w < 1000 }); if (cookies.length) await c.addCookies(cookies.map(([name, value]) => ({ name, value, url: base }))); const p = await c.newPage(); p.on('pageerror', e => errs.push(e.message)); await p.goto(base + url); await p.waitForTimeout(900); return p };
  const lines = p => p.locator('#sceneScript .sl').evaluateAll(a => a.map(e => ({ who: e.querySelector('small').textContent, mine: !!e.dataset.line, mark: e.querySelector('mark')?.textContent ?? null })));
  const before = await api('/api/scenes/' + scene), script = (await api('/api/parse', { text: before.text })).lines;

  // laptop: two pages, the script stays beside every step
  let p = await open(1440, 900, '/#scene/' + scene); await until(async () => (await lines(p)).length === script.length);
  ok('a first visit has the Prompt Book look', await p.evaluate(() => document.documentElement.dataset.look) === 'prompt_book');
  const got = await lines(p); ok('every line is there, in order, with only hers highlighted', got.length === script.length && got.every((g, i) => g.mine === (script[i].who === before.me) && (g.mark === null) === !g.mine && (!g.mine || g.mark === script[i].spoken)), got);
  for (const [step, sees] of [['part', '#castWrap'], ['prep', '#prepWrap'], ['rehearse', '#start'], ['check', '#file']]) {
    await p.locator(`#scene [data-go=${step}]`).click(); const shown = []; for (const x of ['#castWrap', '#prepWrap', '#start', '#file']) if (await p.locator(x).isVisible()) shown.push(x);
    ok(`the ${step} step shows its own work only, with the script beside it`, shown.join() === sees && await p.locator('#sceneScript').isVisible(), shown);
  }
  await p.reload(); await until(() => p.locator('#file').isVisible()); ok('after a reload the same step is open', await p.locator('#file').isVisible());
  const mine = script.findIndex(l => l.who === before.me); await p.locator(`#sceneScript [data-line="${mine}"]`).click();
  ok('pressing one of her lines opens its note', await p.evaluate(() => document.activeElement.closest('[data-k]')?.dataset.k?.split('\n')[1]) === script[mine].spoken.slice(0, 80) || await p.evaluate(s => document.activeElement.closest('[data-k]')?.dataset.k?.includes(s), script[mine].spoken.slice(0, 20)));
  await p.keyboard.type('an answer'); ok('the note is penciled under that line', await until(async () => /an answer/.test(await p.locator(`#sceneScript [data-line="${mine}"] .pen`).innerText())));
  ok('and saved with the scene', await until(async () => JSON.stringify((await api('/api/scenes/' + scene)).beats).includes('an answer')));
  await p.locator('#scene [data-go=rehearse]').click(); const hide = p.locator('#hide'); if (!await hide.isVisible()) await p.locator('#runSettings summary').click(); await hide.selectOption('hidden');
  ok('hidden lines are hidden in the script too', (await lines(p)).filter(l => l.mine).every(l => l.mark === '…'), await lines(p)); await hide.selectOption('letters');
  ok('first letters show as first letters', (await lines(p)).filter(l => l.mine).every(l => l.mark && /^\S_+/.test(l.mark)), await lines(p)); await hide.selectOption('show');
  await p.evaluate(() => document.querySelector('#scene .pgR').scrollTo(0, 9e9)); ok('the pages scroll, the book stays', await p.evaluate(() => scrollY === 0 && document.documentElement.scrollHeight <= innerHeight + 1));
  for (const [tab, url] of [['Cartoons', '#make'], ['Edit', '/edit'], ['Learn', '/academy'], ['Act', '#scenes'], ['Studio', '#home']]) {
    await p.locator('nav.vp-areas').getByRole('link', { name: tab }).click(); await until(() => p.url().includes(url) || tab === 'Studio' && /\/(#home)?$/.test(p.url())); await p.waitForTimeout(500);
    ok(`the ${tab} tab opens ${tab} and stands out there`, await until(async () => (await p.locator('nav.vp-areas a[aria-current=page]').innerText()).trim() === tab), [p.url()]);
  }
  // a look somebody picked before stays theirs
  const q = await open(1440, 900, '/', [['vp_look', 'magick']]); ok('a look that was picked before stays', await q.evaluate(() => document.documentElement.dataset.look) === 'magick');
  for (const look of ['silver_screen', 'porcelain_tide']) { await q.evaluate(l => document.documentElement.dataset.look = l, look); ok(`${look}: highlighter and button differ`, await q.evaluate(() => { const s = getComputedStyle(document.documentElement); return s.getPropertyValue('--b-mark').trim().toLowerCase() !== s.getPropertyValue('--c-accent').trim().toLowerCase() })) }

  // tablet and phone: one page at a time, nothing sideways
  for (const [w, h, n] of [[820, 1180, 'tablet'], [390, 844, 'phone'], [360, 740, 'small phone']]) {
    const m = await open(w, h, '/#scene/' + scene); await until(async () => (await lines(m)).length);
    for (const step of n === 'tablet' ? ['part', 'prep', 'rehearse', 'check'] : ['script', 'part', 'prep', 'rehearse', 'check']) { await m.locator(`#scene [data-go=${step}]`).tap(); if (n !== 'tablet' && await m.locator('#sceneScript').isVisible() !== (step === 'script')) ok(`${n}: the script is a page of its own`, false, step); const own = { script: '', part: '#castWrap', prep: '#prepWrap', rehearse: '#start', check: '#file' }, seen = []; for (const x of Object.values(own).filter(Boolean)) if (await m.locator(x).isVisible()) seen.push(x); if (seen.join() !== own[step]) ok(`${n}: the ${step} step shows its own work only`, false, seen); if (await m.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1)) ok(`${n}: ${step} fits`, false) }
    await m.locator('#scene [data-go=rehearse]').tap(); const r = await m.locator('#start').boundingBox(), v = await m.evaluate(() => innerHeight), t = await m.locator('nav.vp-areas').boundingBox();
    ok(`${n}: Start is in sight without scrolling and clear of the tabs`, r.y > 0 && r.y + r.height <= (n === 'tablet' ? v : t.y + 1), [r, t, v]);
    // work that isn't saved says so on whatever step is open
    await m.locator('#scene [data-go=prep]').tap(); await m.route('**/api/scenes', x => x.request().method() === 'POST' ? x.abort() : x.continue()); await m.locator('#prepList input').first().fill('Not saved yet ' + n);
    ok(`${n}: unsaved work says so on the open step`, await until(() => m.locator('#trouble #saved').isVisible()), await m.locator('#saved').innerText()); await m.unroute('**/api/scenes');
    ok(`${n}: and it saves when the Studio is back`, await until(async () => (await api('/api/scenes/' + scene)).prep?.who === 'Not saved yet ' + n, 15)); ok(`${n}: then the warning goes`, await until(async () => !await m.locator('#trouble #saved').count())); await m.close();
  }
  ok('no script errors', !errs.length, errs); await b.close(); console.log(bad ? bad + ' FAILED' : 'ALL PASS'); process.exit(bad ? 1 : 0);
})().catch(e => { console.log('FAIL [book] stopped: ' + e.message.slice(0, 500)); process.exit(1) });
