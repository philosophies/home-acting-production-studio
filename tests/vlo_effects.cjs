// Clip effects through the page: picture, speed, crossfade, color, markers and moving titles, on a laptop and a phone.
// Run through Validation/tests/acceptance_studio.py --run node <this file>. VP_EFFECT_PART=controls,timeline,phone,titles,shots
const assert=require('node:assert/strict'),path=require('node:path'),{execFileSync}=require('node:child_process'),fs=require('node:fs');
const {chromium}=require('playwright');
const base=process.argv.at(-1),fixture=process.env.VP_ROOT,shots=process.env.VP_LAPTOP_SHOTS;
assert(base?.startsWith('http://127.0.0.1:')&&fixture&&path.basename(fixture).startsWith('vp-acceptance-'));
const near=(a,b,by=.02,what='')=>assert(Math.abs(a-b)<=by,`${what} ${a} is not ${b}`);
(async()=>{
 const browser=await chromium.launch({channel:'chrome'});
 const errors=[];
 async function open(options,clips=2){
  const context=await browser.newContext({baseURL:base,...options}),page=await context.newPage();
  page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(9000);await page.goto('/edit',{waitUntil:'networkidle'});
  await page.locator('[data-show=media]').click();
  for(let i=0;i<clips;i++){await page.locator('[data-show=media]').click();await page.locator('#assets .asset').filter({hasText:'Wide shot'}).getByRole('button',{name:'Add to edit'}).click();
   await page.waitForFunction(n=>document.querySelectorAll('#timeline .segment').length===n,i+1)}
  await page.waitForFunction(()=>!document.querySelector('#playSequence').disabled);await page.locator('[data-show=cut]').click();
  if(!await page.locator('#clipInspector').evaluate(d=>d.open))await page.locator('#clipInspector>summary').click();
  await page.waitForTimeout(500);return {context,page,child:page.frames().find(f=>f.url().endsWith('/vlo/index.html'))};
 }
 const card=page=>page.locator('#clips .clip.selected');
 async function tool(page,name){const tab=page.locator(`[data-pick=${name==='crossfade'?'fades':name}]`);if(await tab.isVisible())await tab.click();const d=card(page).locator(`details[data-effect=${name}]`);if(!await d.evaluate(d=>d.open))await d.locator('summary').click();return d}
 const slide=async(page,name,label,value)=>{const d=await tool(page,name);await d.getByLabel(label,{exact:true}).evaluate((n,v)=>{n.value=v;n.dispatchEvent(new Event('input',{bubbles:true}));n.dispatchEvent(new Event('change',{bubbles:true}))},String(value));await page.waitForTimeout(350)};
 const pick=async(page,name,label,value)=>{const d=await tool(page,name);await d.getByLabel(label).selectOption(String(value));await page.waitForTimeout(450)};
 const total=page=>page.locator('#duration').textContent().then(parseFloat);
 const save=async page=>{const got=page.waitForResponse(r=>r.url().endsWith('/api/editor/save'));await page.locator('#save').click();const r=await got;assert(r.ok(),await r.text());await page.waitForFunction(()=>document.querySelector('#status').textContent==='Edit saved.');await page.waitForTimeout(400);return (await r.json()).plan};
 const pixel=(page,x,y)=>page.evaluate(([x,y])=>{const c=document.querySelector('#layerCanvas');return [...c.getContext('2d').getImageData(x*c.width|0,y*c.height|0,1,1).data].slice(0,3)},[x,y]);
 const clipAt=(child,i)=>child.evaluate(i=>{const c=[...timeline.getState().clips].sort((a,b)=>a.start-b.start)[i];return {id:c.id,start:c.start/tps,length:c.timelineDuration/tps,markers:(c.components.find(x=>x.type==='markers')?.parameters.markers||[]).map(m=>m.sourceTimeTicks/tps)}},i);
 const choose=async(page,child,i)=>{await child.evaluate(i=>{const s=timeline.getState();s.selectClip([...s.clips].sort((a,b)=>a.start-b.start)[i].id)},i);await page.waitForTimeout(500)};
 try{
  const made=await(await browser.newContext({baseURL:base})).request.post('/api/make/new',{data:{title:'Wide shot'}});assert(made.ok());const id=(await made.json()).id;
  execFileSync('ffmpeg',['-v','error','-y','-f','lavfi','-i','color=c=0x3060c0:s=640x360:r=30:d=6','-c:v','libx264','-pix_fmt','yuv420p',path.join(fixture,'pipeline','animate',id,id+'_final.mp4')]);
  const laptop={viewport:{width:1536,height:730}};
  const controls=async()=>{
   const {context,page,child}=await open(laptop);near(await total(page),12);
   await choose(page,child,0);
   // Picture: bars above and below, until Fill the frame
   await (await tool(page,'picture')).getByRole('button',{name:'Fill the frame'}).click();await page.waitForTimeout(700);
   assert((await pixel(page,.5,.05))[2]>120,'the frame is not filled');
   let plan=await save(page);near(plan.clips[0].view[0],3.161,.003);assert.equal(plan.tracks.length,1);
   await pick(page,'picture','Slow move','in');await slide(page,'picture','Crop left',30);await slide(page,'picture','Up or down',20);
   plan=await save(page);near(plan.clips[0].viewEnd[0],plan.clips[0].view[0]*1.25,.001);near(plan.clips[0].crop[0],.3);near(plan.clips[0].view[2],.2);
   await page.keyboard.press('Control+z');await page.keyboard.press('Control+z');await page.waitForTimeout(400);assert.equal((await save(page)).clips[0].crop,undefined,'Undo keeps the crop');
   await (await tool(page,'picture')).getByRole('button',{name:'Reset picture'}).click();await page.waitForTimeout(400);
   plan=await save(page);assert(!plan.clips[0].view&&!plan.clips[0].viewEnd&&!plan.clips[0].crop);
   // Speed: later clips follow and the timeline agrees
   await pick(page,'speed','Play this clip at',2);near(await total(page),9);near((await clipAt(child,0)).length,3);near((await clipAt(child,1)).start,3);
   await pick(page,'speed','Play this clip at',.5);near(await total(page),18);
   await pick(page,'speed','Play this clip at',2);
   // Crossfade needs a clip before
   assert.equal(await (await tool(page,'crossfade')).locator('select').count(),0);
   await choose(page,child,1);await pick(page,'crossfade','Dissolve from the clip before',1);
   // Color shows at once and is stored
   await pick(page,'color','Look','mono');const [r,g,b]=await pixel(page,.5,.5);assert(Math.max(r,g,b)-Math.min(r,g,b)<6,`not grey: ${r},${g},${b}`);
   await slide(page,'color','Warmth',50);plan=await save(page);
   assert.deepEqual([plan.clips[0].speed,plan.clips[1].crossfade,plan.clips[1].color.look,plan.clips[1].color.warmth],[2,1,'mono',.5]);near(plan.clips[1].at,3);
   const look=(await tool(page,'color')).getByLabel('Look');await look.focus();await page.evaluate(()=>window.wasAt=scrollY);await look.selectOption('cool');await page.waitForTimeout(500);
   assert.equal(await page.evaluate(()=>document.activeElement.closest('[data-effect]')?.dataset.effect),'color','focus is lost');near(await page.evaluate(()=>scrollY-window.wasAt),0,2,'the page jumps');await save(page);
   // It all comes back after a reload
   await page.goto('/edit',{waitUntil:'networkidle'});await page.locator('[data-show=edits]').click();await page.locator('#saved .asset').first().getByRole('button',{name:'Open edit'}).click();await page.waitForTimeout(700);
   assert.equal(await page.locator('#status').textContent().then(t=>/Unsaved/.test(t)),false,'opening an edit changes it');near(await total(page),9);
   // Moving title
   await page.locator('[data-show=titles]').click();await page.locator('#addTitle').click();await page.locator('#textItems').getByLabel('Movement').selectOption('left');await page.waitForTimeout(300);
   plan=await save(page);assert.equal(plan.text[0].move,'left');await context.close();console.log('PASS controls: picture, speed, crossfade, color, moving title, Undo, Save and reopen');
  };
  const timeline=async()=>{   // changes made in the Vlo timeline keep the effects
   const {context,page,child}=await open(laptop);await choose(page,child,0);
   await pick(page,'speed','Play this clip at',2);await pick(page,'picture','Slow move','in');
   await page.locator('#vloPanel').click({position:{x:4,y:4}});await page.keyboard.press('Home');for(let i=0;i<30;i++)await page.keyboard.press('ArrowRight');await page.waitForTimeout(400);
   await page.keyboard.press('m');await page.waitForTimeout(500);let plan=await save(page);assert.equal(plan.clips[0].markers.length,1,'M adds no marker');near(plan.clips[0].markers[0],2,.05);near((await clipAt(child,0)).markers[0],1,.03);
   // Vlo's own marker button
   for(let i=0;i<15;i++)await page.keyboard.press('ArrowRight');await page.waitForTimeout(400);await choose(page,child,0);await page.waitForTimeout(200);
   const headNow=await page.locator('#headTime').textContent().then(parseFloat);
   if(headNow<1.4){for(let i=0;i<45;i++)await page.keyboard.press('ArrowRight');await page.waitForTimeout(400)}
   await child.locator('[data-testid=timeline-add-marker]').click();await page.waitForTimeout(700);plan=await save(page);assert.equal(plan.clips[0].markers.length,2,'the timeline’s marker button is not kept');near(plan.clips[0].markers[1],3,.08);
   // Split: speed stays, the slow move carries on across the cut
   await page.keyboard.press('s');await page.waitForTimeout(800);plan=await save(page);assert.equal(plan.clips.length,3);
   const [a,b]=plan.clips;assert.deepEqual([a.speed,b.speed],[2,2]);near(a.end,b.start,.001);near(a.viewEnd[0],b.view[0],.002);near(b.viewEnd[0],1.25,.001);near(a.at+(a.end-a.start)/2,b.at,.002);near(await total(page),9);
   // Remove a marker, move the last clip away, close the gap
   const marks=await (await tool(page,'markers')).getByRole('button',{name:/Remove marker/}).count();if(marks){await (await tool(page,'markers')).getByRole('button',{name:/Remove marker/}).first().click();await page.waitForTimeout(400);assert.equal(await (await tool(page,'markers')).getByRole('button',{name:/Remove marker/}).count(),marks-1)}
   await choose(page,child,1);await page.keyboard.press('Control+d');await page.waitForTimeout(700);plan=await save(page);assert.equal(plan.clips.length,4);assert.equal(plan.clips.filter(c=>c.speed===2).length,3);
   await page.locator('[data-vlo=remove]').click();await page.waitForTimeout(700);assert.equal((await save(page)).clips.length,3);near(await total(page),9,.03);
   await context.close();console.log('PASS timeline: markers, split, duplicate and remove keep speed, moves and markers');
  };
  const phone=async()=>{
   const {context,page}=await open({viewport:{width:412,height:915},isMobile:true,hasTouch:true,deviceScaleFactor:2});
   await pick(page,'speed','Play this clip at',.5);near(await total(page),18);await pick(page,'color','Look','warm');
   await (await tool(page,'picture')).getByRole('button',{name:'Fill the frame'}).tap();await page.waitForTimeout(500);
   await (await tool(page,'markers')).getByRole('button',{name:'Add marker at playhead'}).tap();await page.waitForTimeout(400);
   const plan=await save(page),c=plan.clips.find(c=>c.speed);assert(c.view&&c.color&&c.markers.length===1);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'the page is wider than the phone');
   assert.equal(await page.frames().find(f=>f.url().endsWith('/vlo/index.html')).locator('[data-testid=timeline-add-marker]').isVisible(),false);
   if(shots)await page.screenshot({path:path.join(shots,'fx-phone.png')});await context.close();console.log('PASS phone: the same tools work by touch and nothing is wider than the screen');
  };
  const titles=async()=>{   // a moving title is in the same place in the preview and in the export
   const context=await browser.newContext({baseURL:base,...laptop}),page=await context.newPage(),headers={'X-Studio-Editor':'1','Content-Type':'application/json'};
   const text=[['left',0],['rise',1.5],['roll',3],['',4.5]].map(([move,at])=>({role:'title',text:'Take one',at,duration:1.5,position:'middle',size:'large',...(move&&{move})}));
   const made=await page.request.post('/api/editor/save',{headers,data:{id:null,revision:0,plan:{title:'Moving titles',format:'vertical',schemaVersion:2,projectId:null,tracks:[{id:'t',visible:true,mute:false,lock:false}],
    clips:[{source:`animate/${id}/${id}_final.mp4`,start:0,end:6,volume:1,at:0,track:'t',opacity:1,view:[3.3,0,0]}],text}}});assert(made.ok(),await made.text());const edit=await made.json();
   assert((await page.request.post('/api/editor/export',{headers,data:{id:edit.id,revision:edit.revision}})).ok());
   const folder=path.join(fixture,'pipeline','edits',edit.id,'exports'),name=path.basename(fs.readdirSync(folder).find(f=>f.endsWith('.json')),'.json');
   execFileSync(process.env.VP_VLO_VALIDATION_PYTHON,[path.join(fixture,'pipeline','studio_edit.py'),'render',edit.id,name],{timeout:60000});
   await page.goto('/edit?edit='+edit.id,{waitUntil:'networkidle'});await page.waitForFunction(()=>!document.querySelector('#playSequence').disabled);
   let still=null;   // the browser and FFmpeg set a line a few pixels apart, moving or not, so compare with a still title
   for(const t of [150,6,12,36,51,84,102,113,123].map(n=>n/30)){
    await page.locator('#playhead').evaluate((n,t)=>{n.value=t;n.dispatchEvent(new Event('input',{bubbles:true}));n.dispatchEvent(new Event('change',{bubbles:true}))},String(t));await page.waitForTimeout(350);
    const seen=await page.evaluate(()=>{const c=document.querySelector('#layerCanvas').getBoundingClientRect(),s=document.querySelector('#overlay span').getBoundingClientRect(),k=720/c.width,cut=(v,m)=>Math.max(0,Math.min(m,v));
     return [cut((s.left-c.left)*k,720),cut((s.top-c.top)*k,1280),cut((s.right-c.left)*k,720),cut((s.bottom-c.top)*k,1280)]});
    const raw=execFileSync('ffmpeg',['-v','error','-ss',(t-.005).toFixed(3),'-i',path.join(folder,name+'.mp4'),'-frames:v','1','-pix_fmt','gray','-f','rawvideo','-'],{maxBuffer:1<<24}),back=raw[1280*720-1]===raw[0]?raw[0]:Math.max(raw[0],raw[1280*720-1]);
    let box=[720,1280,0,0];for(let y=0;y<1280;y++)for(let x=0;x<720;x++)if(raw[y*720+x]<back*.7)box=[Math.min(box[0],x),Math.min(box[1],y),Math.max(box[2],x+1),Math.max(box[3],y+1)];
    still??=seen.map((v,i)=>v-box[i]);if(t===5)console.log('still title, preview minus export:',still.map(Math.round).join());
    seen.forEach((v,i)=>near(v-(i%2?still[i]:0),box[i],i%2?6:12,`title at ${t} s, preview ${seen.map(Math.round)}, export ${box}:`));
   }
   await context.close();console.log('PASS titles: moving titles sit in the same place in the preview and the export');
  };
  const pictures=async()=>{if(!shots)return;const {context,page,child}=await open(laptop);await choose(page,child,1);await pick(page,'crossfade','Dissolve from the clip before',1);await tool(page,'picture');await page.screenshot({path:path.join(shots,'fx-laptop.png')});await tool(page,'color');await page.locator('[data-effect=color]:visible').scrollIntoViewIfNeeded();await page.screenshot({path:path.join(shots,'fx-color.png')});await context.close()};
  const parts={controls,timeline,phone,titles,shots:pictures};
  let failed=0;for(const p of (process.env.VP_EFFECT_PART||'controls,timeline,phone,titles,shots').split(','))try{await parts[p]()}catch(e){failed++;console.error('FAIL',p,e.stack.split('\n').slice(0,6).join('\n'))}
  assert.deepEqual(errors,[]);assert.equal(failed,0);
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
