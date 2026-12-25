// The drawn version, on the real page: pose, framing, make it, watch it, move a shot, make it again. See drawn_studio.py.
const {chromium}=require('./full/hands.cjs'),O='http://127.0.0.1:'+process.argv[2],dir=process.argv[3];
(async()=>{
 const br=await chromium.launch({channel:'chrome',headless:true});let bad=0;const errs=[];
 const ok=(n,pass,info='')=>{if(!pass)bad++;console.log(pass?'PASS':'FAIL',n,pass?'':JSON.stringify(info))};
 const c=await br.newContext({viewport:{width:384,height:780},hasTouch:true,isMobile:true}),p=await c.newPage();p.on('pageerror',e=>errs.push(e.message));
 const info=()=>p.evaluate(()=>fetch('/api/make/attic').then(r=>r.json())),box=p.locator('#sbDrawnBox'),go=p.locator('#sbDrawn');
 const saved=()=>p.waitForFunction(()=>document.getElementById('sbSaved').textContent==='Saved',null,{timeout:15000});
 const film=async()=>{const t=Date.now();for(;;){const d=await info(),j=await p.evaluate(()=>fetch('/api/jobs').then(r=>r.json()));
   if(j.here.failed.length)throw Error(JSON.stringify(j.here.failed[0]));if(d.drawn.current)return Math.round((Date.now()-t)/1000);if(Date.now()-t>540000)throw Error('too slow');await p.waitForTimeout(1500)}};
 try{
  await p.goto(O+'/#project/attic');await p.locator('[data-shot="1"]').waitFor();
  ok('the drawn version is offered, ready to make',await go.isEnabled()&&/About \d+ minutes?/.test(await box.innerText()),await box.innerText());
  ok('the overnight version still asks for its pictures',await p.locator('#sbGo').isDisabled());
  const poses=await p.locator('[data-sbpose="0:0"] option').allInnerTexts();ok('Performer has her drawn poses',poses.includes('Ta-da!')&&poses[0]==='Natural pose',poses);
  const before=(await info()).shotlist.map(s=>s.id);
  await p.locator('[data-sbpose="0:0"]').selectOption('tada');await p.waitForTimeout(700);await saved();
  await p.locator('[data-sbpose="0:1"]').selectOption('quotes');await p.waitForTimeout(700);await saved();
  await p.locator('[data-sbfr="1"]').selectOption('bust');await p.waitForTimeout(700);await saved();
  let d=await info();ok('poses and framing are saved, IDs unchanged',d.shotlist[0].lines[0].pose==='tada'&&d.shotlist[0].lines[1].pose==='quotes'&&d.shotlist[1].framing==='bust'&&String(d.shotlist.map(s=>s.id))===String(before),d.shotlist);
  ok('page does not scroll sideways',await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await go.scrollIntoViewIfNeeded();if(dir)await p.screenshot({path:dir+'/ready.png'});
  await go.tap();await p.locator('#sbMake',{hasText:'drawn version is being made'}).waitFor({timeout:15000});if(dir)await p.screenshot({path:dir+'/making.png'});
  ok('says it is being made, without mentioning the ROG',!/ROG/.test(await p.locator('#sbMake').innerText()));
  console.log('made in',await film(),'s');
  await box.locator('video').waitFor({timeout:20000});
  const v=box.locator('video');await v.evaluate(x=>{x.muted=true;return x.play()});await p.waitForTimeout(1500);
  ok('the film plays on the page',await v.evaluate(x=>x.currentTime>.5&&x.videoWidth===1080&&x.videoHeight===1920));
  ok('it is shown as up to date',/Your drawn cartoon/.test(await box.innerText()));
  await v.scrollIntoViewIfNeeded();if(dir)await p.screenshot({path:dir+'/done.png'});
  await p.locator('[data-sbup1="1"]').tap();await p.waitForTimeout(700);await saved();
  d=await info();ok('moving a shot keeps its ID and its voices',String(d.shotlist.map(s=>s.id))===String([...before].reverse())&&d.with_audio===4,d.shotlist);
  ok('the film is now marked as earlier',/earlier version/i.test(await box.innerText()),await box.innerText());
  await go.tap();const again=await film();console.log('made again in',again,'s');ok('moved shots are not drawn again',again<40,again);
  ok('no page errors',!errs.length,errs)
 }catch(e){ok('walk finished',false,e.message.slice(0,900))}
 await br.close();console.log(bad?bad+' FAILED':'ALL PASS');process.exit(bad?1:0)
})();
