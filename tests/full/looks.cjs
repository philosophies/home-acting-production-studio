// Every look on the pages that have the most in them: is each word readable, does everything fit, and can the highlighter be told from
// a button?   node looks.cjs URL (box.py --run)
// The lists and the editor are in vlo_themes.cjs. Here: each step of a scene with a line check on it, a take, a cartoon, a project and
// the strip of running work, on laptop, tablet and phone. A job that waits was hard to read in five looks, because nothing was waiting
// when the looks were looked at.
const { chromium } = require('./hands.cjs'), faint = require('./faint.cjs'), base = process.argv.at(-1), seed = JSON.parse(process.env.VP_SEED), wait = ms => new Promise(r => setTimeout(r, ms));
let bad = 0; const ok = (n, v, got) => { if (!v) bad++; console.log(`${v ? 'PASS' : 'FAIL'} [looks] ${n}${v ? '' : ' ' + JSON.stringify(got)?.slice(0, 900)}`) };
const scene = '/#scene/' + seed.scenes['The lighthouse message'], SIZES = { laptop: [1366, 768], tablet: [820, 1180], phone: [384, 780] };
const PAGES = { 'the marked script': [scene, 'script'], 'your part': [scene, 'part'], prep: [scene, 'prep'], rehearse: [scene, 'rehearse'], 'line check': [scene, 'check'], home: ['/#home'], take: ['/#take/' + seed.takes.a], cartoon: ['/#project/' + seed.cartoon], library: ['/#library'], activity: ['/#activity'], project: ['/projects#' + seed.projects['Spring show']], editor: ['/edit?edit=' + seed.edit] };
(async () => {
  const b = await chromium.launch({ channel: 'chrome' });
  // Two real jobs as the Studio describes them, one running and one waiting.
  const job = (id, show, more) => ({ id, show, label: show, kind: 'voices', usual_s: 60, open: '/#project/' + seed.cartoon, ...more });
  const queue = Object.entries(SIZES).flatMap(([size, wh]) => Object.entries(PAGES).filter(([, x]) => size === 'phone' || x[1] !== 'script').map(([page, x]) => [size, wh, page, x])), faults = {}; let words = 0, looks = [];
  const lane = async () => { for (let x; x = queue.shift();) {
    const [size, [width, height], page, [url, step]] = x, c = await b.newContext({ viewport: { width, height }, hasTouch: width < 1000, isMobile: width < 1000, reducedMotion: 'reduce' }), p = await c.newPage(); p.setDefaultTimeout(15000);
    await p.route('**/api/jobs', async r => { try { const g = await r.fetch(), d = await g.json(); d.here.running = [job('look-1', 'Voices: Lantern keeper', { part: [.2, .2, 10] })]; d.here.waiting = [job('look-2', 'Pictures: Lantern keeper')]; await r.fulfill({ response: g, json: d }) } catch { } });
    await p.goto(base + url); await wait(url.startsWith('/edit') ? 3500 : 1800); if (step && await p.locator(`#scene [data-go=${step}]`).isVisible()) await p.locator(`#scene [data-go=${step}]`).click(); await p.evaluate(() => document.querySelectorAll('details').forEach(d => d.open = true)); await wait(300);
    if (!/home|activity/.test(page)) ok(`${size} ${page}: the work that runs and waits is on the page`, /Lantern keeper/.test(await p.locator('.vp-jobs').first().innerText().catch(() => '')), await p.locator('.vp-jobs').allInnerTexts());
    if (!looks.length) { looks = await p.evaluate(async () => { document.querySelector('.vp-look').click(); await new Promise(r => setTimeout(r, 200)); const a = [...document.querySelectorAll('.vp-look-item [data-look]')].map(e => e.dataset.look); document.querySelector('.vp-look-row .primary').click(); return a }) }
    for (const look of looks) {
      await p.evaluate(l => { document.documentElement.dataset.look = l }, look); await p.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
      for (const f of await p.evaluate(faint)) (faults[`${size} ${page}: ${f.replace(/^\S+ /, '')}`] ??= []).push(look + ' ' + f.split(' ')[0]);
      const wide = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth); if (wide > 1) (faults[`${size} ${page}: too wide`] ??= []).push(look + ' ' + wide); words += await p.evaluate(() => document.body.innerText.split(/\s+/).length);
    } await c.close() } };
  await Promise.all([lane(), lane(), lane()]);
  ok(`${looks.length} looks: every word can be read and every page fits`, looks.length > 30 && !Object.keys(faults).length, Object.entries(faults).slice(0, 12).map(([k, v]) => `${k} [${v.length}: ${v.slice(0, 3).join(', ')}]`)); console.log('NOTE [looks] words looked at:', words);
  const p = await (await b.newContext()).newPage(); await p.goto(base + '/#home'); const near = [];
  for (const look of looks) { const d = await p.evaluate(l => { document.documentElement.dataset.look = l; const s = getComputedStyle(document.documentElement), k = document.createElement('canvas').getContext('2d'), c = v => { k.fillStyle = s.getPropertyValue(v).trim(); k.fillRect(0, 0, 1, 1); return [...k.getImageData(0, 0, 1, 1).data] }, a = c('--b-mark'), z = c('--c-accent'); return Math.hypot(...[0, 1, 2].map(i => a[i] - z[i])) }, look); if (d < 40) near.push([look, Math.round(d)]) }
  ok('her highlighted lines never look like a button', !near.length, near);
  await b.close(); console.log(bad ? bad + ' FAILED' : 'ALL PASS'); process.exit(bad ? 1 : 0);
})().catch(e => { console.log('FAIL [looks] stopped: ' + e.message.slice(0, 400)); process.exit(1) });
