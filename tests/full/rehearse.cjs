// The buttons she has while a scene runs: Line!, Next, Back and Stop, by mouse, by keys and by finger.   node rehearse.cjs URL (box.py --run)
// Known input: KEEPER (her), GULL, KEEPER, GULL, with her own words hidden. After each press: which line it is, and what can be read.
const { chromium } = require('./hands.cjs'), base = process.argv.at(-1), seed = JSON.parse(process.env.VP_SEED);
let bad = 0; const ok = (n, v, got) => { if (!v) bad++; console.log(`${v ? 'PASS' : 'FAIL'} [run] ${n}${v ? '' : ' ' + JSON.stringify(got)?.slice(0, 300)}`) };
const wait = ms => new Promise(r => setTimeout(r, ms)), until = async (g, s = 25) => { for (const e = Date.now() + s * 1000; Date.now() < e;) { let v; try { v = await g() } catch { } if (v) return v; await wait(120) } return null };
(async () => {
  const b = await chromium.launch({ channel: 'chrome', args: ['--autoplay-policy=no-user-gesture-required'] });
  for (const [how, w, h] of [['mouse', 1366, 768], ['keys', 1366, 768], ['finger', 390, 844], ['finger on a tablet', 820, 1180]]) {
    const touch = how.startsWith('finger'), c = await b.newContext({ viewport: { width: w, height: h }, hasTouch: touch, isMobile: touch }), p = await c.newPage(), errs = []; p.on('pageerror', e => errs.push(e.message)); p.setDefaultTimeout(9000);
    await p.goto(base + '/#scene/' + seed.scenes['The lighthouse message']); await until(() => p.locator('#sceneScript .sl').count()); await p.locator('#scene [data-go=rehearse]').click();
    if (!await p.locator('#mode').isVisible()) await p.locator('#runSettings summary').click(); await p.locator('#mode').selectOption('tap'); await p.locator('#rec').selectOption('no'); await p.locator('#hide').selectOption('hidden');
    const see = () => p.evaluate(() => ({ who: document.getElementById('who').textContent, now: document.getElementById('now').innerText, start: document.getElementById('start').checkVisibility(), live: ['stop', 'back', 'next', 'lineBtn'].filter(i => document.getElementById(i).checkVisibility()), at: [...document.querySelectorAll('#sceneScript .sl')].findIndex(e => e.classList.contains('cur')) }));
    const KEY = { next: 'Space', back: 'ArrowLeft', lineBtn: 'l', stop: 'Escape' }, press = id => how === 'keys' ? p.keyboard.press(KEY[id]) : touch ? p.locator('#' + id).tap() : p.locator('#' + id).click(), at = async (i, s) => { const v = await until(async () => { const x = await see(); return x.at === i && x }, s); return v || see() };
    let v = await see(); ok(`${how}: before a run there is Start, and nothing that does nothing`, v.start && !v.live.length, v);
    await (touch ? p.locator('#start').tap() : p.locator('#start').click()); v = await at(0); ok(`${how}: it starts with her line, hidden`, v.at === 0 && /KEEPER/i.test(v.who) && !/bottle/.test(v.now) && v.live.length === 4 && !v.start, v);
    await press('lineBtn'); v = await until(async () => { const x = await see(); return /Someone left a bottle on the rocks/.test(x.now) && x }, 5) || await see(); ok(`${how}: Line! shows it and stays there`, /Someone left a bottle on the rocks/.test(v.now) && v.at === 0, v);
    await press('next'); v = await at(1, 12); ok(`${how}: Next goes on to the reader`, v.at === 1 && /GULL/i.test(v.who) && /Open it, open it/.test(v.now), v);
    v = await at(2, 25); ok(`${how}: the reader speaks, and it is her turn again, hidden`, v.at === 2 && /KEEPER/i.test(v.who) && !/note/.test(v.now), v);
    await press('back'); v = await at(1, 12); ok(`${how}: Back plays the cue again`, v.at === 1 && /GULL/i.test(v.who), v); v = await at(2, 25); ok(`${how}: and then it is her line again`, v.at === 2, v);
    await press('stop'); v = await until(async () => { const x = await see(); return x.start && x }, 8) || await see(); ok(`${how}: Stop ends it, and Start is back`, v.start && !v.live.length, v);
    await (touch ? p.locator('#start').tap() : p.locator('#start').click()); v = await at(0); ok(`${how}: a new run starts at the top`, v.at === 0 && v.live.length === 4, v); await press('stop'); ok(`${how}: no script errors`, !errs.length, errs); await c.close();
  }
  await b.close(); console.log(bad ? bad + ' FAILED' : 'ALL PASS'); process.exit(bad ? 1 : 0);
})().catch(e => { console.log('FAIL [run] stopped: ' + e.message.slice(0, 400)); process.exit(1) });
