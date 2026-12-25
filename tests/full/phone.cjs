// The real phone over USB: every screen scanned, the main jobs done by touch, and the connection cut and restored.
// node phone.cjs URL (through box.py --run). Needs ADB; the phone must be awake and unlocked.
// Uses its own Chrome tab and reads no other. The microphone is a made-up tone: nothing around the phone is recorded.
const fs = require('fs'), path = require('path'), phone = require('./phone_tab.cjs'), { adb, wait, hold } = phone;
const base = process.argv.at(-1), port = new URL(base).port, seed = JSON.parse(process.env.VP_SEED), box = process.env.VP_BOX, dir = process.env.VP_SHOTS;
if (!path.basename(box).startsWith('vp-fullsuite-')) throw Error('disposable Studio only');
const site = 'http://localhost:' + port;
let bad = 0, t; const ok = (n, pass, info = '') => { if (!pass) bad++; console.log(pass ? 'PASS' : 'FAIL', '[phone]', n, pass ? '' : JSON.stringify(info)?.slice(0, 300)) };
const api = async u => (await fetch(base + u)).json(), sc = seed.scenes['The lighthouse message'] || Object.values(seed.scenes)[0];
const SCREENS = { home: '/#home', scenes: '/#scenes', scene: '/#scene/' + sc, 'scene-part': '/#scene/' + sc, 'scene-prep': '/#scene/' + sc, 'scene-rehearse': '/#scene/' + sc, 'scene-check': '/#scene/' + sc, takes: '/#takes', take: '/#take/' + seed.takes.a, cartoons: '/#make', cartoon: '/#project/' + seed.cartoon, library: '/#library', activity: '/#activity',
  projects: '/projects', 'project-page': '/projects#' + seed.projects['Spring show'], edit: '/edit', 'edit-open': '/edit?edit=' + seed.edit, learn: '/academy' };
const FAKE = `{const m=navigator.mediaDevices;if(m){const real=m.getUserMedia.bind(m);m.getUserMedia=async x=>{if(sessionStorage.vpMic==='real')return real(x);if(sessionStorage.vpMic==='no')throw new DOMException('no','NotAllowedError');
  const c=new AudioContext(),o=c.createOscillator(),d=c.createMediaStreamDestination();o.connect(d);o.start();await c.resume();(window.vpSound??=[]).push(c,o,d);for(let i=0;i<60&&!(c.state==='running'&&c.currentTime>.15);i++)await new Promise(r=>setTimeout(r,50));if(c.currentTime<=.15)throw Error('the stand-in microphone did not start: '+c.state);return d.stream}}}`;
const link = on => on ? adb('reverse', 'tcp:' + port, 'tcp:' + port) : adb('reverse', '--remove', 'tcp:' + port);

(async () => {
  t = await phone.open({ site, first: '/academy?vpcheck=1', before: FAKE, ports: [port] });
  const { send, ev, until, go } = t, tap = async E => await t.tap(E) || (ok('reach ' + E, false, t.bad.pop()), false);
  // A scene has steps, and on a phone each is a page of its own: she taps the one she needs.
  const step = async s => { const E = `document.querySelector('#scene [data-go=${s}]')`; if (await ev(`!!${E}?.offsetParent`)) { await tap(E); await wait(500) } };
  const $ = id => `document.getElementById('${id}')`, txt = (sel, t) => `[...document.querySelectorAll('${sel}')].find(e=>e.offsetParent&&e.textContent.trim().startsWith('${t}'))`;
  // Give the page a file the way the picker does, without touching the phone's own photos.
  const file = (sel, from, name, type) => ev(`(async()=>{const b=await(await fetch('${from}')).blob(),d=new DataTransfer();d.items.add(new File([b],'${name}',{type:'${type}'}));const i=document.querySelector('${sel}');i.files=d.files;i.dispatchEvent(new Event('change',{bubbles:true}));return b.size})()`);
  const parts = {
    async screens() {
      const scan = fs.readFileSync(path.join(__dirname, 'scan.js'), 'utf8'), slow = [];
      for (const [name, url] of Object.entries(SCREENS)) {
        t.errs.length = 0; await go(url, name.startsWith('edit') ? 2500 : 900); if (url.includes('#scene/')) await step(name.split('-')[1] || 'script'); await ev(`document.querySelectorAll('details').forEach(d=>d.open=true)`); await wait(200); await ev(scan + ';1');
        const found = await ev('vpScan(true)'), ms = await ev(`Math.round(performance.getEntriesByType('navigation')[0].loadEventEnd)`); if (ms > 2500) slow.push(name + ' ' + ms);
        if (dir) fs.writeFileSync(`${dir}/real-${name}.png`, await t.shot());
        ok('screen ' + name, !found.length && !t.errs.length, [...found.map(f => `${f.kind}: ${f.what} ${f.info}`), ...t.errs]);
      }
      ok('every screen loads within 2.5 s', !slow.length, slow);
    },
    async menu() {
      for (const from of ['take', 'cartoon', 'scene', 'library', 'edit-open']) { await go(SCREENS[from], from.startsWith('edit') ? 2500 : 1500); await tap(txt('nav.vp-areas a', 'Studio')); ok(`the menu works from ${from}`, await until(`/#home$/.test(location.href)`, 8), await ev('location.href')) }
      await go('/#home'); for (const [label, at] of [['Act', '#scenes'], ['Cartoons', '#make'], ['Studio', '#home'], ['Edit', '/edit'], ['Learn', '/academy']]) { await tap(txt('nav.vp-areas a', label)); ok('menu: ' + label, await until(`location.href.includes('${at}')`, 8), await ev('location.href')); await wait(500); await wait(1500); const gap = await ev(`0+Math.round(visualViewport.height-document.querySelector('nav.vp-areas').getBoundingClientRect().bottom)`); ok('the menu sits at the bottom of the screen on ' + label, Math.abs(gap) <= 2, [gap, await ev(`[innerWidth,innerHeight,visualViewport.width,visualViewport.height,visualViewport.scale,visualViewport.offsetTop,document.documentElement.clientHeight,document.documentElement.scrollWidth,scrollY].join()`)]) }
    },
    async rehearse() {
      await go('/#scene/' + sc); await step('part'); await tap($('toRehearse')); await ev(`(()=>{document.querySelectorAll('details').forEach(d=>d.open=true);const m=${$('mode')};m.value='tap';m.dispatchEvent(new Event('change',{bubbles:true}))})()`);
      await ev(`sessionStorage.vpMic='no'`); await tap($('start')); ok('with the microphone refused, it says what to do', await until(`/microphone|mic/i.test(${$('status')}.textContent+(document.querySelector('dialog[open]')?.innerText||''))`, 10), await ev(`${$('status')}.textContent`));
      await ev(`sessionStorage.vpMic='yes'`); await go('/#scene/' + sc); await step('part'); await tap($('toRehearse')); await ev(`(()=>{document.querySelectorAll('details').forEach(d=>d.open=true);const m=${$('mode')};m.value='tap';m.dispatchEvent(new Event('change',{bubbles:true}))})()`);
      await tap($('start')); ok('the run starts on the phone', await until(`!/Ready when you are/.test(${$('who')}.textContent)`, 25), await ev(`${$('status')}.textContent`));
      for (let i = 0; i < 16 && !await ev(`${$('result')}.textContent.trim().length>20`); i++) { const nx = await ev(`!!(${$('next')}&&${$('next')}.offsetParent&&!${$('next')}.disabled)`); if (nx) await tap($('next')); else await wait(900) }
      ok('the run ends with a result', await until(`${$('result')}.textContent.trim().length>20`, 60), await ev(`${$('result')}.textContent`));
    },
    async cartoon() {
      await go('/#project/' + seed.cartoon); await tap(`document.querySelector('[data-rec]')`); ok('recording shows on the button', await until(`!!document.querySelector('.rec')`, 8)); await wait(2500); await tap(`document.querySelector('.rec')`);
      ok('the line recorded on the phone is kept', await hold(async () => (await api('/api/make/' + seed.cartoon)).shotlist.some(s => s.lines.some(l => l.recorded && l.mine))), await ev(`[document.querySelector('dialog[open]')?.innerText,document.querySelector('#pjShots .bad,.line-notice,[role=alert]')?.innerText,[...document.querySelectorAll('#project *')].filter(e=>e.querySelector(':scope>.line-copy')).map(e=>e.innerText)]`));
    },
    async take() {
      const src = seed.media?.a || (await api('/api/editor')).assets.find(a => a.source.includes(seed.takes.a)).source, before = (await api('/api/takes')).length;
      await go('/#takes'); ok('a video is chosen', await file('#takeFile', '/media/' + src, 'phone.mp4', 'video/mp4') > 1000);
      ok('the take uploads from the phone', await hold(async () => (await api('/api/takes')).length > before, 40), await ev(`${$('sendState')}.textContent`));
      await go('/#take/' + seed.takes.a, 1500); const v = await ev(`(async()=>{const v=${$('tkVideo')};v.muted=true;await v.play().catch(()=>0);await new Promise(r=>setTimeout(r,1500));const t=v.currentTime;v.pause();v.currentTime=Math.max(0,v.duration-1);await new Promise(r=>{v.onseeked=r;setTimeout(r,5000)});return{t,at:v.currentTime,d:v.duration,err:v.error?.message}})()`);
      ok('a take plays and jumps to the end', v.t > .5 && v.at > v.d - 1.5, v);
    },
    async edit() {
      await go('/edit?edit=' + seed.edit, 3000); ok('the saved edit opens', await until(`!${$('editor')}.hidden`), await ev(`${$('status')}.textContent`));
      ok('the timeline is there', await until(`!!${$('vloFrame')}.contentWindow?.timeline`, 15)); await tap($('playSequence')); await wait(2500);
      const h = await ev(`${$('playhead')}.valueAsNumber`); ok('the sequence plays', h > .5, h);
      for (const t of await ev(`[...document.querySelectorAll('.tool-tabs button')].filter(b=>b.offsetParent).map(b=>b.dataset.show)`)) { await tap(`document.querySelector('.tool-tabs [data-show=${t}]')`); const now = await ev(`[document.body.dataset.tool,document.documentElement.scrollWidth,innerWidth,[...document.querySelectorAll('body *')].filter(e=>e.getBoundingClientRect().right>innerWidth+1&&e.checkVisibility()).slice(0,4).map(e=>e.tagName+'#'+e.id+'.'+e.className+Math.round(e.getBoundingClientRect().right))]`); ok('editor tab ' + t, now[0] === t && now[1] <= now[2] + 1, now) }
    },
    // The phone's own keyboard: it covers half the page, and its letters come from Android, not from the browser's tools.
    async keys() {
      const type = s => adb('shell', 'input', 'text', s.replace(/ /g, '%s')), up = () => /mInputShown=true/.test(adb('shell', 'dumpsys', 'input_method')), front = () => /com.android.chrome/.test(adb('shell', 'dumpsys', 'window').split('\n').find(l => /mCurrentFocus/.test(l)) || '');
      const box = async (name, E, words, kept) => {
        if (!await tap(E)) return; ok(`${name}: the keyboard comes up`, await hold(async () => up(), 6)); await wait(900);
        const at = await ev(`(()=>{const b=${E}.getBoundingClientRect(),v=visualViewport;return[Math.round(b.top-v.offsetTop),Math.round(b.bottom-v.offsetTop),Math.round(v.height),document.activeElement===${E},document.hasFocus()]})()`);
        ok(`${name}: what she types in stays in view above it`, at[0] < at[2] - 30 && at[1] > 30, at); if (!at[3] || !at[4] || !front()) return ok(`${name}: the page has the keyboard`, false, at);
        await ev(`(e=>{e.setSelectionRange(e.value.length,e.value.length)})(${E})`); type(words); await wait(900); ok(`${name}: the words arrive`, (await ev(`${E}.value`)).includes(words.trim()), await ev(`${E}.value`));
        if (up()) adb('shell', 'input', 'keyevent', 'KEYCODE_BACK'); await wait(700); if (kept) ok(`${name}: and are saved`, await hold(kept, 15));
      };
      await go('/#scene/' + sc); await step('script'); await box('scene title', $('title'), ' boat', async () => /boat/.test(JSON.stringify(await api('/api/scenes/' + sc))));
      await go('/#project/' + seed.cartoon, 1500); await box('storyboard line', `document.querySelector('.sbshot textarea.lt')`, ' ahoy', async () => /ahoy/.test(JSON.stringify((await api('/api/make/' + seed.cartoon)).shotlist)));
      await go('/#scene/' + sc); await step('part'); const S = `[...document.querySelectorAll('#cast select')].find(e=>e.offsetParent)`; await tap(S); await wait(900); const was = await ev(`${S}.value`); if (front() || /PopupWindow|chrome/i.test(adb('shell', 'dumpsys', 'window').split('\n').find(l => /mCurrentFocus/.test(l)) || '')) { for (const k of ['DPAD_DOWN', 'DPAD_DOWN', 'ENTER']) { adb('shell', 'input', 'keyevent', 'KEYCODE_' + k); await wait(250) } await wait(900); ok('a voice is chosen from the phone’s own list', await ev(`${S}.value`) !== was, was) }
    },
    // The same pages held sideways: only this tab is told so, the phone's own setting is left alone.
    async sideways() {
      const scan = fs.readFileSync(path.join(__dirname, 'scan.js'), 'utf8'), v = await ev(`[innerWidth,innerHeight]`); await t.send('Emulation.setDeviceMetricsOverride', { width: 854, height: 384, deviceScaleFactor: 0, mobile: true });
      try { for (const name of ['home', 'scene', 'scene-part', 'scene-prep', 'scene-rehearse', 'scene-check', 'take', 'cartoon', 'library', 'project-page', 'edit-open', 'learn']) { await go(SCREENS[name], name.startsWith('edit') ? 2200 : 700); if (name.startsWith('scene')) await step(name.split('-')[1] || 'script'); await ev(scan + ';1'); const found = await ev('vpScan(true)'), room = await ev(`(()=>{const n=document.querySelector('nav.vp-areas')?.getBoundingClientRect();return[innerWidth,innerHeight,Math.round(n?.height||0)]})()`); if (dir) fs.writeFileSync(`${dir}/sideways-${name}.png`, await t.shot()); ok('sideways: ' + name, !found.length && room[2] < room[1] / 3, [found.map(f => `${f.kind}: ${f.what} ${f.info}`).slice(0, 5), room]) } }
      finally { await t.send('Emulation.clearDeviceMetricsOverride') }
    },
    // One finger press in ten that does nothing would be maddening: the editor's tabs, many times over.
    async tabs() {
      await go('/edit?edit=' + seed.edit, 3000); const names = await ev(`[...document.querySelectorAll('.tool-tabs button')].filter(b=>b.offsetParent).map(b=>b.dataset.show)`), missed = []; let n = 0;
      for (let k = 0; k < 40; k++) { const x = names[(k * 3 + (k / names.length | 0)) % names.length]; await tap(`document.querySelector('.tool-tabs [data-show=${x}]')`); n++; const now = await ev('document.body.dataset.tool'); if (now !== x) missed.push([k, x, now]) }
      ok(`${n} presses on the editor’s tabs, none missed`, !missed.length, missed);
    },
    // The real microphone, for two seconds, in the disposable Studio only: the recording is deleted with it.
    async mic() {
      const g = await t.send('Browser.grantPermissions', { origin: site, permissions: ['audioCapture'] }); if (g.error) return console.log('NOTE [phone] the real microphone was not tested: Chrome would have to ask the owner', g.error.message);
      try {
        await go('/#project/' + seed.cartoon); await ev(`sessionStorage.vpMic='real'`); await go('/#project/' + seed.cartoon, 1500); const R = `[...document.querySelectorAll('[data-rec]')].filter(e=>e.offsetParent&&!e.disabled).at(-1)`, num = +await ev(`${R}.dataset.rec`); await tap(R);
        const on = await until(`!!document.querySelector('.rec')`, 8); ok('the phone’s own microphone records', on, await ev(`document.querySelector('dialog[open]')?.innerText`)); if (!on) return; await wait(2200); await tap(`document.querySelector('.rec')`);
        const lines = async () => (await api('/api/make/' + seed.cartoon)).shotlist.flatMap(s => s.lines), l = await hold(async () => (await lines()).find(l => l.recorded && l.mine && l.n === num) || (await lines()).filter(l => l.recorded && l.mine).at(-1), 20); ok('and the line is kept', l, await ev(`document.querySelector('[role=alert]')?.innerText`));
        const all = require('child_process').execFileSync(process.env.VP_PY || 'python', ['-c', `import sys,wave,array,pathlib
f=max(pathlib.Path(sys.argv[1]).rglob('*.wav'),key=lambda p:p.stat().st_mtime)
w=wave.open(str(f));a=array.array('h',w.readframes(w.getnframes()));print(round(w.getnframes()/w.getframerate(),1),max(map(abs,a)),len(set(a)))`, path.join(box, 'pipeline', 'animate', seed.cartoon)], { encoding: 'utf8' }).trim().split(' ').map(Number);
        ok('with real sound in it (the quiet before it is cut off)', all[0] > .3 && all[0] < 6 && all[1] > 3 && all[2] > 5, all); console.log('NOTE [phone] seconds, loudest sample, different values:', all.join(' '));
      } finally { await ev(`sessionStorage.vpMic='yes'`); await t.send('Browser.resetPermissions') }
    },
    async connection() {
      await go('/#project/' + seed.cartoon); link(false); const cut = Date.now(); await ev(`location.hash='#takes'`); const said = await until(`/Can.t reach the Studio/.test(document.querySelector('#takes').innerText)`, 30); console.log('NOTE [phone] said so after', Math.round((Date.now() - cut) / 100) / 10, 's', await ev(`document.querySelector('#takes').innerText.slice(-160)`));
      ok('with the connection cut, the page says so', said, (await ev('document.body.innerText')).slice(0, 200));
      link(true); await tap(txt('#takeList button','Try again')); ok('Try again brings the list back', await until(`!!document.querySelector('#takeList a, #takeList button, #takeList .card')&&!/Can.t reach/.test(document.querySelector('#takes').innerText)`, 25), await ev(`document.querySelector('#takes').innerText.slice(0,200)`));
    },
  };
  const only = process.env.VP_PHONE_PARTS?.split(',');
  for (const [k, f] of Object.entries(parts)) { if (only && !only.includes(k)) continue; t.errs.length = 0; const from = Date.now(); try { await f() } catch (e) { ok(k + ' can be finished', false, e.message) }
    if (k !== 'screens' && k !== 'connection') ok(k + `: no page errors (${Math.round((Date.now() - from) / 1000)} s)`, !t.errs.length, t.errs) }
  console.log(bad ? bad + ' FAILED' : 'ALL PASS'); process.exitCode = bad ? 1 : 0;
})().catch(e => { console.log('FAIL', e.message); process.exitCode = 1 }).finally(async () => {
  await t?.close();
  setTimeout(() => process.exit(), 500);
});
