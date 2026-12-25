// Run only through Validation/tests/acceptance_studio.py --run node <this file>.
// The fixture has its own temporary project root and never starts a worker.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {chromium} = require('playwright');

const base = process.argv[2];
const fixture = process.env.VP_ROOT;
assert(base?.startsWith('http://127.0.0.1:') && fixture && path.basename(fixture).startsWith('vp-acceptance-'));
const editorHeaders = {'X-Studio-Editor': '1', 'Content-Type': 'application/json'};
const getEdit = async page => (await (await page.request.get('/api/editor')).json()).edits.find(e => e.plan.title === 'Lighthouse cut' && e.plan.schemaVersion===2);
const waitStatus = (page, id, text) => page.waitForFunction(({id,text}) => document.querySelector(id).textContent.includes(text), {id,text});
const save = async page => {await page.locator('#save').click(); await waitStatus(page,'#status','Edit saved.');};
// Timeline changes go into the cut by themselves a moment after each action.
const settle = page => page.waitForTimeout(700);
const clipsIn = (page, count) => page.waitForFunction(count => document.querySelectorAll('#timeline .segment').length === count, count);
// Phones and laptops show one tool at a time behind tabs.
const film=async page=>{await tool(page,'cut');const b=page.locator('[data-pick=film]');if(await b.isVisible())await b.click()};   // laptop: the title is under Film
const tool = async (page, name) => {const tab=page.locator(`[data-show=${name}]`);if(await tab.isVisible())await tab.click();};
const command = (page, name) => page.locator(`[data-vlo=${name}]`).click();

(async () => {
  const browser = await chromium.launch({channel:'chrome'});
  try {
    for (const size of [{width:1280,height:900},{width:390,height:844}]) {
      const context = await browser.newContext({baseURL:base,viewport:size,hasTouch:size.width<500,isMobile:size.width<500});
      const page = await context.newPage();
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.goto('/edit',{waitUntil:'networkidle'});
      await tool(page,'edits');
      let old = await getEdit(page);
      if(!old){
        assert.equal(await page.locator('#saved .asset').filter({hasText:'Lighthouse cut'}).count(),0);
        await page.locator('#legacyShelf summary').click();
        await page.locator('#legacySaved .asset').filter({hasText:'Lighthouse cut'}).getByRole('button',{name:'Import a copy into Vlo'}).click();
        await page.getByRole('button',{name:'Import copy'}).click();
        await page.waitForFunction(()=>document.querySelector('#status').textContent.includes('imported into Vlo'));
        old=await getEdit(page);assert(old.importedFrom);assert.notEqual(old.id,old.importedFrom.id);
      }else await page.locator('#saved .asset').filter({hasText:'Lighthouse cut'}).getByRole('button',{name:'Open edit'}).click();
      assert(await page.locator('#vloPanel').evaluate(e=>e.open));
      assert(!(await page.locator('#timeline').isVisible()));
      await waitStatus(page,'#vloStatus','ready');
      const child = page.frames().find(frame => frame.url().endsWith('/vlo/index.html'));
      assert(child);
      assert.equal(await child.locator('[data-testid=timeline-clip]').count(),2);
      // The track header (show/hide) must end where the timeline starts, leaving each clip's start and trim handle free.
      const covered=await child.evaluate(()=>{const right=document.querySelector('[data-testid=timeline-track-header]').getBoundingClientRect().right;
        const clip=[...document.querySelectorAll('[data-testid=timeline-clip]')].sort((a,b)=>a.getBoundingClientRect().left-b.getBoundingClientRect().left)[0],box=clip.getBoundingClientRect();
        const free=[2,6,12].every(x=>clip.contains(document.elementFromPoint(box.left+x,box.top+box.height/2)));
        const eye=document.querySelector('[data-testid=track-visibility-toggle]').getBoundingClientRect();return {over:right-box.left,free,eyeInside:eye.right<=right}});
      assert(covered.over<=.5&&covered.free&&covered.eyeInside,JSON.stringify(covered));
      // The normal accessible button calls Vlo's own multi-clip move command.
      await command(page,'later');
      await settle(page); await save(page);
      const moved = await getEdit(page);
      assert.equal(moved.revision,old.revision+1);
      assert.deepEqual(moved.plan.clips.map(c=>c.source),old.plan.clips.map(c=>c.source).reverse());
      // A stale device cannot overwrite this edit, even with a valid plan.
      const stale = await page.request.post('/api/editor/save',{headers:editorHeaders,data:{id:old.id,revision:old.revision,plan:old.plan}});
      assert.equal(stale.status(),409);
      // Select first clip, scrub the Studio playhead and split from the native Vlo store.
      await child.locator('[data-testid=timeline-clip]').first().click();
      await page.locator('#playhead').evaluate(input=>{input.value='2';input.dispatchEvent(new Event('input',{bubbles:true}));input.dispatchEvent(new Event('change',{bubbles:true}));});
      await page.waitForTimeout(300);await child.getByRole('button',{name:'Split Clip (Cut)'}).click();
      await clipsIn(page,3);await settle(page);
      assert.equal(await child.locator('[data-testid=timeline-clip]').count(),3);
      await page.locator('#undo').click();
      assert.equal(await page.locator('#timeline .segment').count(),2);
      await page.locator('#redo').click();
      assert.equal(await page.locator('#timeline .segment').count(),3);
      await page.locator('#undo').click();
      // Unsupported overlap must remain in the Vlo draft and leave the Studio cut intact.
      await child.evaluate(()=>{
        const s=timeline.getState(), clips=s.clips.map((c,i)=>({...c,start:i===1?0:c.start}));
        s.replaceTimelineSnapshot({tracks:s.tracks,clips,transitions:[]});
      });
      await waitStatus(page,'#vloStatus','same track cannot overlap');
      assert.equal(await page.locator('#timeline .segment').count(),2);
      await page.locator('#undo').click();await settle(page);   // drops only the change that could not be used
      assert.equal(await page.locator('#timeline .segment').count(),2);
      assert.equal(await child.evaluate(()=>timeline.getState().clips.filter(c=>c.start===0).length),1);
      await child.locator('[data-testid=timeline-clip]').first().click();
      await command(page,'overlay');await settle(page);
      await page.locator('#playSequence').click();
      await page.locator('#layerCanvas').waitFor({state:'visible'});
      await page.waitForFunction(()=>Number(document.querySelector('#playhead').value)>.15);
      await page.locator('#stopSequence').click();
      // Removing or packing one track must leave an overlay where it was.
      const layers=()=>child.evaluate(()=>{const s=timeline.getState();return s.tracks.map(t=>s.clips.filter(c=>c.trackId===t.id).map(c=>+(c.start/tps).toFixed(2)).sort((a,b)=>a-b)).filter(x=>x.length)});
      const before=await layers();assert.equal(before.length,2);
      await command(page,'pack');await settle(page);const packed=await layers();
      assert.deepEqual(packed[0],before[0]);assert.equal(packed[1][0],0);
      while((await child.evaluate(()=>timeline.getState().tracks.filter(t=>timeline.getState().clips.some(c=>c.trackId===t.id)).length))>1){await page.locator('#undo').click();await settle(page)}
      assert.deepEqual(errors,[]);
      console.log(`PASS ${size.width}px: native reorder/save, stale revision, split, Studio undo/redo, same-track rejection and layered preview`);
      await context.close();
    }
    // Preview from the media list starts the video where it can be seen.
    for(const size of [{width:1280,height:900},{width:390,height:844}]){
      const phone=size.width<500,context=await browser.newContext({baseURL:base,viewport:size,hasTouch:phone,isMobile:phone});const page=await context.newPage();
      await page.goto('/edit',{waitUntil:'networkidle'});
      const visible=async selector=>{await page.waitForTimeout(400);const box=await page.locator(selector).boundingBox();assert(box&&box.height>50&&box.y>=0&&box.y+box.height<=size.height,`${selector} is out of sight: ${JSON.stringify(box)}`)};
      await tool(page,'media');
      const row=page.locator('#assets .asset').last();
      await context.setOffline(true);await row.getByRole('button',{name:'Preview'}).click();await waitStatus(page,'#previewLabel','can’t be reached');await context.setOffline(false);
      await row.getByRole('button',{name:'Preview'}).click();
      await page.waitForFunction(()=>{const v=document.querySelector('#player');return !v.paused&&v.currentTime>.3});await visible('#player');
      await row.getByRole('button',{name:'Add to edit'}).click();
      await page.waitForFunction(()=>!document.querySelector('#playSequence').disabled);await page.locator('#playSequence').click();
      await page.waitForFunction(()=>Number(document.querySelector('#playhead').value)>.2);await visible('#player');
      console.log(`PASS ${size.width}px: Preview and Play sequence start in sight`);await context.close();
    }
    // Drag the real trim handles: by finger at phone size, by mouse at desktop size.
    {
      const made=await (await browser.newContext({baseURL:base})).request.post('/api/make/new',{data:{title:'Six second shot'}});assert(made.ok());const id=(await made.json()).id;
      execFileSync('ffmpeg',['-v','error','-y','-f','lavfi','-i','testsrc2=s=360x640:r=30:d=6','-c:v','libx264','-pix_fmt','yuv420p',path.join(fixture,'pipeline','animate',id,id+'_final.mp4')]);
    }
    for(const size of [{width:1280,height:900},{width:390,height:844}]){
      const phone=size.width<500,context=await browser.newContext({baseURL:base,viewport:size,hasTouch:phone,isMobile:phone});const page=await context.newPage();
      await page.goto('/edit',{waitUntil:'networkidle'});
      await tool(page,'media');
      await page.locator('#assets .asset').filter({hasText:'Six second shot'}).getByRole('button',{name:'Add to edit'}).click();
      await waitStatus(page,'#vloStatus','ready');
      const child=page.frames().find(frame=>frame.url().endsWith('/vlo/index.html')),cdp=await context.newCDPSession(page);
      await child.waitForFunction(()=>timeline.getState().clips[0]?.sourceDuration>5.9*tps);
      assert.equal(await page.locator('#vloStatus').textContent(),'Timeline ready.');
      // A new clip is the whole video, zoomed so both ends can be reached.
      const added=await child.evaluate(()=>{const c=timeline.getState().clips[0],b=document.querySelector('[data-testid=timeline-clip]').getBoundingClientRect();return {length:c.timelineDuration/tps,right:b.right,wide:innerWidth}});
      assert(Math.abs(added.length-6)<.05&&added.right<=added.wide,JSON.stringify(added));
      for(const gone of ['#vloApply','#vloReload','[data-vlo=undo]','[data-vlo=redo]','[data-vlo=split]','[data-vlo=trim]'])assert.equal(await page.locator(gone).count(),0,gone);
      await page.locator('#clipInspector').evaluate(e=>{e.open=true});
      for(const twice of ['.trim-tools','.clip-inout','.clip-order'])assert.equal(await page.locator(twice).filter({visible:true}).count(),0,twice);
      await page.locator('#clipInspector').evaluate(e=>{e.open=false});
      // Drag along the ruler to move the playhead.
      {
        await page.locator('#vloFrame').evaluate(e=>e.scrollIntoView({block:'center'}));await page.waitForTimeout(250);
        const ruler=await child.locator('[data-testid=timeline-ruler] canvas').boundingBox(),x=ruler.x+100,y=ruler.y+14;
        if(phone){const touch=(type,px)=>cdp.send('Input.dispatchTouchEvent',{type,touchPoints:type==='touchEnd'?[]:[{x:px,y}]});await touch('touchStart',x);for(let i=1;i<=10;i++){await touch('touchMove',x+i*8);await page.waitForTimeout(16)}await touch('touchEnd')}
        else{await page.mouse.move(x,y);await page.mouse.down();await page.mouse.move(x+80,y,{steps:10});await page.mouse.up()}
        await settle(page);const tick=await child.evaluate(()=>document.querySelector('[data-testid=timeline-clip]').getBoundingClientRect().width/6);
        const at=Number(await page.locator('#playhead').inputValue());assert(Math.abs(at-100/tick)<.12,`ruler: ${at} instead of ${100/tick}`);
      }
      // Work with a one-second clip from here.
      await child.evaluate(()=>timeline.getState().updateClipDuration(timeline.getState().clips[0].id,tps));await settle(page);
      await child.evaluate(()=>{const z=document.querySelector('[data-testid=timeline-zoom-controls] input');Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(z,'0');z.dispatchEvent(new Event('change',{bubbles:true}))});await page.waitForTimeout(200);
      const clip=()=>child.evaluate(()=>{const c=timeline.getState().clips[0];return {at:c.start/tps,from:c.offset/tps,length:c.timelineDuration/tps}});
      const drag=async(selector,dx)=>{
        await page.locator('#vloFrame').evaluate(e=>e.scrollIntoView({block:'center'}));await page.waitForTimeout(250);
        const box=await child.locator(selector).first().boundingBox(),x=box.x+box.width/2,y=box.y+box.height/2;
        if(phone){
          const touch=(type,px,py)=>cdp.send('Input.dispatchTouchEvent',{type,touchPoints:type==='touchEnd'?[]:[{x:px,y:py}]});
          await touch('touchStart',x,y);for(let i=1;i<=12;i++){await touch('touchMove',x+dx*i/12,y+i/4);await page.waitForTimeout(16)}await touch('touchEnd');
        }else{await page.mouse.move(x,y);await page.mouse.down();await page.mouse.move(x+dx,y+3,{steps:12});await page.mouse.up()}
        await settle(page);return clip();
      };
      const right='[data-testid=timeline-clip-resize-handle-right]',left='[data-testid=timeline-clip-resize-handle-left]';
      const perSecond=await child.evaluate(()=>document.querySelector('[data-testid=timeline-clip]').getBoundingClientRect().width/(timeline.getState().clips[0].timelineDuration/tps));
      const near=(got,want,label)=>assert(Math.abs(got-want)<.07,`${label}: ${got} instead of ${want}`);
      const longer=await drag(right,90);near(longer.length,1+90/perSecond,'longer');assert.equal(longer.at,0);
      const shorter=await drag(right,-110);near(shorter.length,longer.length-110/perSecond,'shorter');
      const later=await drag(left,25);near(later.at,25/perSecond,'later');near(later.from,later.at,'source start');near(later.length,shorter.length-later.at,'later length');
      const moved=await drag('[data-testid=timeline-clip]',50);assert(moved.at>later.at+.2&&Math.abs(moved.length-later.length)<.001,'moved '+JSON.stringify(moved));
      // Pulling to the edge of the timeline scrolls it, slowly enough to stop where intended.
      const wide=await child.evaluate(()=>innerWidth),grip=await child.locator(right).first().boundingBox(),frame=await page.locator('#vloFrame').boundingBox();
      const edge=await drag(right,frame.x+wide-6-grip.x-grip.width/2);assert(edge.length<moved.length+(wide/perSecond)+1,'ran away: '+JSON.stringify(edge));
      await page.locator('#undo').click();await settle(page);assert(Math.abs((await clip()).length-moved.length)<.001);
      await child.locator('[data-testid=timeline-clip]').dispatchEvent('contextmenu');
      await child.locator(right).dispatchEvent('contextmenu');assert.equal(await child.locator('[role=menu]').count(),0);
      await command(page,'pack');await settle(page);await film(page);await page.locator('#title').fill('Trimmed '+size.width);await save(page);
      const cut=(await(await page.request.get('/api/editor')).json()).edits.find(e=>e.plan.title==='Trimmed '+size.width).plan.clips[0];
      assert(Math.abs(cut.start-moved.from)<.002&&Math.abs(cut.end-cut.start-moved.length)<.002&&!('at' in cut),JSON.stringify({cut,moved}));
      // Unsaved changes to a saved edit survive the tab closing.
      await film(page);await page.locator('#title').fill('Not saved yet '+size.width);page.on('dialog',d=>d.accept());await page.reload({waitUntil:'networkidle'});
      await tool(page,'edits');
      await page.locator('#saved .asset').filter({hasText:'Trimmed '+size.width}).getByRole('button',{name:'Open edit'}).click();
      await page.locator('#vloRestore').click();assert.equal(await page.locator('#title').inputValue(),'Not saved yet '+size.width);
      await page.locator('#undo').click();assert.equal(await page.locator('#title').inputValue(),'Trimmed '+size.width);
      await settle(page);assert.equal(await page.locator('#vloRestore').isVisible(),false);
      console.log(`PASS ${size.width}px: ${phone?'finger':'mouse'} drag trims both edges, lengthens and moves a clip, and the trim is saved`);await context.close();
    }
    // A source shorter than the default one-second clip can be added and saved without fixing its end by hand.
    {
      const page=await browser.newPage({baseURL:base});
      const made=await page.request.post('/api/make/new',{data:{title:'Half second shot'}});assert(made.ok());const id=(await made.json()).id;
      execFileSync('ffmpeg',['-v','error','-y','-f','lavfi','-i','color=green:s=360x640:r=30:d=0.5','-c:v','libx264','-pix_fmt','yuv420p',path.join(fixture,'pipeline','animate',id,id+'_final.mp4')]);
      await page.goto('/edit',{waitUntil:'networkidle'});
      await page.locator('#assets .asset').filter({hasText:'Half second shot'}).getByRole('button',{name:'Add to edit'}).click();
      await film(page);await page.locator('#title').fill('Short source');await save(page);
      const cut=(await(await page.request.get('/api/editor')).json()).edits.find(e=>e.plan.title==='Short source');
      assert(Math.abs(cut.plan.clips[0].end-.5)<.05);
      console.log('PASS source shorter than one second is added at its own length');await page.close();
    }
    // Optional, receipt-verified fixture output. It is staged as a finished synthetic cartoon,
    // and Studio's ordinary catalog and export queue are used to assemble the final cut.
    const take = process.env.VP_VLO_NEURAL_FIXTURE;
    if(take){
      const page=await browser.newPage({baseURL:base});
      const created=await page.request.post('/api/make/new',{data:{title:'Verified fictional animated character'}});
      assert(created.ok());const id=(await created.json()).id;
      assert(/^[A-Za-z0-9_-]+$/.test(id));
      const final=path.join(fixture,'pipeline','animate',id,id+'_final.mp4');
      fs.copyFileSync(take,final,fs.constants.COPYFILE_EXCL);
      let catalog=await(await page.request.get('/api/editor')).json();
      const animated=catalog.assets.find(a=>a.make===id);assert(animated);
      await page.goto('/edit',{waitUntil:'networkidle'});
      await page.locator('#new').click();
      await page.locator('#assets .asset').filter({hasText:'Verified fictional animated character'}).getByRole('button',{name:'Add to edit'}).click();
      await page.waitForFunction(()=>document.querySelectorAll('#timeline .segment').length===1);
      await film(page);await page.locator('#title').fill('Synthetic animated Vlo export');
      await waitStatus(page,'#vloStatus','ready');
      await save(page);const response=page.waitForResponse(r=>r.url().endsWith('/api/editor/export'));await page.locator('#export').click();await page.getByRole('button',{name:'Queue export'}).click();const receipt=await response;assert(receipt.ok(),await receipt.text());
      await waitStatus(page,'#status','Export requested');
      catalog=await(await page.request.get('/api/editor')).json();
      const edit=catalog.edits.find(e=>e.plan.title==='Synthetic animated Vlo export');assert(edit);
      assert.equal(edit.plan.clips[0].source,animated.source);
      const folder=path.join(fixture,'pipeline','edits',edit.id,'exports');
      const exports=fs.readdirSync(folder).filter(name=>name.endsWith('.json'));assert.equal(exports.length,1);
      const snapshot=path.basename(exports[0],'.json');
      execFileSync(process.env.VP_VLO_VALIDATION_PYTHON,[path.join(fixture,'pipeline','studio_edit.py'),'render',edit.id,snapshot],{timeout:120000});
      const output=path.join(folder,snapshot+'.mp4');assert(fs.statSync(output).size>0);
      const streams=JSON.parse(execFileSync('ffprobe',['-v','error','-show_streams','-of','json',output])).streams;
      assert(streams.some(s=>s.codec_name==='h264')&&streams.some(s=>s.codec_name==='aac'));
      console.log('PASS receipt-verified synthetic character through ordinary cartoon catalog, Vlo, saved cut and real H.264/AAC render');
      await page.close();
    }
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
