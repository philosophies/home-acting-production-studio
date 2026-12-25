// Paused Vlo preview against the real export, frame by frame, with mixed frame rates and shapes, no-audio and
// variable-frame-rate sources, overlaps, opacity, fades, a gap and a near 10-minute cut.
// The Effects edit adds speed, crossfades, crop, zoom, slow moves, color and moving titles.
// VP_VLO_PLAN=Overlap, Effects or Long runs one of the edits, so they can run side by side.
// Run only through Validation/tests/acceptance_studio.py --run node <this file>. Needs VP_VLO_VALIDATION_PYTHON.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {chromium} = require('playwright');

const base = process.argv[2], fixture = process.env.VP_ROOT;
assert(base?.startsWith('http://127.0.0.1:') && fixture && path.basename(fixture).startsWith('vp-acceptance-'));
const headers = {'X-Studio-Editor': '1', 'Content-Type': 'application/json'};
const only = process.env.VP_VLO_PLAN || '', SECONDS = only === 'Overlap' || only === 'Effects' ? 12 : 52;
const W = 180, H = 320, SIZE = W * H * 3;
const ff = (args, input) => execFileSync('ffmpeg', ['-v','error','-nostdin','-y',...args], {input, maxBuffer: 1 << 28});
const raw = ['-pix_fmt','rgb24','-f','rawvideo','-'];

function sources(dir) {
  const video = (size, rate) => ['-f','lavfi','-i',`testsrc2=s=${size}:r=${rate}:d=${SECONDS}`];
  const tone = hz => ['-f','lavfi','-i',`sine=frequency=${hz}:duration=${SECONDS}`];
  const code = ['-c:v','libx264','-preset','veryfast','-threads','4','-pix_fmt','yuv420p'];
  const file = name => path.join(dir, name + '.mp4');
  // Phones and the animation worker tag their HD video BT.709. The small square clip stays untagged.
  const hd = 'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p', tags = ['-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709'];
  ff([...video('720x1280',30),...tone(440),'-vf',hd,...code,...tags,'-c:a','aac',file('tall30')]);
  ff([...video('1280x720',25),'-vf',hd,...code,...tags,file('wide25silent')]);
  ff([...video('640x640',24),...tone(880),...code,'-c:a','aac',file('square24')]);
  // Uneven frame times, as phones record: every seventh frame is missing.
  ff([...video('720x1280',30),...tone(660),'-vf',"select='mod(n,7)'," + hd,'-fps_mode','vfr',...code,...tags,'-c:a','aac',file('phonevfr')]);
  return ['tall30','wide25silent','square24','phonevfr'].map(name => [name, file(name)]);
}

(async () => {
  const browser = await chromium.launch({channel: 'chrome'});
  try {
    const page = await browser.newPage({baseURL: base, viewport: {width: 1280, height: 900}});
    const errors = []; page.on('pageerror', e => errors.push(e.message));
    // What the latest repaint drew, so a frame is read only after every layer finished seeking.
    await page.addInitScript(() => {
      const p = CanvasRenderingContext2D.prototype, fill = p.fillRect, draw = p.drawImage;
      window.painted = [];
      p.fillRect = function (...a) { if (this.canvas.id === 'layerCanvas') window.painted = []; return fill.apply(this, a); };
      p.drawImage = function (v, ...a) { if (this.canvas.id === 'layerCanvas') window.painted.push(v.tagName === 'CANVAS' ? window.film : v); return draw.call(this, v, ...a); };
      const gl = WebGLRenderingContext.prototype, load = gl.texImage2D;   // a colored clip is drawn through WebGL
      gl.texImage2D = function (...a) { window.film = a.at(-1); return load.apply(this, a); };
    });
    const src = {};
    for (const [name, file] of sources(fixture)) {
      const made = await page.request.post('/api/make/new', {data: {title: name}}); assert(made.ok());
      const id = (await made.json()).id;
      fs.copyFileSync(file, path.join(fixture,'pipeline','animate',id,id + '_final.mp4'));
      src[name] = `animate/${id}/${id}_final.mp4`;
    }
    const track = id => ({id, visible: true, mute: false, lock: false});
    const clip = (name, start, end, at, on, opacity = 1, fade = 0) =>
      ({source: src[name], start, end, volume: 1, at, track: on, opacity, fadeIn: fade, fadeOut: fade});
    const names = Object.keys(src);
    const plans = {
      'Overlap check': [[track('top'), track('bottom')],
        [clip('tall30',1,5,0,'bottom'), clip('wide25silent',2,5,1,'top',.6,.5), clip('square24',.5,3.5,4.5,'top'), clip('phonevfr',3,6,8,'bottom')]],
      'Effects check': [[track('top'), track('bottom')],
        [{...clip('wide25silent',1,3,0,'bottom'), view: [3.161,.1,0], viewEnd: [3.8,-.1,0]},
          {...clip('tall30',1,5,2,'bottom'), speed: 2, crossfade: .8, color: {look: 'warm', brightness: .1, contrast: .2, saturation: 0, warmth: 0}},
          {...clip('square24',2,3,4,'bottom'), speed: .5, crossfade: 1, crop: [.2,.1,0,.25], view: [1.3,0,.1]},
          {...clip('phonevfr',2,5,6,'bottom'), view: [1,0,0], viewEnd: [1.25,0,0], color: {look: 'mono', brightness: 0, contrast: 0, saturation: 0, warmth: 0}},
          {...clip('phonevfr',6,8,6.5,'top',.7), view: [.45,.25,-.25]}, {...clip('tall30',8,10,8.5,'top',.7), crossfade: .6, view: [.5,-.2,.2], color: {look: 'night', brightness: 0, contrast: 0, saturation: 0, warmth: 0}}]],
      'Long check': [[track('main')], Array.from({length: 12}, (_, i) => clip(names[i % 4], 1, 50.8, i * 49.8, 'main', 1, i % 3 ? 0 : .5))],
    };
    const long = c => (c.end - c.start) / (c.speed || 1);
    // A clip that the next one dissolves over is still drawn for the length of the crossfade.
    const until = (c, all) => { const next = all.find(b => b !== c && b.crossfade && b.track === c.track && Math.abs(c.at + long(c) - b.at) < .002); return c.at + long(c) + (next ? Math.min(next.crossfade, long(c), long(next)) : 0); };
    let failed = 0;
    for (const [title, [tracks, clips]] of Object.entries(plans).filter(([t]) => t.startsWith(only))) {
      const total = Math.max(...clips.map(c => c.at + long(c)));
      const saved = await page.request.post('/api/editor/save', {headers, data: {id: null, revision: 0,
        plan: {title, format: 'vertical', schemaVersion: 2, projectId: null, tracks, clips}}});
      assert(saved.ok(), await saved.text()); const edit = await saved.json();
      await page.goto('/edit', {waitUntil: 'networkidle'});
      await page.locator('[data-show=edits]').click();
      await page.locator('#saved .asset').filter({hasText: title}).getByRole('button', {name: 'Open edit'}).click();
      await page.waitForFunction(() => !document.querySelector('#playSequence').disabled);

      const count = title === 'Long check' ? 24 : 40, frames = [];
      for (let i = 0; i < count; i++) frames.push(Math.floor((i + .37) * total * 30 / count));
      const shots = [];
      for (const n of frames) {
        // At 2x the middle of an exported frame is exactly between two filmed frames, so look a quarter of the way in.
        const t = (n + (title === 'Effects check' ? .25 : .5)) / 30, layers = clips.filter(c => t >= c.at && t < until(c, clips)).length;
        await page.locator('#playhead').evaluate((el, t) => {
          el.value = String(t); el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true}));
        }, t);
        await page.waitForFunction(layers => window.painted.length === layers && window.painted.every(v => !v.seeking && v.currentTime > 0), layers);
        await page.waitForTimeout(60);
        const png = await page.evaluate(() => document.querySelector('#layerCanvas').toDataURL('image/png').split(',')[1]);
        shots.push(ff(['-f','image2pipe','-c:v','png','-i','-','-vf',`scale=${W}:${H}:flags=area`,...raw], Buffer.from(png, 'base64')));
      }

      const queued = await page.request.post('/api/editor/export', {headers, data: {id: edit.id, revision: edit.revision}});
      assert(queued.ok(), await queued.text());
      const folder = path.join(fixture,'pipeline','edits',edit.id,'exports');
      const snapshot = path.basename(fs.readdirSync(folder).find(f => f.endsWith('.json')), '.json');
      const began = Date.now();
      execFileSync(process.env.VP_VLO_VALIDATION_PYTHON, [path.join(fixture,'pipeline','studio_edit.py'),'render',edit.id,snapshot], {timeout: 1200000});
      const took = (Date.now() - began) / 1000, output = path.join(folder, snapshot + '.mp4');
      const probe = JSON.parse(execFileSync('ffprobe', ['-v','error','-show_streams','-of','json',output])).streams;
      for (const s of probe) assert(Math.abs(Number(s.duration) - total) < .05, `${s.codec_type} lasts ${s.duration}, not ${total}`);

      const near = [...new Set(frames.flatMap(n => [-3,-2,-1,0,1,2,3].map(d => n + d)))].filter(n => n >= 0 && n < Math.round(total * 30)).sort((a, b) => a - b);
      const all = ff(['-i',output,'-vf',`select='${frames.map(n => `between(n,${n - 3},${n + 3})`).join('+')}',scale=${W}:${H}:flags=area:in_color_matrix=bt709`,'-fps_mode','passthrough',...raw]);
      assert.equal(all.length, near.length * SIZE);
      const rendered = new Map(near.map((n, i) => [n, all.subarray(i * SIZE, (i + 1) * SIZE)]));
      const error = (a, b) => { let sum = 0; for (let i = 0; i < SIZE; i++) sum += Math.abs(a[i] - b[i]); return sum / SIZE; };
      let worst = 0; const offsets = {}, bad = [];
      frames.forEach((n, i) => {
        const same = error(shots[i], rendered.get(n)); worst = Math.max(worst, same);
        let best = 0, low = same;
        for (const d of [-1,1,-2,2,-3,3]) { const other = rendered.get(n + d); if (other) { const e = error(shots[i], other); if (e < low - .05) { low = e; best = d; } } }
        offsets[best] = (offsets[best] || 0) + 1;
        if (Math.abs(best) > 1 || low > 8) bad.push({frame: n, best, same: +same.toFixed(2), low: +low.toFixed(2)});
      });
      failed += bad.length;
      console.log(`${bad.length ? 'FAIL' : 'PASS'} ${title}: ${total.toFixed(1)} s, ${count} frames, worst difference ${worst.toFixed(2)}/255, frame offsets ${JSON.stringify(offsets)}, export took ${took.toFixed(1)} s`, bad.length ? JSON.stringify(bad.slice(0, 8)) : '');

      {   // each tone is heard exactly where its clip sits; the silent clip adds nothing
        const level = (hz, from, to) => {
          const pcm = ff(['-ss',String(from),'-t',String(to - from),'-i',output,'-vn','-ac','1','-ar','8000','-f','s16le','-']);
          let re = 0, im = 0; const n = pcm.length >> 1;
          for (let i = 0; i < n; i++) { const x = pcm.readInt16LE(i * 2) / 32768, a = 2 * Math.PI * hz * i / 8000; re += x * Math.cos(a); im += x * Math.sin(a); }
          return 2 * Math.hypot(re, im) / n;
        };
        for (const [hz, from, to, on] of title === 'Long check' ? [[880,497.4,497.95,false],[880,498.05,498.6,true],[880,547.2,547.75,true],[880,547.85,548.4,false],[660,547.2,547.75,false],[660,547.85,548.4,true],[660,596,597.5,true]] : title === 'Effects check' ? [[440,.3,1.8,false],[440,2.9,3.9,true],[880,5.1,5.9,true],[440,5.2,5.9,false],[660,6.2,6.45,true],[880,6.2,6.45,false]] : [[440,.5,3.5,true],[440,5,7,false],[880,5,7,true],[880,.5,3.5,false],[660,8.5,10.5,true],[440,7.6,7.9,false],[880,7.6,7.9,false]]) {
          const heard = level(hz, from, to); assert(on ? heard > .05 : heard < .005, `${hz} Hz at ${from}-${to}: ${heard}`);
        }
        console.log(`PASS ${title} audio: each clip is heard only where it sits`);
      }
    }
    assert.deepEqual(errors, []); assert.equal(failed, 0);
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
