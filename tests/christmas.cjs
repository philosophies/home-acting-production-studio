// The Christmas pieces through the pages: green screen, transitions, finishes, own music and picture, and the premiere on Home.
// Run through tests/acceptance_studio.py --run node <this file>. VP_CHRISTMAS_PART=green,joins,sound,phone,home  VP_SHOTS=folder
const assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs'),{execFileSync}=require('node:child_process');
const {chromium}=require('playwright');
const base=process.argv.at(-1),fixture=process.env.VP_ROOT,shots=process.env.VP_SHOTS,py=process.env.VP_PY||'python';
assert(base?.startsWith('http://127.0.0.1:')&&fixture&&path.basename(fixture).startsWith('vp-acceptance-'));
const parts=(process.env.VP_CHRISTMAS_PART||'green,joins,sound,phone,home').split(','),pipe=path.join(fixture,'pipeline');
const ff=(...a)=>execFileSync('ffmpeg',['-v','error','-nostdin','-y',...a]);
const near=(got,want,by,what)=>assert(got.every((v,i)=>Math.abs(v-want[i])<=by),`${what}: ${got} is not ${want}`);
const PURPLE=[128,32,192],ORANGE=[230,120,20],SKIN=[201,138,106];
(async()=>{
 const browser=await chromium.launch({channel:'chrome'}),errors=[],api=(await browser.newContext({baseURL:base})).request;
 const film=async(title,...input)=>{const r=await api.post('/api/make/new',{data:{title}});assert(r.ok(),await r.text());const id=(await r.json()).id;
  ff(...input,'-vf','scale=out_color_matrix=bt709:out_range=tv,format=yuv420p','-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709',      // labelled as a phone labels its films
   '-c:v','libx264','-crf','14','-preset','veryfast','-movflags','+faststart',path.join(pipe,'animate',id,id+'_final.mp4'));return id};
 const place=async(name,color)=>{const file=path.join(fixture,name+'.png');ff('-f','lavfi','-i',`color=c=${color}:s=768x1344`,'-frames:v','1',file);
  const r=await api.post('/api/library/background-upload?name='+name+'&for=cartoon',{data:fs.readFileSync(file)});assert(r.ok(),await r.text())};
 const uneven='gradients=s=720x1280:c0=0x1e9a3c:c1=0x46c86a:x0=0:y0=0:x1=720:y1=1280:d=4:r=30:speed=0.00001,drawbox=x=210:y=400:w=300:h=600:color=0xc98a6a:t=fill';
 await film('Green take','-f','lavfi','-i',uneven);await film('Red take','-f','lavfi','-i','color=c=0xc03030:s=720x1280:r=30:d=4');await film('Blue take','-f','lavfi','-i','color=c=0x3030c0:s=720x1280:r=30:d=4');
 await place('palace','0x8020c0');await place('beach','0xe67814');
 async function open(options,...clips){
  const context=await browser.newContext({baseURL:base,...options}),page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(9000);page.saves={open:0};const isSave=r=>r.url().endsWith('/api/editor/save');page.on('request',r=>{if(isSave(r))page.saves.open++});page.on('requestfailed',r=>{if(isSave(r)){page.saves.open--;page.saves.bad='a save did not arrive'}});page.on('response',async r=>{if(!isSave(r))return;const t=await r.text();if(r.ok()){const e=JSON.parse(t);page.saves.id=e.id;page.saves.revision=e.revision}else page.saves.bad=t;page.saves.open--});
  await page.goto('/edit',{waitUntil:'networkidle'});let n=0;
  for(const name of clips){await page.locator('[data-show=media]').click();await page.locator('#assets .asset').filter({hasText:name}).getByRole('button',{name:'Add to edit'}).click();n++;await page.waitForFunction(n=>document.querySelectorAll('#timeline .segment').length===n,n)}
  await page.waitForFunction(()=>!document.querySelector('#playSequence').disabled);await page.locator('[data-show=cut]').click();
  if(!await page.locator('#clipInspector').evaluate(d=>d.open))await page.locator('#clipInspector>summary').click();await page.waitForTimeout(500);
  return {context,page,child:page.frames().find(f=>f.url().endsWith('/vlo/index.html'))};
 }
 const tool=async(page,name)=>{const tab=page.locator(`[data-pick=${name==='crossfade'?'fades':name}]`);if(await tab.isVisible())await tab.click();const d=page.locator(`#clips .clip.selected details[data-effect=${name}]`);if(!await d.evaluate(d=>d.open))await d.locator('summary').click();return d};
 const choose=async(page,child,i)=>{await child.evaluate(i=>{const s=timeline.getState();s.selectClip([...s.clips].sort((a,b)=>a.start-b.start)[i].id)},i);await page.waitForTimeout(500)};
 const pixel=(page,x,y)=>page.evaluate(([x,y])=>{const c=document.querySelector('#layerCanvas');return [...c.getContext('2d').getImageData(x*c.width|0,y*c.height|0,1,1).data].slice(0,3)},[x,y]);
 const seek=async(page,t)=>{await page.locator('#playhead').evaluate((n,t)=>{n.value=t;n.dispatchEvent(new Event('input',{bubbles:true}));n.dispatchEvent(new Event('change',{bubbles:true}))},String(t));await page.waitForTimeout(650)};
 const frame=page=>page.evaluate(()=>{const c=document.querySelector('#layerCanvas'),s=document.createElement('canvas');s.width=72;s.height=128;s.getContext('2d').drawImage(c,0,0,72,128);return [...s.getContext('2d').getImageData(0,0,72,128).data]});
 // Pressing Save has to leave the edit in the Studio as it is on the page. An automatic save may already be carrying it, and then the press sends nothing more: so the answer is read from the Studio.
 const save=async page=>{await page.locator('#save').click();let at='';for(const end=Date.now()+15000;Date.now()<end;){at=await page.locator('#status').textContent();if(/^(Edit saved|Saved)/.test(at)&&page.saves.id&&!page.saves.open)break;await page.waitForTimeout(100)}
  assert(/^(Edit saved|Saved)/.test(at)&&page.saves.id&&!page.saves.open,`Save was pressed, but the page says: ${at}`);assert(!page.saves.bad,page.saves.bad);const kept=(await(await page.request.get('/api/editor')).json()).edits.find(e=>e.id===page.saves.id);assert(kept,'the edit is not in the Studio');assert.equal(kept.revision,page.saves.revision,'the Studio has another version than the page');return kept};
 const shot=async(page,name)=>{if(shots)await page.screenshot({path:path.join(shots,name+'.png')})};
 // Export for real, then hold the page's preview against the finished film at these times.
 async function compare(page,times,limit,what){
  const kept=await save(page),r=await page.request.post('/api/editor/export',{headers:{'X-Studio-Editor':'1'},data:{id:kept.id,revision:kept.revision}});assert(r.ok(),await r.text());
  const dir=path.join(pipe,'edits',kept.id,'exports'),id=fs.readdirSync(dir).filter(f=>f.endsWith('.json')).map(f=>[fs.statSync(path.join(dir,f)).mtimeMs,f.slice(0,-5)]).sort((a,b)=>b[0]-a[0])[0][1];
  execFileSync(py,[path.join(pipe,'studio_edit.py'),'render',kept.id,id],{stdio:['ignore','ignore','inherit']});
  for(const t of times){await seek(page,t);const raw=execFileSync('ffmpeg',['-v','error','-ss',String(t),'-i',path.join(dir,id+'.mp4'),'-frames:v','1','-vf','scale=72:128:flags=area','-pix_fmt','rgba','-f','rawvideo','-']);
   let off=255;for(let tries=0;tries<12&&off>=limit;tries++){if(tries)await page.waitForTimeout(250);const seen=await frame(page);let sum=0,n=0;for(let i=0;i<seen.length;i++)if(i%4<3){sum+=Math.abs(seen[i]-raw[i]);n++}off=sum/n}      // a paused video may still be finding its frame
   console.log(`  ${what} at ${t} s: preview and film differ by ${off.toFixed(1)} of 255`);assert(off<limit,`${what} at ${t} s: preview and film differ by ${off}`)}
  return kept;
 }
 const laptop={viewport:{width:1536,height:730}},pass=m=>console.log('PASS '+m);
 const run={
  green:async()=>{
   const {context,page,child}=await open(laptop,'Green take');await choose(page,child,0);
   let g=await tool(page,'green');await shot(page,'green-before');await g.getByRole('button',{name:'Remove the green screen'}).click();await page.waitForTimeout(900);
   const [a,b,c]=[await pixel(page,.03,.03),await pixel(page,.95,.95),await pixel(page,.5,.55)];
   near(a,b,3,'the dark and the light green show the same place');assert([PURPLE,ORANGE].some(p=>p.every((v,i)=>Math.abs(v-a[i])<6)),'a place from the Library: '+a);near(c,SKIN,12,'the actor');
   pass('one press takes the green out and puts a place there');
   g=await tool(page,'green');await g.getByRole('button',{name:'beach'}).click();await page.waitForTimeout(700);near(await pixel(page,.03,.03),ORANGE,6,'beach');
   g=await tool(page,'green');await g.getByRole('button',{name:'palace'}).click();await page.waitForTimeout(700);near(await pixel(page,.03,.03),PURPLE,6,'palace');await shot(page,'green-palace');
   const mine=path.join(fixture,'20261224_1015.jpg');ff('-f','lavfi','-i','color=c=0x10a0a0:s=3000x2000','-frames:v','1',mine);
   g=await tool(page,'green');await g.locator('input[type=file]').setInputFiles(mine);await page.waitForFunction(()=>/behind you now/.test(document.querySelector('#status').textContent));await page.waitForTimeout(900);
   near(await pixel(page,.03,.03),[16,160,160],8,'her own picture');
   g=await tool(page,'green');await g.locator('input[type=file]').setInputFiles(mine);const mineNow=async()=>(await(await page.request.get('/api/editor')).json()).places.filter(p=>p.file.includes('picture_2026')).length;for(let i=0;i<100&&await mineNow()<2;i++)await page.waitForTimeout(100);await page.waitForTimeout(700);
   const places=(await(await page.request.get('/api/editor')).json()).places.map(p=>p.file);assert.equal(places.filter(f=>f.includes('picture_2026')).length,2,'a second picture never replaces the first: '+places);
   pass('her own picture, and a second one with the same name');
   // She picks one while Save is still working: it waits, goes in, and is behind her.
   const late=path.join(fixture,'Late sky.jpg');ff('-f','lavfi','-i','color=c=0xb0b020:s=1600x1200','-frames:v','1',late);await page.route('**/api/editor/save',async r=>{await new Promise(x=>setTimeout(x,2500));await r.continue()});
   g=await tool(page,'green');const going=page.waitForRequest(r=>r.url().endsWith('/api/editor/save'));await page.locator('#save').click();await going;await g.locator('input[type=file]').setInputFiles(late);await page.waitForFunction(()=>/behind you now/.test(document.querySelector('#status').textContent));await page.waitForTimeout(900);await page.unroute('**/api/editor/save');
   near(await pixel(page,.03,.03),[176,176,32],8,'the picture she picked while Save was working');assert.equal((await save(page)).plan.clips[0].green.behind.includes('Late_sky')||(await save(page)).plan.clips[0].green.behind.toLowerCase().includes('late'),true);pass('a picture picked while Save is working goes in');
   g=await tool(page,'green');await g.getByRole('button',{name:'palace'}).click();await page.waitForTimeout(500);
   await compare(page,[.5,2],3,'green screen');
   const pic=await tool(page,'picture');await pic.getByLabel('Zoom',{exact:true}).evaluate(n=>{n.value=60;n.dispatchEvent(new Event('change',{bubbles:true}))});await page.waitForTimeout(500);
   await compare(page,[1],3,'smaller in the palace');
   g=await tool(page,'green');await g.getByRole('button',{name:'Pick the green again'}).click();await page.waitForTimeout(500);
   const box=await page.locator('#layerCanvas').boundingBox();await page.mouse.click(box.x+box.width*.5,box.y+box.height*.55);await page.waitForFunction(()=>/isn’t green/.test(document.querySelector('#status').textContent));
   await page.mouse.click(box.x+box.width*.3,box.y+box.height*.75);await page.waitForFunction(()=>/Got it/.test(document.querySelector('#status').textContent));
   const kept=await save(page),k=kept.plan.clips[0].green.key;assert(k[1]>150&&k[1]>1.8*k[0],'the light green near the bottom: '+k);
   pass('tapping the green picks it; tapping her does not');
   await page.goto('/edit',{waitUntil:'networkidle'});await page.locator('[data-show=edits]').click();await page.locator('#saved .asset').first().getByRole('button',{name:'Open edit'}).click();await page.waitForTimeout(1500);near(await pixel(page,.03,.03),PURPLE,6,'after opening it again');
   await choose(page,page.frames().find(f=>f.url().endsWith('/vlo/index.html')),0);g=await tool(page,'green');await g.getByRole('button',{name:'Green screen off'}).click();await page.waitForTimeout(600);assert.equal((await save(page)).plan.clips[0].green,undefined);
   await page.keyboard.press('Control+z');await page.waitForTimeout(500);assert((await save(page)).plan.clips[0].green,'Undo brings it back');pass('kept, switched off, undone');
   await context.close();
   const red=await open(laptop,'Red take');await choose(red.page,red.child,0);await (await tool(red.page,'green')).getByRole('button',{name:'Remove the green screen'}).click();await red.page.waitForFunction(()=>/No green screen found/.test(document.querySelector('#status').textContent));pass('a film without green says so');await red.context.close();
  },
  joins:async()=>{
   const {context,page,child}=await open(laptop,'Red take','Blue take');await choose(page,child,1);
   for(const [name,times] of [['slide',[4.2,4.5,4.8]],['whip',[4.1,4.5,4.9]],['white',[4.2333,4.5,4.7666]]      /* on a frame: between two the fade is a step apart */]){
    const d=await tool(page,'crossfade');await d.getByLabel('Change from the clip before').selectOption(name);await page.waitForTimeout(500);
    await (await tool(page,'crossfade')).getByLabel('Dissolve from the clip before').selectOption('1');await page.waitForTimeout(700);await page.locator('#stopSequence').click().catch(()=>{});
    await compare(page,times,name==='whip'?9:6,name);if(name!=='whip'){await seek(page,name==='white'?4.5:4.4);await shot(page,'join-'+name)}pass(name+' looks the same in the preview and the film');
   }
   const d=await tool(page,'crossfade');await d.getByLabel('Dissolve from the clip before').selectOption('0');await page.waitForTimeout(500);const cut=(await save(page)).plan.clips[1];assert(!cut.join&&!cut.crossfade,'a straight cut has no transition left');
   for(const [name,limit] of [['dream',6],['film',7]]){const c=await tool(page,'color');await c.getByLabel('Finish').selectOption(name);await page.waitForTimeout(500);await compare(page,[5.5],limit,name);await shot(page,'finish-'+name);pass(name+' looks the same in the preview and the film')}
   await (await tool(page,'color')).getByRole('button',{name:'Reset color'}).click();await page.waitForTimeout(400);assert.equal((await save(page)).plan.clips[1].style,undefined);pass('Reset color takes the finish off');await context.close();
  },
  sound:async()=>{
   const {context,page}=await open(laptop,'Blue take');await page.locator('[data-show=sound]').click();
   const tune=path.join(fixture,'My song.mp3');ff('-f','lavfi','-i','sine=440:d=3',tune);
   const kit=await page.locator('#effectsChoice option').allTextContents();assert.equal(kit.filter(x=>x!=='Choose sound effect').length,12,'the sounds that come with it: '+kit);
   await page.locator('#effectsChoice').selectOption({label:'Applause'});await page.locator('#listenEffect').click();await page.waitForTimeout(500);await page.locator('#addEffect').click();await page.waitForTimeout(500);assert.equal((await save(page)).plan.audio.effects[0].source,'edits/audio/effects/Applause.wav');pass('twelve sounds are there; Applause goes in');
   await page.locator('[data-own-sound=music]').click();await page.locator('#soundFile').setInputFiles(tune);await page.waitForFunction(()=>/Your music is ready/.test(document.querySelector('#status').textContent));
   await shot(page,'sound');await page.locator('#addMusic').click();await page.waitForTimeout(700);const kept=await save(page);assert.equal(kept.plan.audio.music[0].source,'edits/audio/music/My song.m4a');
   const bad=path.join(fixture,'bad.mp3');fs.writeFileSync(bad,'words');await page.locator('[data-own-sound=effects]').click();await page.locator('#soundFile').setInputFiles(bad);await page.waitForFunction(()=>/Couldn't read that sound/.test(document.querySelector('#status').textContent));
   pass('her own music goes in; a file that is not a sound says so');await context.close();
  },
  phone:async()=>{
   const {context,page}=await open({viewport:{width:384,height:832},isMobile:true,hasTouch:true,deviceScaleFactor:2},'Green take');
   await page.locator('#clips .clip').first().scrollIntoViewIfNeeded();const g=page.locator('#clips details[data-effect=green]').first();if(!await g.evaluate(d=>d.open))await g.locator('summary').tap();
   await g.getByRole('button',{name:'Remove the green screen'}).tap();await page.waitForTimeout(1200);near(await pixel(page,.5,.55),SKIN,12,'the actor on a phone');
   const d=page.locator('#clips details[data-effect=green]').first();await d.scrollIntoViewIfNeeded();await shot(page,'phone-green');
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'the page is wider than the phone');
   for(const b of await d.locator('button').all()){const r=await b.boundingBox();assert(r.height>=40,'too small to tap: '+await b.textContent()+' '+r.height)}
   pass('green screen by touch on a phone');await context.close();
  },
  home:async()=>{
   const id=await film('Kept film','-f','lavfi','-i','testsrc2=s=720x1280:r=30:d=2'),meta=path.join(pipe,'animate',id,'make.json'),was=JSON.parse(fs.readFileSync(meta,'utf8')),day=n=>{const d=new Date(Date.now()+n*864e5);return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`};
   const context=await browser.newContext({baseURL:base,viewport:{width:1536,height:900}}),page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
   fs.writeFileSync(meta,JSON.stringify({...was,owner:'family',show_after:day(1)}));await page.goto('/',{waitUntil:'networkidle'});await page.waitForTimeout(500);
   assert(await page.locator('#premiere').isHidden(),'shown a day early');assert(!(await(await page.request.get('/api/make')).text()).includes('Kept film'),'the list gives it away');pass('nothing shows before its day');
   fs.writeFileSync(meta,JSON.stringify({...was,owner:'family',show_after:day(0)}));await page.reload({waitUntil:'networkidle'});await page.waitForTimeout(500);await shot(page,'home-curtain');
   await page.getByRole('button',{name:'Raise the curtain'}).click();await page.waitForTimeout(1300);await shot(page,'home-opening');assert(await page.locator('#premiere video').evaluate(v=>v.currentTime>.3),'it plays');
   await page.locator('.pr-end').waitFor({state:'visible',timeout:6000});await page.getByRole('button',{name:'Watch it again'}).click();await page.waitForTimeout(600);assert(await page.locator('#premiere video').evaluate(v=>!v.paused&&v.currentTime<1.5));
   await page.evaluate(()=>{location.hash='#make'});await page.waitForTimeout(500);assert(await page.locator('#premiere video').evaluate(v=>v.paused||v.ended),'it stops when she leaves Home');
   await page.evaluate(()=>{location.hash='#home'});await page.waitForTimeout(300);await page.locator('#premiere').getByRole('button',{name:/curtain|again/}).first().click({timeout:3000}).catch(()=>{});await page.locator('#premiere video').evaluate(v=>v.play());await page.locator('.pr-end').waitFor({state:'visible',timeout:6000});
   await page.getByRole('button',{name:'Put it away'}).click();await page.reload({waitUntil:'networkidle'});await page.waitForTimeout(400);assert(await page.locator('#premiere').isHidden());await page.goto('/#make',{waitUntil:'networkidle'});await page.getByText('Kept film').first().waitFor();pass('curtain, film, again, away; still in Make');
   await context.close();const phone=await browser.newContext({baseURL:base,viewport:{width:384,height:832},isMobile:true,hasTouch:true,deviceScaleFactor:2}),p=await phone.newPage();await p.goto('/',{waitUntil:'networkidle'});await p.waitForTimeout(500);await shot(p,'home-phone');assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await p.getByRole('button',{name:'Raise the curtain'}).tap();await p.waitForTimeout(900);assert(await p.locator('#premiere video').evaluate(v=>v.currentTime>.2));pass('the premiere on a phone');await phone.close();
  }};
 let failed=0;
 for(const p of parts)try{await run[p]()}catch(e){failed++;console.log('FAIL '+p+': '+(e.stack||e.message).slice(0,900))}
 if(errors.length){failed++;console.log('FAIL page errors: '+[...new Set(errors)].join(' | '))}
 await browser.close();process.exit(failed?1:0);
})().catch(e=>{console.log('FAIL '+e.stack);process.exit(1)});
