// Every button in the Studio's own windows can be read, in every look, on a phone and a laptop: words against what is behind them, at least 4.5 to 1.
const { chromium } = require('playwright'), base = process.argv.at(-1); let bad = 0; const ok = (n, c, x = '') => { if (!c) bad++; console.log(c ? 'PASS' : 'FAIL', n, c ? '' : JSON.stringify(x).slice(0, 600)) };
const ASK = { notice: `vpNotice({title:'A notice',body:'It has one button.'})`, question: `vpConfirm({title:'Go on?',body:'x',ok:'Go on'})`, 'red question': `vpConfirm({title:'Delete it?',body:'x',ok:'Delete it',tone:'danger'})`,
  'more answers': `vpChoose({title:'Which?',body:'x',ok:'Save',alt:'Keep both',danger:'Discard'})`, 'line of text': `vpAskText({title:'New name',label:'Name',value:'Boat'})` };
(async () => {
  const b = await chromium.launch({ channel: 'chrome' });
  await Promise.all([[390, 780], [1366, 768]].map(async ([width, height]) => {
    const c = await b.newContext({ viewport: { width, height } }), p = await c.newPage(); await p.goto(base + '/device'); await p.goto(base + '/#home'); await p.waitForFunction(() => window.vpNotice && window.vpAskText);
    const looks = await p.evaluate(async () => [...new Set([...(await (await fetch('/studio.css')).text()).matchAll(/data-look="?([a-z_]+)"?\]/g)].map(m => m[1]))]); ok(`${width}: all 36 looks are there`, looks.length >= 36, looks);
    for (const [name, js] of Object.entries(ASK)) {
      const found = await p.evaluate(async ([js, looks]) => {
        document.querySelectorAll('dialog[open]').forEach(d => d.close()); void eval(js); await new Promise(r => setTimeout(r, 300)); const wrong = [], x = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
        const rgb = (color, under = [255, 255, 255]) => { x.fillStyle = `rgb(${under})`; x.fillRect(0, 0, 1, 1); x.fillStyle = color; x.fillRect(0, 0, 1, 1); return [...x.getImageData(0, 0, 1, 1).data].slice(0, 3) }, lum = c => c.map(v => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4).reduce((s, v, i) => s + v * [.2126, .7152, .0722][i], 0);
        const d = document.querySelector('dialog[open]'); if (!d) return ['no window']; let n = 0;
        for (const look of looks) { document.documentElement.dataset.look = look; await new Promise(r => requestAnimationFrame(() => setTimeout(r, 30)));
          for (const e of d.querySelectorAll('button')) { if (!e.checkVisibility()) continue; n++; const s = getComputedStyle(e), back = rgb(s.backgroundColor, rgb(getComputedStyle(d).backgroundColor)), a = lum(rgb(s.color, back)), z = lum(back), ratio = (Math.max(a, z) + .05) / (Math.min(a, z) + .05); if (ratio < 4.5) wrong.push(`${look}: “${e.innerText}” ${ratio.toFixed(1)}`) } }
        return n ? wrong : ['no buttons'] }, [js, looks]);
      ok(`${width}: every button of a ${name} can be read in every look`, !found.length, found) }
    await c.close() }));
  // A look chosen in one tab reaches the other one, also when that one still reads the cookie as it was.
  { const c = await b.newContext({ viewport: { width: 1366, height: 768 } }), p = await c.newPage(), q = await c.newPage(); await p.goto(base + '/device'); await q.addInitScript(() => { const old = document.cookie; Object.defineProperty(document, 'cookie', { get: () => old, set: () => { } }) });
    for (const x of [p, q]) { await x.goto(base + '/#home'); await x.waitForFunction(() => window.vpNotice) } await p.bringToFront(); await p.locator('.vp-look').click(); await p.locator('[data-look=laser_tag]').click();
    const there = async () => { for (const end = Date.now() + 5000; Date.now() < end; await new Promise(r => setTimeout(r, 100))) if (await q.evaluate(() => document.documentElement.dataset.look) === 'laser_tag') return true; return false };
    ok('a look chosen in one tab shows in the other', await there(), await q.evaluate(() => document.documentElement.dataset.look)); await c.close() }
  await b.close(); console.log(bad ? bad + ' FAILED' : 'ALL PASS'); process.exit(bad ? 1 : 0);
})().catch(e => { console.log('FAIL', e.message); process.exit(1) });
