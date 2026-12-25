// The PIN: what it keeps out, what a wrong one says, and what happens to work when a sign-in runs out in the middle of it.
// VP_TEST_PIN=… node signin.cjs URL (through box.py --run). The PIN is made up; the live Studio isn't involved.
const { chromium, unfold } = require('./hands.cjs'), base = process.argv.at(-1), PIN = process.env.VP_TEST_PIN, seed = JSON.parse(process.env.VP_SEED);
let bad = 0; const ok = (n, pass, info = '') => { if (!pass) bad++; console.log(pass ? 'PASS' : 'FAIL', '[sign-in]', n, pass ? '' : JSON.stringify(info)?.slice(0, 500)) };
const until = async (f, s = 15) => { for (const e = Date.now() + s * 1000; Date.now() < e;) { const v = await f(); if (v) return v; await new Promise(r => setTimeout(r, 250)) } return null };
(async () => {
  const br = await chromium.launch({ channel: 'chrome' }), c = await br.newContext({ viewport: { width: 1366, height: 768 } }), p = await c.newPage(); p.setDefaultTimeout(9000);
  const sign = async (page, pin = PIN) => { await page.goto(base + '/login'); await page.locator('[name=pin]').fill(pin); await page.getByRole('button', { name: 'Open' }).click(); await page.waitForLoadState() };
  // Nothing is given away to somebody who hasn't signed in.
  for (const u of ['/', '/edit', '/projects', '/academy', '/index.html', '/project-bar.js', '/vlo/index.html']) { const r = await fetch(base + u, { redirect: 'manual' }); ok(`${u} asks for the PIN`, r.status === 303 && r.headers.get('location') === '/login', r.status) }
  for (const u of ['/api/scenes', '/api/takes', '/api/make', '/api/library', '/api/jobs', '/api/editor', '/api/productions', '/api/academy', '/api/settings', '/api/voices', '/api/make/' + seed.cartoon, '/api/takes/' + seed.takes.a, '/media/voicebank/captain.wav', '/takes/x.webm']) { const r = await fetch(base + u, { redirect: 'manual' }), t = await r.text(); ok(`${u} gives nothing away`, [401, 303].includes(r.status) && t.length < 200, [r.status, t.slice(0, 80)]) }
  for (const u of ['/api/scenes', '/api/make/new', '/api/library/voice', '/api/takes/upload', '/api/editor/save']) { const r = await fetch(base + u, { method: 'POST', body: '{}', redirect: 'manual' }); ok(`${u} changes nothing without it`, r.status === 401, r.status) }
  const forged = await fetch(base + '/api/scenes', { headers: { Cookie: 'st=' + (Math.floor(Date.now() / 1000) + 9e6) + '.' + 'a'.repeat(64) } }); ok('a made-up sign-in is refused', forged.status === 401, forged.status);
  // A wrong one, then the right one.
  await sign(p, '0000'); ok('a wrong PIN says how many tries are left', /4 tries left/.test(await p.locator('body').innerText()), await p.locator('body').innerText());
  await sign(p); ok('the right one opens the Studio', await until(() => p.locator('nav').first().isVisible()), p.url());
  // The sign-in runs out while she is typing. What she wrote has to be there when she comes back.
  const words = 'Kept, even though the sign-in ran out.';
  const work = {
    scene: { url: '/#scene/' + seed.scenes['The lighthouse message'], box: '#text', type: t => p.locator('#text').fill('KEEPER: ' + t + '\nGULL: Good.'), saved: async () => (await (await c.request.get(base + '/api/scenes/' + seed.scenes['The lighthouse message'])).json()).text.includes(words) },
    cartoon: { url: '/#project/' + seed.cartoon, box: '.sbshot textarea.lt', type: t => p.locator('.sbshot textarea.lt').first().fill(t), saved: async () => JSON.stringify(await (await c.request.get(base + '/api/make/' + seed.cartoon)).json()).includes(words) },
    project: { url: '/projects#' + seed.projects['Spring show'], box: '#f-logline', type: t => p.locator('#f-logline:visible').fill(t), saved: async () => JSON.stringify(await (await c.request.get(base + '/api/productions/' + seed.projects['Spring show'])).json()).includes(words) },
  };
  for (const [name, w] of Object.entries(work)) {
    try {
      await sign(p); await p.goto('about:blank'); await p.goto(base + w.url); await p.waitForTimeout(1500); if (name === 'project') await p.getByRole('button', { name: /^Edit/ }).first().click(); if (name === 'scene') await unfold(p.locator('#scriptBox')); await p.locator(w.box).first().waitFor(); await c.clearCookies(); await w.type(words);
      if (name === 'project') await p.getByRole('button', { name: /^Save/ }).first().click();
      const said = await until(async () => p.getByRole('alert').getByRole('link', { name: /PIN/ }).isVisible(), 14);
      ok(`${name}: the page says that a sign-in is needed`, said, (await p.locator('body').innerText()).slice(0, 300));
      const other = await c.newPage(); await sign(other); await other.close();       // signs in again beside it
      const kept = await until(w.saved, 25);
      if (!kept) { const again = p.getByRole('button', { name: /^(Save|Try again)/ }).first(); if (await again.isVisible().catch(() => 0)) await again.click() }
      ok(`${name}: the notice goes away by itself`, await until(async () => !await p.getByRole('alert').getByRole('link', { name: /PIN/ }).isVisible(), 35)); ok(`${name}: once signed in again, what was typed is saved`, kept || await until(w.saved, 12), await p.locator('body').innerText().then(t => t.slice(0, 200)));
    } catch (e) { ok(name + ' can be finished', false, e.message.slice(0, 250)) }
  }
  console.log(bad ? bad + ' FAILED' : 'ALL PASS'); await br.close(); process.exit(bad ? 1 : 0);
})().catch(e => { console.log('FAIL', e.message); process.exit(1) });
