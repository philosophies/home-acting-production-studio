// Every screen at every size: what is out of line, covered, cut off or erroring. node screens.cjs URL (through box.py --run)
const { chromium } = require('./hands.cjs'), fs = require('fs'), path = require('path');
const base = process.argv.at(-1), seed = JSON.parse(process.env.VP_SEED), dir = process.env.VP_SHOTS;
const SIZES = { 'laptop-small': [1067, 555], laptop: [1366, 768], 'laptop-hd': [1536, 730], desktop: [1920, 1080], tablet: [820, 1180], phone: [384, 780], 'phone-side': [780, 360] };
const only = process.env.VP_SIZES?.split(',') || Object.keys(SIZES), sc = Object.values(seed.scenes)[0];
const SCREENS = { home: '/#home', scenes: '/#scenes', scene: '/#scene/' + sc, 'scene-part': '/#scene/' + sc, 'scene-prep': '/#scene/' + sc, 'scene-rehearse': '/#scene/' + sc, 'scene-check': '/#scene/' + sc, takes: '/#takes', take: '/#take/' + seed.takes.a, cartoons: '/#make', cartoon: '/#project/' + seed.cartoon, library: '/#library', activity: '/#activity',
  projects: '/projects', 'project-page': '/projects#' + seed.projects['Spring show'], edit: '/edit', 'edit-open': '/edit?edit=' + seed.edit, 'edit-titles': '/edit?edit=' + seed.edit, 'edit-sound': '/edit?edit=' + seed.edit, 'edit-media': '/edit?edit=' + seed.edit, 'edit-edits': '/edit?edit=' + seed.edit, learn: '/academy', login: '/login', device: '/device' };
(async () => {
  const br = await chromium.launch({ channel: 'chrome', args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] }), all = [];
  await Promise.all(only.map(async size => {
    const [width, height] = SIZES[size], touch = /phone|tablet/.test(size);
    const c = await br.newContext({ viewport: { width, height }, hasTouch: touch, isMobile: touch }), p = await c.newPage(); let errs = [];
    p.on('pageerror', e => errs.push(e.message)); p.on('console', m => m.type() === 'error' && errs.push(m.text().slice(0, 160)));
    p.on('response', r => r.status() >= 400 && errs.push(r.status() + ' ' + r.url().replace(base, '')));
    for (const [name, url] of Object.entries(SCREENS)) {
      errs = []; await p.goto(base + '/device'); const t = Date.now();
      await p.goto(base + url, { waitUntil: 'load' }); await p.waitForTimeout(name.startsWith('edit') ? 2500 : 900);
      const part = name.split('-')[1], at = name.startsWith('scene') ? p.locator(`#scene [data-go=${part || 'script'}]`) : /^edit-(?!open)/.test(name) ? p.locator(`.tool-tabs [data-show=${part}]`) : null;
      if (at && await at.isVisible()) { await at.click(); await p.waitForTimeout(400); if (name === 'edit-titles') { await p.locator('#addTitle').click(); await p.waitForTimeout(400); await p.evaluate(() => { document.querySelector('#vloRestore').hidden = false }) } } else if (at && part && !await p.locator('.tool-tabs,#script').count()) errs.push('no way to get to ' + name);      // where there are no tabs, everything is on one page
      await p.evaluate(() => document.querySelectorAll('details').forEach(d => d.open = true)); await p.waitForTimeout(150);
      // On a busy computer a page can still be opening: measure it once nothing has moved for a while.
      const shape = () => p.evaluate(() => [...document.querySelectorAll('main *,nav *,body>*')].reduce((n, e) => { const b = e.getBoundingClientRect(); return (n * 31 + Math.round(b.x) + 7 * Math.round(b.y) + 13 * Math.round(b.width) + 17 * Math.round(b.height)) % 1e9 }, 0)).catch(() => Math.random());
      for (let k = 0, was = await shape(), still = 0; k < 40 && still < 3; k++) { await p.waitForTimeout(200); const now = await shape(); still = now === was ? still + 1 : 0; was = now }
      await p.addScriptTag({ path: path.join(__dirname, 'scan.js') });
      const found = await p.evaluate(t => vpScan(t), touch);
      if (dir) await p.screenshot({ path: `${dir}/${size}-${name}.png`, fullPage: !name.startsWith('edit') });
      if (name === 'edit-titles') errs = errs.filter(e => !/409/.test(e));      // seven windows add a title to one edit: the later ones are told so, and that is right
      for (const f of found) all.push({ size, screen: name, ...f });
      for (const e of new Set(errs)) all.push({ size, screen: name, kind: 'error', what: e, info: '' });
    }
    await c.close();
  }));
  await br.close();
  const g = {}; for (const f of all) (g[f.kind + ' | ' + f.screen + ' | ' + f.what] ||= { info: f.info, sizes: [] }).sizes.push(f.size);
  for (const [k, v] of Object.entries(g).sort()) console.log('FAIL', k, '|', v.info, '|', v.sizes.join(' '));
  if (dir) fs.writeFileSync(dir + '/screens.json', JSON.stringify(all, null, 1));
  console.log(all.length ? Object.keys(g).length + ' FAILED' : `ALL PASS: ${Object.keys(SCREENS).length} screens at ${only.length} sizes`); process.exitCode = all.length ? 1 : 0;
})();
