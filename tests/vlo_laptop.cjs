// Laptop layout and editing keys. Run through Validation/tests/acceptance_studio.py --run node <this file>.
const assert=require('node:assert/strict'),path=require('node:path'),{execFileSync}=require('node:child_process');
const {chromium}=require('playwright');
const base=process.argv.at(-1),fixture=process.env.VP_ROOT,shots=process.env.VP_LAPTOP_SHOTS;
assert(base?.startsWith('http://127.0.0.1:')&&fixture&&path.basename(fixture).startsWith('vp-acceptance-'));
const near=(a,b,by=.02)=>assert(Math.abs(a-b)<=by,`${a} is not ${b}`);
(async()=>{
 const browser=await chromium.launch({channel:'chrome'});
 async function open(options){
  const context=await browser.newContext({baseURL:base,...options}),page=await context.newPage(),errors=[];
  page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(9000);
  await page.goto('/edit',{waitUntil:'networkidle'});return {context,page,errors};
 }
 const on=page=>page.evaluate(()=>document.body.classList.contains('laptop'));
 async function add(page,n=1){
  for(let i=0;i<n;i++){const before=await page.locator('#timeline .segment').count();await page.locator('#assets .asset').filter({hasText:'Six second shot'}).getByRole('button',{name:'Add to edit'}).click();
   await page.waitForFunction(n=>document.querySelectorAll('#timeline .segment').length===n,before+1);}
  await page.waitForFunction(()=>!document.querySelector('#playSequence').disabled);await page.waitForTimeout(400);
  return page.frames().find(f=>f.url().endsWith('/vlo/index.html'));
 }
 try{
  const made=await(await browser.newContext({baseURL:base})).request.post('/api/make/new',{data:{title:'Six second shot'}});assert(made.ok());const id=(await made.json()).id;
  execFileSync('ffmpeg',['-v','error','-y','-f','lavfi','-i','testsrc2=s=360x640:r=30:d=6','-c:v','libx264','-pix_fmt','yuv420p',path.join(fixture,'pipeline','animate',id,id+'_final.mp4')]);
  const layout=async([width,height])=>{   // everything needed to edit is on screen together, on every tool
   const {context,page,errors}=await open({viewport:{width,height}});await add(page,2);assert(await on(page));
   for(const format of ['vertical','landscape'])for(const tool of ['cut','titles','sound','media','edits']){
    if(tool==='cut'){await page.locator('[data-show=cut]').click();await page.locator('[data-pick=film]').click();await page.locator('#format').selectOption(format);await page.locator('#playhead').evaluate(e=>{e.value='1';e.dispatchEvent(new Event('input'));e.dispatchEvent(new Event('change'))});await page.waitForTimeout(500);await page.locator('[data-pick=clip]').click()}
    await page.locator(`[data-show=${tool}]`).click();if(await page.locator('body.tl-folded').count())await page.locator('#foldTimeline').click();
    for(const scroll of [0,9999]){
     await page.evaluate(y=>scrollTo(0,y),scroll);await page.waitForTimeout(60);
     const bad=await page.evaluate(()=>{const out=[],box=s=>document.querySelector(s).getBoundingClientRect(),dock=box('#vloPanel');
      for(const s of ['#player','#vloFrame','#save','#export','#status','#duplicateClip','#undo','#redo','.tool-tabs','#playSequence','#expandPreview']){const r=box(s);if(!(r.width>20&&r.height>10&&r.top>=-1&&r.left>=0&&r.bottom<=innerHeight+1&&r.right<=innerWidth+1))out.push(s+' '+JSON.stringify(r))}
      for(const s of ['#save','#export','#duplicateClip','#undo','#redo','#playSequence','#expandPreview','[data-show=media]']){const r=box(s),hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);if(!hit?.closest(s))out.push(s+' is covered by '+hit?.id)}
      if(box('#previewCard').bottom>dock.top+1)out.push('preview under the timeline');if(box('#player').height<150)out.push('small picture '+box('#player').height);
      const save=box('#save'),note=box('#vloStatus');if(note.right>box('#undo').left)out.push('message under Undo');if(box('#duplicateClip').right>box('#undo').left)out.push('Duplicate under Undo');if(box('#redo').right>save.left)out.push('Redo under Save');
      if(document.documentElement.scrollWidth>innerWidth)out.push('scrolls sideways');return out});
     assert.deepEqual(bad,[],`${width}x${height} ${format} ${tool} scroll ${scroll}`);
    }
    // The last control of a long tool can be scrolled clear of the timeline.
    const last=await page.evaluate(()=>{const all=[...document.querySelectorAll('.layout button,.layout input,.layout select,.layout summary')].filter(e=>e.checkVisibility()&&e.getClientRects().length&&!e.closest('#vloPanel,#undoRow,#actionBar,#previewCard'));if(!all.length)return '';const e=all.at(-1),r=e.getBoundingClientRect(),top=document.querySelector('#vloPanel').getBoundingClientRect().top;return r.bottom<=top?'':`${e.textContent} ${r.bottom} > ${top}`});
    assert.equal(last,'',`${width} ${tool}: end of the tool is hidden`);
   }
   await page.locator('[data-show=cut]').click();if(shots)await page.screenshot({path:`${shots}/laptop-${width}.png`});
   assert.deepEqual(errors,[]);await context.close();console.log(`PASS ${width}x${height}: picture, tools, timeline and Save stay on screen`);
  };
  const keys=async()=>{
   const {context,page,errors}=await open({viewport:{width:1536,height:730}});const child=await add(page,2),key=async(k,wait=500)=>{await page.keyboard.press(k);await page.waitForTimeout(wait)};
   const head=()=>page.evaluate(()=>+document.querySelector('#playhead').value),count=()=>page.locator('#timeline .segment').count(),status=()=>page.locator('#status').textContent();
   const times=()=>child.evaluate(()=>timeline.getState().clips.map(c=>[+(c.start/tps).toFixed(2),+(c.timelineDuration/tps).toFixed(2)]).sort((a,b)=>a[0]-b[0]));
   const pick=async i=>{await child.locator('[data-testid=timeline-clip]').nth(i).click({position:{x:60,y:20}});await page.waitForTimeout(300)};
   for(const where of ['page','timeline']){
    if(where==='timeline')await pick(0);else await page.locator('#previewLabel').click();
    await key('Home');near(await head(),0);await key('ArrowRight');near(await head(),1/30,.005);await key('Shift+ArrowRight');near(await head(),1+1/30,.01);await key('ArrowLeft');near(await head(),1,.01);
    await key('End');near(await head(),12);await key('Home');
    await key('Space',1500);const played=await head();assert(played>.4,`${where}: did not play ${played}`);await key('Space',300);const held=await head();await page.waitForTimeout(400);near(await head(),held,.05);
    await key('Space',900);assert(await head()>held+.2,'did not carry on');await key('Space');
   }
   // Held arrow: steps add up although the picture follows a moment later.
   await key('Home');for(let i=0;i<15;i++)await page.keyboard.press('ArrowRight');near(await head(),.5,.005);await page.waitForTimeout(400);near(await head(),.5,.02);
   await pick(0);await key('Home');await key('Shift+ArrowRight');await key('Shift+ArrowRight');await key('s',900);assert.deepEqual(await times(),[[0,2],[2,4],[6,6]]);
   await key('Control+z');assert.equal(await count(),2);await key('Control+y');assert.equal(await count(),3);await key('Control+z');await key('Control+Shift+z');assert.equal(await count(),3);
   await pick(0);await key('Control+d',700);assert.deepEqual(await times(),[[0,2],[2,2],[4,4],[8,6]]);
   await pick(0);await key('Control+c');assert.match(await status(),/Clip copied/);await pick(3);await key('Control+v',700);assert.deepEqual(await times(),[[0,2],[2,2],[4,4],[8,6],[14,2]]);
   await key('Delete',900);assert.deepEqual(await times(),[[0,2],[2,2],[4,4],[8,6]]);
   await pick(1);await page.locator('#duplicateClip').click();await page.waitForTimeout(700);assert.equal(await count(),5);await key('Space',700);assert.equal(await count(),5,'Space pressed the clicked button again');await key('Space');
   await key('Control+z');assert.equal(await count(),4);
   // Typing is left alone, and Ctrl+S works from a text box.
   await page.locator('[data-show=cut]').click();await page.locator('[data-pick=film]').click();await page.locator('#title').click();await page.keyboard.press('Control+a');await page.keyboard.type('sad days s');await page.keyboard.press('Backspace');await page.keyboard.press('Home');await page.keyboard.press('Delete');
   assert.equal(await page.locator('#title').inputValue(),'ad days ');assert.equal(await count(),4);
   await page.keyboard.press('Control+s');await page.waitForFunction(()=>/Edit saved/.test(document.querySelector('#status').textContent));
   const saved=(await(await page.request.get('/api/editor')).json()).edits.find(e=>e.plan.title.trim()==='ad days');assert.equal(saved.plan.clips.length,4);
   // A button reached with Tab still answers to Space.
   await page.locator('[data-show=titles]').focus();await page.keyboard.press('Shift+Tab');await page.keyboard.press('Tab');await key('Space');assert.equal(await page.evaluate(()=>document.body.dataset.tool),'titles');
   // Nothing happens behind an open question.
   await page.locator('#export').click();await page.locator('dialog[open]').waitFor();await key('Delete');assert.equal(await count(),4);await page.keyboard.press('Escape');await page.waitForTimeout(300);
   // Overlay: a copy lands beside its clip, pushes only that track, and saves.
   await pick(1);await page.locator('[data-vlo=overlay]').click();await page.waitForTimeout(900);
   const layers=()=>child.evaluate(()=>{const s=timeline.getState();return s.tracks.map(t=>s.clips.filter(c=>c.trackId===t.id).map(c=>[+(c.start/tps).toFixed(2),+(c.timelineDuration/tps).toFixed(2)]).sort((a,b)=>a[0]-b[0])).filter(x=>x.length)});
   const before=await layers();assert.equal(before.length,2);await key('Control+d',900);const after=await layers();assert.deepEqual(after[1],before[1]);assert.equal(after[0].length,2);near(after[0][1][0],before[0][0][0]+before[0][0][1]);
   await key('Home');await key('Space',1300);assert(await head()>.3);await key('Space',300);const paused=await head();await page.waitForTimeout(400);near(await head(),paused,.05);assert(await page.locator('#layerCanvas').isVisible());
   const canvas=await page.locator('#layerCanvas').boundingBox(),dock=await page.locator('#vloPanel').boundingBox();assert(canvas.height>150&&canvas.y+canvas.height<=dock.y,'layered picture is hidden');
   await key('Control+s');await page.waitForFunction(()=>/Edit saved/.test(document.querySelector('#status').textContent));
   // Limits.
   while(await count()<12)await key('Control+d',350);await key('Control+d');assert.equal(await count(),12);assert.match(await status(),/already has 12 clips/);assert(await page.locator('#duplicateClip').isDisabled());
   assert.deepEqual(errors,[]);page.on('dialog',d=>d.accept());await context.close();console.log('PASS keys: play, step, split, undo, redo, copy, paste, duplicate, delete, save, typing, overlays, limits');
  };
  const elsewhere=async()=>{   // phones, tablets and small windows keep their own layout, and the keys stay off
   for(const [name,o] of Object.entries({phone:{viewport:{width:384,height:832},isMobile:true,hasTouch:true},'phone sideways':{viewport:{width:1000,height:520},isMobile:true,hasTouch:true},tablet:{viewport:{width:1180,height:820},isMobile:true,hasTouch:true},'narrow window':{viewport:{width:900,height:800}}})){
    const {context,page,errors}=await open(o);if(o.viewport.width<711)await page.locator('[data-show=media]').click();await add(page);
    assert(!await on(page),name);assert(!await page.locator('#duplicateClip').isVisible()&&!await page.locator('#shortcutHelp').isVisible(),name);
    await page.keyboard.press('Control+d');await page.keyboard.press('Delete');await page.waitForTimeout(500);assert.equal(await page.locator('#timeline .segment').count(),1,name);
    assert.deepEqual(errors,[]);await context.close();
   }
   // Resizing a window back and forth moves between the layouts without losing the edit.
   const {context,page}=await open({viewport:{width:1280,height:800}});await add(page);assert(await on(page));await page.setViewportSize({width:700,height:800});await page.waitForTimeout(300);assert(!await on(page));
   assert(await page.locator('#actionBar #status').count());await page.setViewportSize({width:1280,height:800});await page.waitForTimeout(300);assert(await on(page));assert.equal(await page.locator('#actionBar #status').count(),0);assert.equal(await page.locator('#timeline .segment').count(),1);
   await page.locator('#expandPreview').click();await page.waitForTimeout(500);assert(await page.evaluate(()=>document.querySelector('#player').getBoundingClientRect().height>innerHeight*.6));await page.keyboard.press('Delete');await page.waitForTimeout(300);assert.equal(await page.locator('#timeline .segment').count(),1);
   await context.close();console.log('PASS elsewhere: phone, tablet and narrow window unchanged; full-screen preview works');
  };
  const looks=async()=>{   // every colour look, with a project open: words can be read and nothing overlaps
   for(const look of ['studio','unicorn','magick','punk','whimsy','spider_punk_cinema','laser_tag']){
    const context=await browser.newContext({baseURL:base,viewport:{width:1280,height:585}});await context.addCookies([{name:'vp_look',value:look,url:base}]);const page=await context.newPage();page.setDefaultTimeout(9000);
    await page.goto('/projects',{waitUntil:'networkidle'});await page.getByText('Spring show').first().click();await page.waitForSelector('#review h2');await page.goto('/edit',{waitUntil:'networkidle'});assert(await on(page));
    await page.locator('#assets .asset').first().getByRole('button',{name:'Add to edit'}).click();await page.waitForTimeout(500);
    const bad=await page.evaluate(()=>{const out=[],box=s=>document.querySelector(s).getBoundingClientRect(),pen=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
     const light=(...colours)=>{pen.fillStyle='#fff';pen.fillRect(0,0,1,1);for(const c of colours){pen.fillStyle=c;pen.fillRect(0,0,1,1)}const [r,g,b]=[...pen.getImageData(0,0,1,1).data].map(v=>(v/=255)<=.03928?v/12.92:((v+.055)/1.055)**2.4);return .2126*r+.7152*g+.0722*b};
     const css=s=>getComputedStyle(document.querySelector(s));
     for(const [text,behind] of [['#status','#vloPanel'],['#vloStatus','#vloPanel'],['#vloSource','#vloPanel'],['.tool-tabs [aria-pressed=true]','.tool-tabs'],['.tool-tabs [aria-pressed=false]','.tool-tabs']]){const a=light(css(behind).backgroundColor,css(text).color),b=light(css(behind).backgroundColor),ratio=(Math.max(a,b)+.05)/(Math.min(a,b)+.05);if(ratio<4.5)out.push(text+' contrast '+ratio.toFixed(1))}
     for(const [a,b] of [['#duplicateClip','#undo'],['#redo','#save'],['#save','#export']])if(box(a).right>box(b).left)out.push(a+' overlaps '+b);
     if(box('#previewCard').bottom>box('#vloPanel').top+1)out.push('preview under the timeline');if(!document.querySelector('#status').textContent)out.push('no status');return out});
    assert.deepEqual(bad,[],look);await context.close();
   }
   console.log('PASS looks: readable and uncrowded in seven, with a project open');
  };
  const fits=async()=>{   // the tool beside the picture needs no scrolling, with a clip that uses every effect
   await Promise.all([[1067,555],[1280,585],[1366,650],[1536,730],[1920,950]].map(async([width,height])=>{
    const {context,page,errors}=await open({viewport:{width,height}});const child=await add(page,2);
    const over=()=>page.evaluate(()=>document.documentElement.scrollHeight-innerHeight),bad=[],see=async name=>{await page.waitForTimeout(150);const n=await over();if(n>0)bad.push(name+' '+n);
     const cut=await page.evaluate(()=>{const side=document.querySelector('.tool-tabs').getBoundingClientRect(),dock=document.querySelector('#vloPanel').getBoundingClientRect().top;return [...document.querySelectorAll('.layout button,.layout input,.layout select,.layout textarea')].filter(e=>e.checkVisibility()&&!e.closest('#vloPanel,#undoRow,#actionBar,#previewCard')).filter(e=>{const r=e.getBoundingClientRect();return r.right>side.right+1||r.left<side.left-1||r.bottom>dock||e.tagName==='BUTTON'&&e.scrollWidth>e.clientWidth+1}).map(e=>e.textContent.slice(0,20)||e.type)});if(cut.length)bad.push(name+' cut off: '+cut)};
    await page.locator('[data-show=cut]').click();
    for(const pick of ['film','clip','picture','speed','fades','color','markers']){await page.locator(`[data-pick=${pick}]`).click();await see(pick);if(shots)await page.screenshot({path:`${shots}/${width}-${pick}.png`})}
    await page.locator('[data-pick=color]').click();await page.locator('.clip.selected [data-effect=color] select').selectOption('cool');await page.waitForTimeout(300);assert(await page.locator('[data-pick=color][data-used]').count(),'no dot on Color');
    await page.locator('[data-pick=clip]').click();assert.equal(await page.locator('.clip.selected [data-effect=color] select').isVisible(),false);
    for(const tool of ['media','edits','titles','sound']){await page.locator(`[data-show=${tool}]`).click();if(tool==='titles')await page.locator('#addTitle').click();await see(tool);if(shots)await page.screenshot({path:`${shots}/${width}-${tool}.png`})}
    // Several titles: one open at a time, by mouse or keyboard.
    await page.locator('[data-show=titles]').click();await page.locator('#playhead').evaluate(e=>{e.value='1';e.dispatchEvent(new Event('input'))});await page.locator('#addCaption').click();await page.waitForTimeout(200);
    const open2=()=>page.locator('.text-tools .fold.open').count();assert.equal(await open2(),1);assert.equal(await page.locator('.text-tools .fold').count(),2);await see('two titles');
    await page.locator('.text-tools .fold:not(.open)>b').click();assert.equal(await open2(),1);await page.locator('.text-tools .fold.open>b').focus();await page.keyboard.press('Enter');assert.equal(await open2(),0);assert.equal(await page.locator('#sequence.playing').count(),0);
    // The timeline folds and comes back working, and the choice is kept.
    const short=height<700;assert.equal(await page.locator('body.tl-folded').count(),short?1:0);if(!short)await page.locator('#foldTimeline').click();
    const tall=await page.locator('#previewCard').evaluate(e=>e.getBoundingClientRect().height);await page.locator('#foldTimeline').click();await page.waitForTimeout(300);assert(await page.locator('#previewCard').evaluate(e=>e.getBoundingClientRect().height)<tall,`the picture did not grow from ${tall} at ${width}`);
    await page.locator('[data-show=sound]').click();assert.equal(await page.locator('body.tl-folded').count(),0);await child.locator('[data-testid=timeline-clip]').first().click({position:{x:60,y:20}});await page.waitForTimeout(300);
    assert.equal(await page.evaluate(()=>document.querySelector('.clip.selected b').textContent.slice(0,2)),'1.');
    assert.deepEqual(errors,[]);page.on('dialog',d=>d.accept());await context.close();if(bad.length)console.log(`SCROLL ${width}x${height}: ${bad.join('; ')}`);else console.log(`PASS fits ${width}x${height}: no tool needs scrolling`);if(bad.length)process.exitCode=1;
   }))
  };
  const parts={fits,layout:async()=>{for(const s of [[1067,555],[1280,585],[1536,730],[1920,950]])await layout(s)},keys,elsewhere,looks};
  const results=await Promise.allSettled((process.env.VP_LAPTOP_PART||'fits,layout,keys,elsewhere,looks').split(',').map(p=>parts[p]()));
  const failed=results.filter(r=>r.status==='rejected');for(const f of failed)console.log('FAIL',f.reason.message.slice(0,900),String(f.reason.stack).split('\n').filter(l=>l.includes('vlo_laptop')).slice(0,3).join(' '));
  if(failed.length)process.exitCode=1;
 }finally{await browser.close()}
})().catch(e=>{console.error('FAIL',e);process.exit(1)});
