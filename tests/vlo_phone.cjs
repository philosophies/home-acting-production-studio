// Shakedown on a real phone: Chrome over USB, driven by touch, with real exports. The phone must be awake and unlocked.
// Run only through Validation/tests/acceptance_studio.py --run node <this file>, with VP_PHONE_PART=film, edit, effects, care or pages.
// Needs adb (ADB) and VP_VLO_VALIDATION_PYTHON. It uses its own Chrome tab and reads no other tab.
const {execFileSync, execFile} = require('node:child_process'), {promisify} = require('node:util'), fs = require('node:fs'), path = require('node:path');
const run = promisify(execFile), base = process.argv[2], port = new URL(base).port, root = process.env.VP_ROOT, part = process.env.VP_PHONE_PART || 'film';
if (!path.basename(root || '').startsWith('vp-acceptance-')) throw Error('disposable Studio only');
const adb = (...a) => execFileSync(process.env.ADB, a, {encoding: 'utf8'}), site = 'http://localhost:' + port, wait = ms => new Promise(r => setTimeout(r, ms));
let bad = 0, tab, ws;
const ok = (name, pass, info = '') => {if (!pass) bad++; console.log(pass ? 'PASS' : 'FAIL', name, pass ? '' : JSON.stringify(info))};
const ff = (...a) => run('ffmpeg', ['-v', 'error', '-y', ...a]);
const probe = async f => JSON.parse((await run('ffprobe', ['-v', 'error', '-show_streams', '-show_format', '-of', 'json', f])).stdout);
// Loudness of half a second, and the average colour of one frame.
const level = async (f, t) => +/max_volume: (\S+)/.exec((await run('ffmpeg', ['-ss', t, '-t', .5, '-i', f, '-af', 'volumedetect', '-f', 'null', '-'].map(String))).stderr)[1];
const colour = async (f, t) => [...(await run('ffmpeg', ['-v', 'error', '-ss', t, '-i', f, '-frames:v', 1, '-vf', 'crop=iw/2:ih/8:iw/4:ih/4,scale=1:1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'].map(String), {encoding: 'buffer'})).stdout];
async function film(title, args) {
  const r = await fetch(base + '/api/make/new', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({title})}), {id} = await r.json();
  await ff(...args, path.join(root, 'pipeline/animate', id, id + '_final.mp4'));
}
async function sounds() {
  for (const [kind, hz, s] of [['music', 220, 8], ['effects', 880, 1]]) {
    const dir = path.join(root, 'pipeline/edits/audio', kind); fs.mkdirSync(dir, {recursive: true});
    await ff('-f', 'lavfi', '-i', `sine=frequency=${hz}:duration=${s}`, path.join(dir, kind + '.wav'));
  }
}
const small = title => film(title, ['-f', 'lavfi', '-i', 'testsrc2=s=360x640:r=30:d=10', '-f', 'lavfi', '-i', 'sine=440:d=10', '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac']);

(async () => {
  adb('reverse', 'tcp:' + port, 'tcp:' + port); adb('forward', 'tcp:9333', 'localabstract:chrome_devtools_remote');
  const made = part === 'film' ? Promise.all([sounds(),      // like a phone recording: HEVC, 720 x 1280, 100 s; red, then green, then blue
    film('Long phone take', ['-f', 'lavfi', '-i', 'color=red:s=720x1280:r=30:d=40', '-f', 'lavfi', '-i', 'color=green:s=720x1280:r=30:d=40', '-f', 'lavfi', '-i', 'color=blue:s=720x1280:r=30:d=20.5',
      '-f', 'lavfi', '-i', 'sine=440:d=100.45', '-filter_complex', '[0][1][2]concat=n=3', '-c:v', 'libx265', '-preset', 'ultrafast', '-tag:v', 'hvc1', '-x265-params', 'log-level=error', '-pix_fmt', 'yuv420p', '-c:a', 'aac'])]) : Promise.all([sounds(), small('Moving picture')]);
  await made;
  adb('shell', 'am', 'start', '-a', 'android.intent.action.VIEW', '-d', site + '/edit?check=1', '-p', 'com.android.chrome');
  for (let i = 0; i < 20 && !tab; i++) {await wait(500); tab = (await (await fetch('http://127.0.0.1:9333/json')).json().catch(() => [])).find(t => t.type === 'page' && t.url.startsWith(site))}
  if (!tab) throw Error('Chrome did not open the test page');
  ws = new WebSocket(tab.webSocketDebuggerUrl); await new Promise((r, j) => {ws.onopen = r; ws.onerror = () => j(Error('no connection to the tab'))});
  let id = 0, refuse = null; const waiting = new Map(), errors = [];
  const send = (method, params = {}) => new Promise((r, j) => {const n = ++id, t = setTimeout(() => j(Error('the phone did not answer ' + method)), 15000); waiting.set(n, m => {clearTimeout(t); r(m)}); ws.send(JSON.stringify({id, method, params}))});
  setTimeout(() => {console.log('FAIL gave up after 150 s'); process.exit(1)}, 150000).unref();
  ws.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.id) return waiting.get(m.id)?.(m);
    if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails.exception?.description?.slice(0, 200));
    if (m.method === 'Network.responseReceived' && m.params.response.status >= 400) errors.push(m.params.response.status + ' ' + m.params.response.url);
    if (m.method === 'Page.javascriptDialogOpening') send('Page.handleJavaScriptDialog', {accept: true});
    if (m.method === 'Fetch.requestPaused') send(refuse?.() ? 'Fetch.failRequest' : 'Fetch.continueRequest', {requestId: m.params.requestId, ...(refuse?.now ? {errorReason: 'TimedOut'} : {})});
  };
  const ev = async x => {
    const m = await send('Runtime.evaluate', {expression: `(async()=>{const $=s=>document.querySelector(s),V=$('#vloFrame')?.contentWindow,D=V?.document;return JSON.stringify(await(${x}))})()`, awaitPromise: true, returnByValue: true, userGesture: true});
    if (m.result?.exceptionDetails) throw Error(x.slice(0, 80) + ': ' + m.result.exceptionDetails.exception?.description?.slice(0, 200));
    const v = m.result?.result?.value; return v === undefined ? null : JSON.parse(v);
  };
  const until = async (x, s = 12) => {for (let i = 0; i < s * 5; i++) {const v = await ev(x).catch(() => null); if (v) return v; await wait(200)} return ev(x).catch(e => e.message)};
  const touch = (type, x, y) => send('Input.dispatchTouchEvent', {type, touchPoints: type === 'touchEnd' ? [] : [{x, y}]});
  const tap = async (x, y) => {await touch('touchStart', x, y); await wait(40); await touch('touchEnd'); await wait(500)};
  const drag = async (x, y, dx) => {await touch('touchStart', x, y); for (let i = 1; i <= 12; i++) {await touch('touchMove', x + dx * i / 12, y + i / 6); await wait(16)} await wait(60); await touch('touchEnd'); await wait(900)};
  const press = async E => {        // a real tap, and only if a finger could reach it
    if (!E.startsWith('[...')) E = `$('${E}')`;
    for (let k = 0; k < 4; k++) {
      const s = await ev(`(()=>{const e=${E};if(!e)return null;const b=e.getBoundingClientRect(),x=b.left+b.width/2,y=b.top+b.height/2,h=document.elementFromPoint(x,y);return {x,y,off:!!e.disabled,hit:!!h&&(h===e||e.contains(h))}})()`);
      if (s?.hit && !s.off) return tap(s.x, s.y);
      if (s && !s.hit) await ev(`(${E}.scrollIntoView({block:'nearest'}),scrollBy(0,${E}.getBoundingClientRect().top-430),1)`);
      await wait(400);
    }
    ok('reach ' + E, false, 'covered, disabled or missing');
  };
  const button = (label, inside = 'body') => `[...document.querySelectorAll('${inside} button')].find(b=>b.textContent.trim()==='${label}'&&b.offsetParent)`;
  const status = () => ev(`$('#status').textContent`), says = (text, s) => until(`$('#status').textContent.includes('${text}')`, s);
  // A test reload skips Chrome's own leave question; the Studio's kept draft is what is under test.
  const go = async url => {await ev(`(addEventListener('beforeunload',e=>e.stopImmediatePropagation(),true),1)`).catch(() => 0); await send('Page.navigate', {url: site + url}); await wait(700); await until(`document.readyState==='complete'`)};
  const editor = async () => {await go('/edit?check=1'); await until(`$('#status').textContent&&!$('#status').textContent.startsWith('Loading')&&V.timeline`)};
  const add = async name => {await press('[data-show=media]'); await press(`[...document.querySelectorAll('#assets .asset')].find(a=>a.textContent.includes('${name}'))?.querySelectorAll('button')[1]`)};
  const clips = () => ev(`V.timeline.getState().clips.map(c=>[+(c.start/V.tps).toFixed(2),+(c.timelineDuration/V.tps).toFixed(2),+(c.offset/V.tps).toFixed(2)]).sort((a,b)=>a[0]-b[0])`);
  const count = n => until(`V.timeline.getState().clips.length===${n}`, 8);
  const box = sel => ev(`(()=>{$('#vloFrame').scrollIntoView({block:'center'});const f=$('#vloFrame').getBoundingClientRect(),b=[...D.querySelectorAll('${sel}')].sort((a,b)=>a.getBoundingClientRect().left-b.getBoundingClientRect().left)[0]?.getBoundingClientRect();return b&&[f.left+b.left,f.top+b.top,b.width,b.height]})()`);
  const save = async title => {if (title) await ev(`(()=>{const t=$('#title');t.focus();t.value='${title}';t.dispatchEvent(new Event('input',{bubbles:true}));t.blur();return 1})()`); await press('#save'); ok('save', await says('Edit saved') === true, await status())};
  const length = () => ev(`parseFloat($('#duration').textContent)`);
  const picture = async name => {const s = await send('Page.captureScreenshot', {format: 'png'}); if (process.env.VP_PHONE_SHOTS && s.result?.data) fs.writeFileSync(path.join(process.env.VP_PHONE_SHOTS, part + '-' + name + '.png'), Buffer.from(s.result.data, 'base64'))};
  // Export by touch, render it as the job runner would, then open it on the phone and play it.
  const exported = async (title, want, expected) => {
    await press('#export');
    const asked = await until(`$('[role=alertdialog],[role=dialog],dialog[open]')?.textContent`);
    ok(`the export question says it is ${want}`, String(asked).includes(want), asked); await picture('question');
    await press(button('Queue export')); ok('export requested', await says('Export requested') === true, await status());
    const edit = (await (await fetch(base + '/api/editor')).json()).edits.find(e => e.plan.title === title), dir = path.join(root, 'pipeline/edits', edit.id, 'exports');
    const job = fs.readdirSync(dir).find(f => f.endsWith('.json') && !fs.existsSync(path.join(dir, f.replace('json', 'mp4')))).slice(0, -5), t = Date.now();
    await run(process.env.VP_VLO_VALIDATION_PYTHON, [path.join(root, 'pipeline/studio_edit.py'), 'render', edit.id, job], {timeout: 300000});
    const file = path.join(dir, job + '.mp4'), p = await probe(file), v = p.streams.find(s => s.codec_type === 'video'), a = p.streams.find(s => s.codec_type === 'audio');
    console.log(`     rendered ${(+p.format.duration).toFixed(2)} s in ${((Date.now() - t) / 1000).toFixed(0)} s`);
    ok(`the MP4 is as long as the edit (${expected.toFixed(2)} s)`, Math.abs(v.duration - expected) < .1 && Math.abs(a.duration - expected) < .1, [v.duration, a?.duration]);
    ok('it is H.264 and AAC', v.codec_name === 'h264' && a.codec_name === 'aac', [v.codec_name, a.codec_name]);
    await press('[data-show=edits]'); await press('#reload'); await until(`$('#outputs a')`);
    const got = await ev(`fetch($('#outputs a').href).then(async r=>[r.status,(await r.arrayBuffer()).byteLength])`);
    ok('the phone downloads all of it', got[0] === 200 && got[1] === fs.statSync(file).size, [got, fs.statSync(file).size]);
    await press(button('Watch', '#outputs')); await until(`$('#player').readyState>=2`);
    await ev(`(()=>{const v=$('#player');v.currentTime=0;v.play();return 1})()`); await wait(2200);
    const seen = await ev(`(()=>{const v=$('#player');return {d:v.duration,t:v.currentTime,frames:v.getVideoPlaybackQuality().totalVideoFrames,sound:v.webkitAudioDecodedByteCount,muted:v.muted||!v.volume,error:v.error?.code||null}})()`);
    ok('the phone plays it with sound', Math.abs(seen.d - expected) < .15 && seen.t > 1 && seen.frames > 20 && seen.sound > 0 && !seen.muted && !seen.error, seen);
    await ev(`(()=>{$('#player').currentTime=${expected - 1.5};return 1})()`);
    ok('it plays to the end', await until(`$('#player').ended`, 8) === true, await ev(`[$('#player').currentTime,$('#player').paused]`)); await picture('watch');
    return {file, v};
  };
  try {
    await send('Runtime.enable'); await send('Network.enable'); await send('Page.enable'); await editor();
    const view = await ev(`[document.visibilityState,innerWidth,innerHeight,navigator.userAgent.match(/Chrome\\S+/)[0]]`); console.log('phone', view.join(' '));
    if (view[0] !== 'visible') throw Error('the phone screen is off, locked or showing another app');

    if (part === 'film') {
      await add('Long phone take'); await until(`Math.abs(parseFloat($('#duration').textContent)-100.5)<.1`);
      ok('adding a video adds all 100.5 seconds', Math.abs(await length() - 100.5) < .1, await length());
      await press('[data-show=titles]'); await press('#addTitle'); await press('#addCredits'); ok('title and credits', await ev(`document.querySelectorAll('#textItems input').length>0&&!$('#textIssue').textContent`), await ev(`$('#textIssue').textContent`));
      await press('[data-show=sound]'); for (const k of ['music', 'effects']) await ev(`(()=>{const c=$('#${k}Choice');c.value=[...c.options].find(o=>o.value).value;c.dispatchEvent(new Event('change',{bubbles:true}));return 1})()`);
      await press('#addMusic'); await press(button('Fill to end of cut', '#musicTracks')); await press('#addEffect'); ok('music and an effect', await ev(`$('#musicTracks').children.length&&$('#effectsTracks').children.length&&!$('#audioIssue').textContent`), await ev(`$('#audioIssue').textContent`));
      await press('[data-show=cut]'); await press('#playSequence'); await wait(1500); const head = +await ev(`$('#playhead').value`); ok('Play sequence runs', head > .5, head); await press('#stopSequence');
      await save('Long film');
      const {file} = await exported('Long film', '1 min 4', 100.5), seen = [await colour(file, 20), await colour(file, 60), await colour(file, 90)];
      ok('red, green and blue parts are all in the film', seen.every((c, i) => c[i] > 90 && c.every((x, j) => j === i || x < 60)), seen);
      const loud = [await level(file, 5), await level(file, 50), await level(file, 99.5)]; ok('sound from start to end', loud.every(x => x > -40), loud);
    }
    if (part === 'edit') {
      await add('Moving'); await count(1); await until(`Math.abs(parseFloat($('#duration').textContent)-10)<.1`); await wait(900);
      const all = await clips(), b = await box('[data-testid=timeline-clip]'), px = b[2] / all[0][1]; ok('the whole film fits the screen', Math.abs(all[0][1] - 10) < .1 && b[0] + b[2] <= view[1], [all, b]);
      let h = await box('[data-testid=timeline-clip-resize-handle-right]'); await drag(h[0] + h[2] / 2, h[1] + 25, -80); let c = await clips(); ok('drag the end', Math.abs(c[0][1] - (10 - 80 / px)) < .3, c);
      h = await box('[data-testid=timeline-clip-resize-handle-left]'); await drag(h[0] + h[2] / 2, h[1] + 25, 40); c = await clips(); ok('drag the start', Math.abs(c[0][0] - 40 / px) < .3, c);
      await press('[data-vlo=pack]'); await wait(500); let g = await clips(); ok('close gaps', g[0][0] === 0 && Math.abs(g[0][1] - c[0][1]) < .02, g);
      h = await box('[data-testid=timeline-clip-resize-handle-right]'); await drag(h[0] + h[2] / 2, h[1] + 25, 30); c = await clips(); ok('make it longer again', c[0][1] > g[0][1] + .5, c);
      h = await box('[data-testid=timeline-ruler] canvas'); await drag(h[0] + 100, h[1] + 14, 30); const at = +await ev(`$('#playhead').value`); ok('drag the playhead', Math.abs(at - 50 / px) < .3, [at, 50 / px]);
      h = await box('[aria-label="Split Clip (Cut)"]'); await tap(h[0] + h[2] / 2, h[1] + h[3] / 2); ok('scissors split', await count(2) === true, await clips()); await wait(600);
      await press('#undo'); ok('undo', await count(1) === true, await clips()); await press('#redo'); ok('redo', await count(2) === true, await clips());
      await add('lighthouse'); ok('add another', await count(3) === true, await clips()); await wait(900);
      const was = await clips(); await press('[data-vlo=earlier]'); await wait(700); c = await clips(); ok('move earlier', Math.abs(c[1][1] - was[2][1]) < .02, c);
      await press('[data-vlo=remove]'); ok('remove', await count(2) === true, await clips()); await press('#undo'); await count(3); await wait(500);
      await press('[data-vlo=overlay]'); ok('overlay', await until(`new Set(V.timeline.getState().clips.map(c=>c.trackId)).size===2`) === true, await clips()); await wait(600);
      await ev(`(()=>{const f=$('#format');f.value='landscape';f.dispatchEvent(new Event('change',{bubbles:true}));return 1})()`);
      await save('Layered film'); const long = await length(); await picture('timeline');
      const {v} = await exported('Layered film', String(+long.toFixed(1)) + ' seconds', long); ok('landscape framing', v.width === 1280 && v.height === 720, [v.width, v.height]);
    }
    if (part === 'effects') {
      await add('Moving'); await count(1); await until(`Math.abs(parseFloat($('#duration').textContent)-10)<.1`); await add('lighthouse'); await count(2); await wait(900); const before = await length();
      const card = '#clips .clip.selected', open = async name => {if (!await ev(`$('#clipInspector').open`)) await press('#clipInspector>summary'); if (!await ev(`$('${card} [data-effect=${name}]').open`)) await press(`${card} [data-effect=${name}]>summary`)};
      const choose = async (name, value) => {await open(name); await ev(`(()=>{const s=$('${card} [data-effect=${name}] select');s.value='${value}';s.dispatchEvent(new Event('change',{bubbles:true}));return 1})()`); await wait(700)};
      const middle = () => ev(`(()=>{const c=$('#layerCanvas');return [...c.getContext('2d').getImageData(c.width*.31|0,c.height*.3|0,1,1).data].slice(0,3)})()`);
      await press('[data-show=cut]'); const second = (await clips())[1][1];
      await choose('crossfade', '1'); await wait(2600); await choose('speed', '0.5'); ok('half speed makes the clip twice as long', Math.abs(await length() - before - second) < .1, [before, second, await length()]);
      await choose('color', 'mono'); await wait(700); const grey = await middle(); ok('black and white shows in the preview', Math.max(...grey) - Math.min(...grey) < 12, grey);
      await open('picture'); await press(button('Fill the frame', card)); await wait(700); await choose('picture', 'in');
      await open('markers'); await press(button('Add marker at playhead', card)); await wait(600); ok('marker', await ev(`V.timeline.getState().clips.some(c=>c.components.some(x=>x.type==='markers'&&x.parameters.markers.length===1))`)); await picture('tools');
      await press('[data-show=titles]'); await press('#addTitle'); await ev(`(()=>{const s=[...$('#textItems').querySelectorAll('select')].at(-1);s.value='left';s.dispatchEvent(new Event('change',{bubbles:true}));return 1})()`); await wait(900);
      await press('[data-show=cut]'); await save('Effects film'); const at = (await clips())[1][0];
      // Playing across the crossfade: enough frames are drawn, and the moving clip keeps time.
      await ev(`(()=>{window.drawn=0;const p=CanvasRenderingContext2D.prototype,f=p.fillRect;p.fillRect=function(...a){if(this.canvas.id==='layerCanvas')window.drawn++;return f.apply(this,a)};const h=$('#playhead');h.value='${at - 1}';h.dispatchEvent(new Event('input',{bubbles:true}));h.dispatchEvent(new Event('change',{bubbles:true}));return 1})()`); await wait(600);
      await press('#playFromHead'); await wait(500); const a = await ev(`[drawn,performance.now(),+$('#playhead').value]`); await wait(3000); const b = await ev(`[drawn,performance.now(),+$('#playhead').value]`), s = (b[1] - a[1]) / 1000;
      console.log(`     ${((b[0] - a[0]) / s).toFixed(0)} frames drawn a second`); ok('the preview plays smoothly through the crossfade', (b[0] - a[0]) / s > 24 && Math.abs(b[2] - a[2] - s) < .25, [a, b]);
      await press('#stopSequence'); const long = await length(); await exported('Effects film', String(+long.toFixed(1)) + ' seconds', long);
    }
    if (part === 'care') {
      await send('Fetch.enable', {patterns: [{urlPattern: '*/media/animate/*'}]});
      let tries = 0; const block = n => {tries = 0; refuse = () => refuse.now = ++tries <= n; refuse.now = false};
      block(1); await editor(); await add('Moving'); await until(`Math.abs(parseFloat($('#duration').textContent)-10)<.1`); ok('one lost request: the whole video is still added', Math.abs(await length() - 10) < .1, [await length(), tries]);
      block(1e9); await editor(); await add('Moving'); await press('[data-show=cut]');
      ok('length unreadable: the page says only one second is in', await until(`$('#cutIssue').textContent.includes('Only the first second')&&$('#cutIssue').offsetParent!==null`) === true, await ev(`$('#cutIssue').textContent`)); await picture('unreadable');
      refuse = null; await press('[data-show=media]'); await press('#refresh'); await until(`Math.abs(parseFloat($('#duration').textContent)-10)<.1`); ok('Refresh library then brings in the whole video', Math.abs(await length() - 10) < .1 && !await ev(`$('#cutIssue').textContent`), await length());
      await send('Fetch.disable'); await save('Careful film');
      await press('[data-show=cut]'); await count(1); await wait(600);
      await add('lighthouse'); await count(2); await wait(900); await editor();
      await press('[data-show=edits]'); await press(`[...document.querySelectorAll('#saved .asset')].find(a=>a.textContent.includes('Careful film'))?.querySelector('button')`); await count(1); await press('[data-show=cut]');
      ok('unsaved work is offered after a reload', await until(`!$('#vloRestore').hidden`) === true); await press('#vloRestore'); ok('and comes back', await count(2) === true, await clips()); await save();
      const tiny = await (await fetch(base + '/api/editor')).json(), e = tiny.edits.find(x => x.plan.title === 'Careful film');
      const plan = {...e.plan, title: 'Tiny film', clips: [{...e.plan.clips[0], start: .9, end: 1}]}; for (const k of ['audio', 'text']) delete plan[k];
      await fetch(base + '/api/editor/save', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Studio-Editor': '1'}, body: JSON.stringify({id: null, revision: 0, plan})});
      await editor(); await press('[data-show=edits]'); await press(`[...document.querySelectorAll('#saved .asset')].find(a=>a.textContent.includes('Tiny film'))?.querySelector('button')`); await until(`$('#title').value==='Tiny film'&&!$('#export').disabled`); await press('#export');
      const asked = await until(`$('[role=alertdialog],[role=dialog],dialog[open]')?.textContent`); ok('a 0.1 second film gets a warning before export', /0\.1 seconds long.*less than a second/.test(asked), asked); await picture('tiny');
      await press(`[...document.querySelectorAll('[role=alertdialog] button,[role=dialog] button,dialog[open] button')].find(b=>b.textContent.trim()!=='Queue export')`);
      await press('[data-show=cut]'); if (!await ev(`$('#clipInspector').open`)) await press('#clipInspector summary'); await press(button('Use full source')); ok('Use full source brings back all of it', Math.abs(await length() - 10) < .1, await length()); await save();
    }
    if (part === 'pages') {
      for (const url of ['/', '/#scenes', '/#takes', '/#make', '/#library', '/projects', '/academy', '/edit']) {
        await go(url); await wait(900); const s = await ev(`({text:document.body.innerText.trim().length,wide:document.documentElement.scrollWidth-innerWidth})`); ok('page ' + url + ' opens and fits the phone', s.text > 40 && s.wide <= 1, s); await picture('page-' + url.replace(/\W/g, ''));
      }
    }
    const known = errors.filter(e => !/^404 .*favicon/.test(e)); ok('no page errors', !known.length, known.slice(0, 6));
  } catch (e) {ok('finished', false, e.message); await picture('stopped').catch(() => 0)}
  finally {
    ws.close(); await fetch('http://127.0.0.1:9333/json/close/' + tab.id).catch(() => 0); adb('reverse', '--remove', 'tcp:' + port); adb('forward', '--remove', 'tcp:9333');
  }
  console.log(part, bad ? bad + ' FAILED' : 'all passed'); process.exit(bad ? 1 : 0);
})().catch(e => {console.log('FAIL', e.message); process.exit(1)});
