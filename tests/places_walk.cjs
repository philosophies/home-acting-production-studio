// Many places: a few in the shot, all of them one press away, found by typing, renamed, starred, put away, deleted with a warning.
//   node tests/places_walk.cjs PORT BOX [SCREENSHOT_FOLDER]      with tests/cartoon_studio.py running
const {chromium}=require('./full/hands.cjs'),fs=require('fs'),path=require('path'),O='http://127.0.0.1:'+process.argv[2],box=process.argv[3],dir=process.argv[4];
(async()=>{
 const br=await chromium.launch({channel:'chrome',headless:true});let bad=0;const errs=[];
 const ok=(n,pass,info='')=>{if(!pass)bad++;console.log(pass?'PASS':'FAIL',n,pass?'':JSON.stringify(info).slice(0,700))};
 const p=await(await br.newContext({viewport:{width:1280,height:850}})).newPage();p.on('pageerror',e=>errs.push(e.message));p.setDefaultTimeout(12000);
 const until=async(f,s=10)=>{for(const e=Date.now()+s*1000;Date.now()<e;){const v=await f();if(v)return v;await p.waitForTimeout(150)}return null},snap=n=>dir&&p.screenshot({path:path.join(dir,n+'.png')});
 const bgs=path.join(box,'pipeline/cast/backgrounds'),pic=fs.readFileSync(path.join(box,'pipeline/cast/family/mom/bust.png'));fs.mkdirSync(bgs,{recursive:true});
 const add=(k,look,day)=>{fs.writeFileSync(path.join(bgs,k+'.png'),pic);fs.writeFileSync(path.join(bgs,k+'.json'),JSON.stringify({look,seed:7,by:'performer',made:`2026-12-${day}T10:00:00`}))};
 for(let n=1;n<=6;n++)add('room_'+n,'a plain room number '+n,'0'+n);
 const api=u=>p.evaluate(u=>fetch(u).then(r=>r.json()),u),info=()=>api('/api/make/'+p.url().split('#project/')[1]);
 const place=async k=>(await api('/api/library')).backgrounds.find(b=>b.name===k),card=k=>p.locator(`[data-place="cartoon:${k}"]`),names=()=>p.locator('#libCartoonBgs [data-place]:visible').evaluateAll(a=>a.map(x=>x.dataset.place.slice(8)));
 const tiles=n=>p.locator(`.sbshot[data-shot="${n}"] .tiles.where [data-sbbg]`).evaluateAll(a=>a.map(x=>x.dataset.sbbg.split(':')[1]));
 try{
  await p.goto(O+'/#make');await p.locator('#newProj').click();await p.locator('dialog[open] input').fill('Many places');await p.locator('dialog[open] button',{hasText:'Start cartoon'}).click();await p.waitForURL(/#project\//);const id=p.url().split('#project/')[1];
  await p.locator('#sbAdd').click();await p.locator('.sbshot .tiles.where').waitFor();ok('with a few places, all are in the shot',(await tiles(0)).length===6&&!await p.locator('[data-sball]').count(),await tiles(0));
  await until(async()=>(await info()).shotlist.length===1);
  for(let n=7;n<=39;n++)add('room_'+n,'a plain room number '+n,'08');add('animated_front_of_house','a wooden porch with red railings','01');
  await p.reload();await p.locator('[data-sball="0"]').waitFor();ok('with 40, six and a way to all of them',(await tiles(0)).length===6&&/All 40 places/.test(await p.locator('[data-sball="0"]').innerText()),await tiles(0));await snap('1-shot');
  await p.locator('[data-sball="0"]').click();await p.locator('#sbPlaceFind').fill('red porch');
  const seen=()=>p.locator('.places [data-sbbg]:visible').evaluateAll(a=>a.map(x=>x.dataset.sbbg.slice(2)));ok('finds one by what it looks like',await until(async()=>(await seen()).join()==='animated_front_of_house'),await seen());await snap('2-find');
  await p.locator('#sbPlaceFind').fill('volcano');ok('says when nothing matches',await p.locator('.places .none').isVisible());await p.locator('#sbPlaceFind').fill('porch');
  await p.locator('.places [data-sbbg]:visible').click();ok('picking it closes the list and saves',await until(async()=>{const d=await info();return d.shotlist[0].bg==='animated_front_of_house'})&&!await p.locator('.places').count());
  ok('it is now one of the tiles in the shot',(await tiles(0)).includes('animated_front_of_house')&&(await tiles(0)).length===6,await tiles(0));
  await until(async()=>(await p.locator('#sbSaved').textContent())==='Saved');
  // the Library
  await p.locator('.sbshot a[data-manage]').first().click();await p.waitForURL(/#library/);await card('room_7').waitFor();ok('the link lands on the places',await until(()=>p.evaluate(()=>{const r=document.querySelector('#libPlaces').getBoundingClientRect();return r.top>=0&&r.top<innerHeight}),4));await snap('3-library');
  await p.locator('#bgFind').fill('porch');ok('search in the Library',(await names()).join()==='animated_front_of_house',await names());ok('it says where it is used',/Many places, shot 1/.test(await card('animated_front_of_house').innerText()));
  await card('animated_front_of_house').locator('[data-prename]').click();await p.locator('dialog[open] input').fill('Front porch');await p.locator('dialog[open] button',{hasText:'Save'}).click();ok('renamed',await until(async()=>/Front porch/.test(await card('animated_front_of_house').innerText())));
  await p.locator('#bgFind').fill('');await card('room_3').locator('[data-pstar]').click();ok('starred, and first in the list',await until(async()=>(await names())[0]==='room_3'),(await names()).slice(0,3));
  await card('room_7').locator('[data-paway]').click();ok('put away: off the list',await until(async()=>!(await names()).includes('room_7')&&/1 put away/.test(await p.locator('#bgCount').innerText())));
  await p.locator('#bgShow').selectOption('away');ok('and found under Put away',(await names()).join()==='room_7',await names());await p.locator('#bgShow').selectOption('star');ok('Favorites',(await names()).join()==='room_3');await p.locator('#bgShow').selectOption('unused');ok('Not used yet',!(await names()).includes('animated_front_of_house')&&(await names()).length===38,(await names()).length);
  await p.locator('#bgShow').selectOption('all');await p.locator('#bgSort').selectOption('used');ok('Most used first',(await names())[0]==='animated_front_of_house');await p.locator('#bgSort').selectOption('new');
  const del=async k=>{await card(k).locator('summary').click();await card(k).locator('[data-bdel]').click()};
  await del('animated_front_of_house');const dlg=p.locator('dialog[open]');ok('deleting one that is used warns',/1 shot in 1 cartoon uses it/.test(await dlg.innerText()),await dlg.innerText());await snap('4-delete');await dlg.locator('button',{hasText:'Put it away instead'}).click();
  ok('and can put it away instead',await until(async()=>(await place('animated_front_of_house'))?.away));await del('room_9');await dlg.locator('button',{hasText:'Delete background'}).click();ok('an unused one is simply deleted',await until(async()=>!await place('room_9')));
  // back in the shot
  await p.goto(O+'/#project/'+id);await p.locator('[data-sball="0"]').waitFor();await until(async()=>(await tiles(0))[0]==='room_3');const t=await tiles(0);ok('the shot keeps its place, by its new name, with the favorite first',t[0]==='room_3'&&t.includes('animated_front_of_house')&&!t.includes('room_7')&&/Front porch/.test(await p.locator('.tiles.where .on').innerText()),t);
  await p.setViewportSize({width:375,height:812});await p.locator('[data-sball="0"]').click();await p.locator('.places').scrollIntoViewIfNeeded();ok('the list fits a phone',await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await snap('5-phone');
  await p.goto(O+'/#library');await card('room_3').waitFor();await p.locator('#libPlaces').scrollIntoViewIfNeeded();ok('the Library fits a phone',await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await p.locator('#libPlaces').evaluate(e=>e.scrollIntoView());await snap('6-phone-library');
 }catch(e){ok('finished',false,e.message);await snap('error')}
 ok('no page errors',!errs.length,errs);await br.close();console.log(bad?bad+' FAILED':'ALL PASS');process.exit(bad?1:0)})();
