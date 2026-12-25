// One tab of its own in the real phone's Chrome, over USB. It reads no other tab and closes this one at the end.
const { execFileSync } = require('child_process');
const adb = (...a) => execFileSync(process.env.ADB, a, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }), wait = ms => new Promise(r => setTimeout(r, ms));
const hold = async (f, s = 20) => { for (const end = Date.now() + s * 1000; Date.now() < end;) { const v = await f(); if (v) return v; await wait(300) } return null };

// look: the tab may only look. Whatever would change something is stopped before it leaves the phone, and kept in t.stopped.
exports.open = async ({ site, first = '/', look = false, before = '', ports = [] }) => {
  adb('shell', 'input', 'keyevent', 'KEYCODE_WAKEUP'); await wait(1500);
  if (/deviceLocked=1/.test(adb('shell', 'dumpsys', 'trust').split('\n').find(l => l.includes('(current)')) || '')) throw Error('the phone is locked: unlock it and try again');
  adb('shell', 'wm', 'dismiss-keyguard'); await wait(900);                 // the swipe screen, where no code is asked for
  if (/isKeyguardShowing=true/.test(adb('shell', 'dumpsys', 'window'))) throw Error('the phone shows its lock screen: unlock it and try again');
  setInterval(() => { try { adb('shell', 'input', 'keyevent', 'KEYCODE_WAKEUP') } catch { } }, 40000).unref();      // a page behind a dark screen answers no touch
  for (const x of ports) adb('reverse', 'tcp:' + x, 'tcp:' + x);
  adb('forward', 'tcp:9333', 'localabstract:chrome_devtools_remote');
  let tab; const mine = async () => (await (await fetch('http://127.0.0.1:9333/json')).json().catch(() => [])).filter(t => t.type === 'page' && t.url.startsWith(site)), had = new Set((await mine().catch(() => [])).map(t => t.id));
  adb('shell', 'am', 'start', '-a', 'android.intent.action.VIEW', '-d', site + first, '-p', 'com.android.chrome');
  for (let i = 0; i < 50 && !tab; i++) { await wait(500); tab = (await mine().catch(() => [])).find(t => !had.has(t.id)) }
  if (!tab) throw Error('Chrome did not open the test page (is the phone awake and unlocked?)');
  const ws = new WebSocket(tab.webSocketDebuggerUrl); await new Promise((r, j) => { ws.onopen = r; ws.onerror = () => j(Error('no connection to the tab')) });
  let n = 0; const errs = [], stopped = [], bad = []; const waiting = new Map();
  const send = (method, params = {}) => new Promise((r, j) => { const id = ++n, t = setTimeout(() => j(Error('the phone did not answer ' + method)), 20000); waiting.set(id, m => { clearTimeout(t); r(m) }); ws.send(JSON.stringify({ id, method, params })) });
  ws.onmessage = e => { const m = JSON.parse(e.data); if (m.id) return waiting.get(m.id)?.(m);
    if (m.method === 'Runtime.exceptionThrown') errs.push(m.params.exceptionDetails.exception?.description?.slice(0, 200));
    if (m.method === 'Network.responseReceived' && m.params.response.status >= 400) errs.push(m.params.response.status + ' ' + m.params.response.url.replace(site, ''));
    if (m.method === 'Fetch.requestPaused') { const q = m.params.request, fine = ['GET', 'HEAD'].includes(q.method) || /\/api\/(parse|scripts\/preview)$/.test(q.url);
      if (!fine) stopped.push(q.method + ' ' + new URL(q.url).pathname); return send(fine ? 'Fetch.continueRequest' : 'Fetch.failRequest', { requestId: m.params.requestId, ...(fine ? {} : { errorReason: 'BlockedByClient' }) }).catch(() => { }) }
    if (m.method === 'Page.javascriptDialogOpening') send('Page.handleJavaScriptDialog', { accept: true }) };
  const ev = async x => { const m = await send('Runtime.evaluate', { expression: x, awaitPromise: true, returnByValue: true, userGesture: true });
    if (m.result?.exceptionDetails) throw Error(x.slice(0, 80) + ': ' + m.result.exceptionDetails.exception?.description?.slice(0, 200)); return m.result?.result?.value };
  const until = (x, s) => hold(() => ev(x).catch(() => null), s);
  const go = async (url, ms = 1000) => { await send('Page.navigate', { url: 'about:blank' }); await wait(200); await send('Page.navigate', { url: site + url }); await wait(300); await until(`document.readyState==='complete'&&location.href!=='about:blank'`); await wait(ms) };
  const tap = async E => {      // a real touch, and only where a finger could reach it
    for (let k = 0, was = null; k < 12; k++) {
      const s = await ev(`(()=>{const e=${E};if(!e)return null;if(${k > 0 && !was?.hit})e.scrollIntoView({block:'center'});const b=e.getBoundingClientRect(),x=b.left+b.width/2,y=b.top+b.height/2,h=document.elementFromPoint(x,y);return{x,y,off:!!e.disabled,hit:!!h&&(h===e||e.contains(h))}})()`);
      const steady = was && s && Math.abs(was.x - s.x) + Math.abs(was.y - s.y) < 2; was = s; if (s?.hit && !steady) { await wait(120); continue }      // wait until it stops moving
      if (s?.hit && !s.off) { await send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: s.x, y: s.y }] }); await wait(50); await send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }); await wait(500); return true }
      await wait(400);
    }
    bad.push('covered, disabled or missing: ' + E); return false };
  await send('Runtime.enable'); await send('Page.enable'); await send('Network.enable'); if (look) await send('Fetch.enable', { patterns: [{ urlPattern: '*' }] });
  if (before) await send('Page.addScriptToEvaluateOnNewDocument', { source: before });
  const shot = async () => Buffer.from((await send('Page.captureScreenshot', { format: 'png' })).result.data, 'base64');
  const close = async () => { try { await fetch('http://127.0.0.1:9333/json/close/' + tab.id) } catch { } try { ws.close() } catch { }
    for (const a of [...ports.map(x => ['reverse', '--remove', 'tcp:' + x]), ['forward', '--remove', 'tcp:9333']]) try { adb(...a) } catch { } };
  return { send, ev, until, go, tap, shot, close, errs, stopped, bad };
};
Object.assign(exports, { adb, wait, hold });
