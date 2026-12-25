// A person at a device: finds things by the words on them, presses only what can be seen and reached, and comes in through the front door.
// The same person sits at a laptop (mouse and keys), a tablet and a phone (fingers), or holds the real phone (USB, its own Chrome).
const { chromium } = require('playwright'), fs = require('fs'), wait = ms => new Promise(r => setTimeout(r, ms));
const DEVICES = { laptop: { viewport: { width: 1366, height: 768 } }, tablet: { viewport: { width: 820, height: 1180 }, hasTouch: true, isMobile: true }, phone: { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 } };

// In the page: the thing with these words on it, in the window that is open. `where`: only inside this; “.row :: Boat cut” is the row that says so.
// Only what is in sight: a folded part has to be opened first.
const EYES = `window.vpEyes=(want,kind,nth,where)=>{const n=s=>String(s||'').replace(/\\s+/g,' ').trim().toLowerCase(),w=n(want);
 const seen=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>1&&r.height>1&&s.visibility!=='hidden'&&+s.opacity>.05&&!e.closest('[inert]')&&e.checkVisibility()};
 const top=[...document.querySelectorAll('dialog[open]')].at(-1),[at,about]=String(where||'').split(' :: '),inside=where?(top&&top.matches(at)?[top]:[...(top||document).querySelectorAll(at)].filter(e=>seen(e)&&(!about||n(e.innerText).includes(n(about))))):[top||document];
 const sel=kind==='field'?'input:not([type=hidden]),textarea,select':kind==='file'?'input[type=file]':kind==='fold'?'summary':'a[href],button,summary,label,[role=button],[role=tab],input[type=radio],input[type=checkbox]',all=[];
 for(const box of inside)for(const e of box.querySelectorAll(sel)){const lab=e.labels?.[0],tick=/radio|checkbox|file/.test(e.type||''),on=tick&&lab?lab:e;if(!seen(on))continue;if(e.tagName==='LABEL'&&(kind==='field'||!e.control||!/radio|checkbox|file/.test(e.control.type)))continue;
  const names=[e.getAttribute('aria-label'),lab&&(lab.querySelector('select,textarea,input')?[...lab.childNodes].filter(x=>!x.matches?.('select,textarea,input')).map(x=>x.textContent).join(' '):lab.innerText),e.placeholder,kind==='field'?'':e.innerText,e.title,kind==='field'&&e.getAttribute('aria-labelledby')?e.getAttribute('aria-labelledby').split(' ').map(i=>document.getElementById(i)?.innerText).join(' '):''].map(n).filter(Boolean);
  const bare=t=>t.replace(/^[^a-z0-9]+/,'');const score=Math.min(...names.map(t=>t===w||bare(t)===w?0:t.startsWith(w)||bare(t).startsWith(w)?1:w.length>3&&t.includes(w)?2:9),9);if(score<9)all.push([score,e,on])}
 all.sort((a,b)=>a[0]-b[0]);const got=all.filter(a=>a[0]===all[0]?.[0])[nth||0];if(!got)return null;return{e:got[1],on:got[2]}};
window.vpSpot=(...a)=>{const g=vpEyes(...a);if(!g)return null;const e=g.on,own=g.e;if(!window.vpAt||vpAt!==e){window.vpAt=e;e.scrollIntoView({block:'center',behavior:'instant'})}
 const V=visualViewport;      // what she sees: with the phone's keyboard open that is only the part above it\n const hit=()=>{for(const at of [.5,.25,.75])for(const q of e.getClientRects()){const x=q.left+q.width*at,y=q.top+q.height/2,h=y>V.offsetTop&&y<V.offsetTop+V.height&&document.elementFromPoint(x,y);if(h&&(h===e||e.contains(h)||own.contains(h)||h.control===own))return[x,y,h];}return null};
 let h=hit();for(const at of [.3,.7,.5]){if(h)break;scrollBy({top:e.getBoundingClientRect().top-V.offsetTop-V.height*at,behavior:'instant'});h=hit()}
 const q=e.getBoundingClientRect(),over=h?null:document.elementFromPoint(q.left+q.width/2,q.top+q.height/2);
 const name=own.id&&!/\\d{3,}|[0-9a-f]{8}/.test(own.id)?'#'+own.id:own.tagName.toLowerCase()+' '+(own.getAttribute('aria-label')||own.labels?.[0]?.innerText||own.innerText||'').replace(/\\s+/g,' ').trim().slice(0,70);
 return{seen:[V.offsetTop,V.height].map(Math.round).join(),x:h?.[0],y:h?.[1],off:!!own.disabled||own.getAttribute('aria-disabled')==='true',over:over&&(over.id||over.className||over.tagName)+' '+(over.innerText||'').slice(0,40),name,tag:own.tagName,type:own.type||'',checked:own.checked,value:own.value,options:own.tagName==='SELECT'?[...own.options].map(o=>o.text.trim()):undefined}};`;
// The microphone hears what the test says into it with speak(). (known.cjs and phone.cjs use the browser's and the phone's own.)
const EARS = `{const m=navigator.mediaDevices;if(m)m.getUserMedia=async()=>{const c=new AudioContext(),d=c.createMediaStreamDestination(),o=c.createOscillator(),g=c.createGain();g.gain.value=.0005;o.connect(g);g.connect(d);o.start();(window.vpSound??=[]).push(c,d,o);window.vpSpeak=async say=>{const s=c.createBufferSource();s.buffer=await c.decodeAudioData(Uint8Array.from(atob(say),x=>x.charCodeAt(0)).buffer);s.connect(d);s.start();window.vpSound.push(s);return s.buffer.duration};await c.resume();for(let i=0;i<60&&!(c.state==='running'&&c.currentTime>.15);i++)await new Promise(r=>setTimeout(r,50));if(c.currentTime<=.15)throw Error('the stand-in microphone did not start');return d.stream}}`;

function person(hw, base) {
  const used = new Set(), d = { used, base, errs: hw.errs, ev: hw.ev, shot: hw.shot, close: hw.close, touch: hw.touch, name: hw.name };
  const J = JSON.stringify, spot = (w, k, o = {}) => hw.ev(`window.vpSpot?vpSpot(${J(w)},${J(k)},${o.nth || 0},${J(o.in || null)}):'blind'`).catch(() => null);
  d.wait = wait;
  d.until = async (f, s = 15) => { for (const end = Date.now() + s * 1000; ;) { let v; try { v = await f() } catch { } if (v) return v; if (Date.now() > end) return null; await wait(200) } };
  const find = async (w, k, o) => {      // looks until it is there, stands still and can be pressed
    let was = null, s = null; const end = Date.now() + (o.s || 12) * 1000;
    while (Date.now() < end) { s = await spot(w, k, o); if (s === 'blind') { await hw.ev(EYES).catch(() => { }); continue } if (s && s.x == null && hw.keysAway && await hw.keysAway()) { was = null; await wait(500); continue }      // she puts the keyboard away to reach it
      if (s && s.x != null && !s.off && was && Math.abs(was.x - s.x) + Math.abs(was.y - s.y) < 2 && was.seen === s.seen) return s; was = s; await wait(140) }
    if (o.maybe) return null;
    throw Error(!s ? `there is no “${w}” to be seen` : s.off ? `“${w}” is there but can't be used` : `“${w}” can't be reached: “${String(s.over).trim()}” is on top of it`);
  };
  d.sees = async (w, k = 'press', o = {}) => !!(await d.until(async () => { const s = await spot(w, k, o); if (s === 'blind') { await hw.ev(EYES); return null } return s }, o.s || .5));
  d.tap = async (w, o = {}) => { const s = await find(w, 'press', o); if (!s) return false; used.add(s.name); await hw.press(s.x, s.y); await wait(o.after ?? 350); return true };
  // She presses the box once, sees her cursor in it, types, and sees her words there. A press that does nothing is a failure.
  d.type = async (w, text, o = {}) => {
    const cursor = () => hw.ev(`document.activeElement===(window.vpEyes&&vpEyes(${J(w)},'field',${o.nth || 0},${J(o.in || null)})?.e)`).catch(() => false); const s = await find(w, 'field', o);
    await hw.ev(`(()=>{window.vpHits=[];if(!window.vpHears){vpHears=1;for(const t of ['pointerdown','pointercancel','click','focusin'])addEventListener(t,e=>{vpHits.push(t+' on '+(e.target.id||e.target.tagName)+' at '+Math.round(performance.now()));vpHits.splice(12)},true)}})()`).catch(() => { }); await hw.press(s.x, s.y);      // if it does nothing, the message says what the page heard
    if (!await d.until(cursor, 3)) throw Error(`pressing “${w}” does not put the cursor in it; the page heard: ${await hw.ev(`(window.vpHits||[]).join(', ')||'nothing'`).catch(() => 'no answer')}`); used.add(s.name); await wait(150); await hw.write(text); await wait(120);
    const says = await hw.ev(`(()=>{const e=document.activeElement;return e&&/^(text|textarea|search)$/.test(e.type)?e.value:null})()`), plain = t => t.replace(/\s+/g, ' ').trim().toLowerCase();
    if (says != null && says && plain(says) !== plain(text)) throw Error(`she typed “${text.slice(0, 60)}” in “${w}”, but it says “${says.slice(0, 80)}”`); return true };
  d.value = async (w, o = {}) => (await find(w, 'field', { ...o })).value;
  d.choose = async (w, option, o = {}) => {
    const s = await find(w, 'field', o), at = s.options.findIndex(t => typeof option === 'string' ? t.toLowerCase().includes(option.toLowerCase()) : option.test(t)); if (at < 0) throw Error(`“${w}” doesn't offer “${option}”, only: ${s.options.join(' / ')}`);
    used.add(s.name); await hw.ev(`(()=>{const e=vpEyes(${J(w)},'field',${o.nth || 0},${J(o.in || null)}).e;e.focus();e.selectedIndex=${at};e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}))})()`); await wait(300) };
  d.give = async (w, file, o = {}) => { const s = await d.until(async () => { const x = await spot(w, 'file', o); if (x === 'blind') { await hw.ev(EYES); return null } return x && !x.off && x }, 12); if (!s) throw Error(`there is no “${w}” to give a file to`); used.add(s.name); await hw.give(`vpEyes(${J(w)},'file',${o.nth || 0},${J(o.in || null)}).e`, file); await wait(400) };
  // She presses the button, the picker comes up, and she picks this file. No picker is a fault.
  d.pick = async (w, input, file, o = {}) => { const s = await find(w, 'press', o); used.add(s.name); await hw.pick(() => hw.press(s.x, s.y), input, file); await wait(400) };
  d.text = (sel = 'body') => hw.ev(`(()=>{const top=${J(sel)}==='body'&&[...document.querySelectorAll('dialog[open]')].at(-1),e=top||[...document.querySelectorAll(${J(sel)})].find(e=>e.checkVisibility())||document.querySelector(${J(sel)});return e?e.innerText:''})()`);
  d.reads = async (what, s = 15, sel) => !!(await d.until(async () => { const t = await d.text(sel); return what instanceof RegExp ? what.test(t) : t.toLowerCase().includes(what.toLowerCase()) }, s));
  d.must = async (what, s, sel) => { if (!await d.reads(what, s, sel)) throw Error(`the page never says “${what}”; it says: ${(await d.text(sel)).replace(/\s+/g, ' ').slice(0, 260)}`) };
  d.speak = async file => { const s = await hw.ev(`vpSpeak(${J(fs.readFileSync(file).toString('base64'))})`); await wait(s * 1000 + 500) };      // she says it, to the end
  // The front door: the Studio is opened anew, as it is after she put the phone away. From there on it is the menu.
  d.home = async () => { await hw.open('/'); await d.until(() => hw.ev(`!!document.querySelector('nav.vp-areas')&&document.readyState==='complete'`), 30); await wait(700) };
  d.area = async (a, sub) => { await d.home(); if (a !== 'Studio') await d.tap(a, { in: 'nav.vp-areas' });
    const there = await d.until(() => hw.ev(`document.readyState==='complete'&&[...document.querySelectorAll('nav.vp-areas [aria-current]')].some(e=>e.innerText.trim()===${J(a)})${a === 'Edit' ? "&&document.body.classList.contains('editing')" : ''}`), 25);      // she waits until it is there: a page still on its way has no tabs to press
    if (!there) throw Error(`“${a}” did not open`); await wait(500); if (sub) { await d.tap(sub); await wait(400) } };
  // On a phone the steps of a scene are pages of their own, on a laptop they lie side by side.
  d.step = async s => { const at = await hw.ev(`[...document.querySelectorAll('#scene [data-go]')].find(e=>e.checkVisibility()&&e.textContent.trim().startsWith(${J(s)}))?.dataset.go`); if (at) { await hw.ev(`window.vpEyes||0`); await d.tap(s, { in: `#scene [role=tablist],#scene :has(>[data-go=${at}])` }) } };
  d.open = async s => { for (let k = 0; k < 2; k++) if (await hw.ev(`(()=>{const g=window.vpEyes&&vpEyes(${J(s)},'fold');return !!g&&!g.e.parentElement.open})()`)) { const g = await find(s, 'fold', {}); used.add(g.name); await hw.press(g.x, g.y); await wait(350) } };
  // A clip on the timeline of Studio Edit, counted from the left: scrolled to, then pressed where it is.
  d.clip = async n => { const at = await d.until(() => hw.ev(`(()=>{const f=document.getElementById('vloFrame');f.scrollIntoView({block:'center',behavior:'instant'});const c=[...f.contentDocument.querySelectorAll('[data-testid=timeline-clip]')].sort((a,b)=>a.getBoundingClientRect().left-b.getBoundingClientRect().left)[${n - 1}];if(!c)return null;c.scrollIntoView({inline:'nearest',block:'nearest',behavior:'instant'});const o=f.getBoundingClientRect(),r=c.getBoundingClientRect(),w=Math.min(r.right,o.width)-Math.max(0,r.left);return w>4&&[o.left+f.clientLeft+Math.max(0,r.left)+w/2,o.top+f.clientTop+r.top+r.height/2]})()`), 12); if (!at) throw Error(`the timeline shows no clip ${n}`); await wait(300); await hw.press(at[0], at[1]); await wait(600) };
  d.title = async () => { await d.step('Script'); await d.open('Script'); return d.value('Scene title') };
  return d;
}

async function desk(name, base) {      // laptop, tablet or phone size, in this computer's Chrome
  const b = await chromium.launch({ channel: 'chrome', args: ['--autoplay-policy=no-user-gesture-required'] }), c = await b.newContext({ ...DEVICES[name], acceptDownloads: true }), p = await c.newPage(), errs = [], touch = !!DEVICES[name].hasTouch;
  await c.addInitScript(EARS); p.setDefaultTimeout(15000); p.on('pageerror', e => errs.push(e.message)); p.on('dialog', d => d.accept().catch(() => { }));
  return person({ name, touch, errs, ev: x => p.evaluate(x), open: async u => { await p.goto(base + '/device'); await p.goto(base + u) }, press: (x, y) => touch ? p.touchscreen.tap(x, y) : p.mouse.click(x, y),
    write: async t => { await p.keyboard.press('Control+A'); await p.keyboard.press('Delete'); touch ? await p.keyboard.insertText(t) : await p.keyboard.type(t) },
    give: async (e, f) => { const h = (await p.evaluateHandle(e)).asElement(); await h.setInputFiles(f) },
    pick: async (go, e, f) => { const [c] = await Promise.all([p.waitForEvent('filechooser', { timeout: 6000 }), go()]); await c.setFiles(f) }, shot: f => p.screenshot({ path: f }), close: () => b.close() }, base);
}
async function hand(base) {            // the real phone
  const phone = require('./phone_tab.cjs'), port = new URL(base).port, site = 'http://localhost:' + port, t = await phone.open({ site, first: '/device?things=1', before: EARS, ports: [port] });
  const press = async (x, y) => { const v = await t.ev(`[visualViewport.offsetLeft,visualViewport.offsetTop]`); x -= v[0]; y -= v[1];      // a finger lands on the glass, not on the page: the open keyboard moves the page under it
    await t.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y }] }); await wait(50); await t.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }) };
  const hw = { name: 'galaxy', touch: true, errs: t.errs, ev: t.ev, open: u => t.go('/device?things=1', 100).then(() => t.go(u, 300)), press, shot: async f => fs.writeFileSync(f, await t.shot()), close: t.close,
    keysAway: async () => { if (!await t.ev(`visualViewport.height<innerHeight*.85&&/^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName||'')`)) return false; phone.adb('shell', 'input', 'keyevent', 'KEYCODE_BACK'); return true },
    write: async x => { await t.ev(`document.activeElement.select?.()`); await t.send('Input.insertText', { text: x || '' }) },
    give: async (e, f) => { const data = fs.readFileSync(f).toString('base64'), path = require('path').basename(f), type = { mp4: 'video/mp4', png: 'image/png', wav: 'audio/wav', txt: 'text/plain' }[path.split('.').pop()]; await t.ev(`window.vpFile=''`); for (let i = 0; i < data.length; i += 4e5) await t.ev(`void(vpFile+=${JSON.stringify(data.slice(i, i + 4e5))})`);
      await t.ev(`(()=>{const d=new DataTransfer(),i=${e};d.items.add(new File([Uint8Array.from(atob(vpFile),x=>x.charCodeAt(0))],${JSON.stringify(path)},{type:'${type}'}));i.files=d.files;i.dispatchEvent(new Event('input',{bubbles:true}));i.dispatchEvent(new Event('change',{bubbles:true}));vpFile=''})()`) },
    pick: async (go, e, f) => { await t.send('Page.setInterceptFileChooserDialog', { enabled: true }); try { await t.ev(`(()=>{window.vpAsked=0;${e}.addEventListener('click',()=>{vpAsked=navigator.userActivation.isActive?2:1},{once:true})})()`); await go(); await wait(700); const asked = await t.ev('vpAsked'); if (asked !== 2) throw Error('pressing it does not bring up the phone’s file picker'); await hw.give(e, f) } finally { await t.send('Page.setInterceptFileChooserDialog', { enabled: false }) } } }; return person(hw, base);
}
module.exports = { at: (name, base) => name === 'galaxy' ? hand(base) : desk(name, base), DEVICES: [...Object.keys(DEVICES), 'galaxy'], wait };
