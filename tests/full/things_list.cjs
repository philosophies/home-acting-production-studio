// What can be pressed, typed in or chosen on each page of each device: node things_list.cjs OUT.json URL (through box.py --run). things.py reads it.
const { chromium } = require('./hands.cjs'), list = require('./controls.cjs'), fs = require('fs');
const base = process.argv.pop(), out = process.argv.pop(), seed = JSON.parse(process.env.VP_SEED), scene = seed.scenes['The lighthouse message'];
const PAGES = { home: '/#home', scenes: '/#scenes', scene: '/#scene/' + scene, takes: '/#takes', take: '/#take/' + seed.takes.a, cartoons: '/#make', cartoon: '/#project/' + seed.cartoon, library: '/#library', activity: '/#activity', projects: '/projects', project: '/projects#' + seed.projects['Spring show'], edit: '/edit?edit=' + seed.edit, learn: '/academy' };
const DEVICES = { laptop: { viewport: { width: 1366, height: 768 } }, tablet: { viewport: { width: 820, height: 1180 }, hasTouch: true, isMobile: true }, phone: { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } };
(async () => {
  const b = await chromium.launch({ channel: 'chrome' }), all = {};
  await Promise.all(Object.entries(DEVICES).map(async ([name, v]) => {
    const p = await (await b.newContext(v)).newPage(), found = all[name] = {};
    for (const k in PAGES) {
      await p.goto(base + '/device'); await p.goto(base + PAGES[k]); await p.waitForTimeout(1800); const seen = new Map();
      const add = async () => { await p.evaluate(() => document.querySelectorAll('details').forEach(d => d.open = true)); await p.waitForTimeout(200); for (const c of await p.evaluate(list + '(false)')) seen.set(c.name, c.text) };
      await add(); for (const s of [...['script', 'part', 'prep', 'rehearse', 'check'].map(x => `[data-go=${x}]`), ...['cut', 'titles', 'sound', 'media', 'edits'].map(x => `[data-show=${x}]`)]) { const l = p.locator(s).first(); if (await l.count() && await l.isVisible()) { await l.click().catch(() => { }); await p.waitForTimeout(350); await add() } }
      found[k] = Object.fromEntries(seen);
    }
  }));
  fs.writeFileSync(out, JSON.stringify(all)); await b.close(); process.exit(0);
})().catch(e => { console.log('FAIL', e.message); process.exit(1) });
