// A cartoon from nothing on the real page: script, places, the helper while a picture is being made, new pictures, reusing a
// place, saving, notices on every page. See cartoon_studio.py (stand-in painter and helper).
const {chromium}=require('./full/hands.cjs'),fs=require('fs'),path=require('path'),O='http://127.0.0.1:'+process.argv[2],box=process.argv[3],dir=process.argv[4];
(async()=>{
 const br=await chromium.launch({channel:'chrome',headless:true});let bad=0;const errs=[];
 const ok=(n,pass,info='')=>{if(!pass)bad++;console.log(pass?'PASS':'FAIL',n,pass?'':JSON.stringify(info))};
 const c=await br.newContext({viewport:{width:1280,height:850}}),p=await c.newPage();p.on('pageerror',e=>errs.push(e.message));
 const api=u=>p.evaluate(u=>fetch(u).then(r=>r.json()),u),until=async(f,s=30)=>{for(const e=Date.now()+s*1000;Date.now()<e;){const v=await f();if(v)return v;await p.waitForTimeout(250)}return null};
 const shotPic=async(name)=>{if(dir)await p.screenshot({path:path.join(dir,name+'.png'),fullPage:true})};
 let id;const info=()=>api('/api/make/'+id),cooking=()=>p.locator('.vp-job-now'),news=()=>p.locator('.vp-job-news');
 const names=async where=>{const t=await p.evaluate(()=>document.body.innerText);ok('no computer code names on '+where,!/\bROG\b|\bRyzen\b|\bE15\b/.test(t),t.match(/.{40}(ROG|Ryzen|E15).{40}/)?.[0])};
 try{
  await p.goto(O+'/#make');await p.locator('#newProj').click();
  const dlg=p.locator('dialog[open]');if(await until(()=>dlg.count(),2)){const f=dlg.locator('input');if(await f.count())await f.fill('Snow day');await dlg.locator('button').filter({hasNotText:/cancel/i}).first().click()}
  await p.waitForURL(/#project\//);id=p.url().split('#project/')[1];await p.locator('#sbSaveBar').waitFor();
  ok('a new cartoon can be started',!!id);
  // the script
  await p.locator('#sbWriteBox summary').click();
  await p.locator('#sbWrite').fill('Shot 1\nDAD: hello there\nZORG: beep');await p.locator('#sbWriteSave').click();
  ok('an unknown name is explained',await until(async()=>/ZORG/.test(await p.locator('#sbWriteSays').textContent()),5),await p.locator('#sbWriteSays').textContent());
  await p.locator('#sbWrite').fill('Shot 1\nDAD: It snowed all night.\nMOM (excited): No school today!\n\nShot 2\nDAD (scared): Who built that snowman?');await p.locator('#sbWriteSave').click();
  ok('the script saves',await until(async()=>/^Saved/.test(await p.locator('#sbWriteSays').textContent()),10),await p.locator('#sbWriteSays').textContent());
  let d=await info();ok('two shots, three lines, right people',d.shotlist.length===2&&d.shotlist[0].lines.length===2&&d.shotlist[0].who.join()==='dad,mom'&&d.shotlist[1].lines[0].note==='scared',d.shotlist);
  const ids=d.shotlist.map(s=>s.id),lineIds=d.shotlist.flatMap(s=>s.lines.map(l=>l.id));await shotPic('script');
  // a described place, painted, while the helper thinks about the other shot
  const tile=i=>p.locator(`.sbshot[data-shot="${i}"] .tiles [data-sbbg]`);
  for(const i of [0,1]){await p.locator(`[data-sbwhere="${i}:draw"]`).click();await p.locator(`#sbDraw${i}`).waitFor()}
  await p.locator('#sbDraw0').fill('snowy garden with a fence');await p.locator('#sbDraw1').fill('dark porch at night');
  await p.locator('#sbSave').click();await until(async()=>(await info()).shotlist[1].draw,8);
  await p.locator('[data-sbmake="0"]').click();await until(async()=>(await info()).shotlist[0].pic==='making',10);
  await p.locator('[data-helpfor]',{has:p.locator('[data-h=go]')}).nth(1).locator('[data-h=go]').click();
  const thinking=()=>p.locator('#sbShots .thinking').nth(1).textContent();
  ok('the helper shows time while a picture is being made',await until(async()=>/Thinking… \d+ s.*usually/.test(await thinking()),4),await thinking());
  ok('progress with a time is on the page',await until(async()=>/Working on .*so far/s.test(await cooking().innerText()),12),await cooking().innerText());await shotPic('working');
  ok('the helper’s answer arrives and is saved',await until(async()=>(await info()).shotlist[1].draw==='Rewritten dark porch at night',30),(await info()).shotlist[1]);
  ok('and is in the box',await p.locator('#sbDraw1').inputValue()==='Rewritten dark porch at night');
  ok('picture 1 is ready',await until(async()=>(await info()).shotlist[0].pic==='ok',40),(await info()).shotlist[0]);
  ok('a notice says so',await until(async()=>/Ready: /.test(await news().innerText()),35),await news().innerText());
  d=await info();const place1=d.shotlist[0].place,lib=await api('/api/library');ok('its room is saved as a background',/snowy_garden/.test(place1)&&lib.backgrounds.some(b=>b.name===place1),[place1,lib.backgrounds.map(b=>b.name)]);
  // changing words offers a new picture at once; so does wanting another one
  const src=()=>p.locator('.sbshot[data-shot="0"] .sbpic img').getAttribute('src');const first=await src();
  await p.locator('.sbshot[data-shot="0"] [data-again]').click();
  ok('a different picture from the same words',await until(async()=>{const s=(await info()).shotlist[0];return s.pic==='ok'&&s.place!==place1},40),(await info()).shotlist[0]);
  ok('the page shows the new one',await until(async()=>await src()!==first,20),await src());
  await p.locator('#sbDraw0').fill('sunny beach with palm trees');
  ok('new words: out of date, without leaving the box',await until(()=>p.locator('.sbshot[data-shot="0"] .picbox [data-sbmake]').count(),12),await p.locator('.sbshot[data-shot="0"]').innerText());
  await until(()=>p.locator('#sbPics:enabled').count(),10);ok('one button makes all that are missing',/2 pictures/.test(await p.locator('#sbPics').innerText()),await p.locator('#sbPics').innerText());
  await p.locator('#sbPics').click();
  ok('both are made from the new words',await until(async()=>(await info()).shotlist.every(s=>s.pic==='ok'),60),(await info()).shotlist);
  d=await info();ok('the beach is the beach',/sunny_beach/.test(d.shotlist[0].place),d.shotlist[0]);
  // reuse a place
  ok('Where offers the new place without reloading',await until(()=>tile(1).filter({hasText:/sunny beach/i}).count(),15),await tile(1).allInnerTexts());
  await tile(1).filter({hasText:/sunny beach/i}).first().click();await until(()=>p.locator('.sbshot[data-shot="1"] .picbox [data-sbmake]').count(),8);await until(async()=>(await info()).shotlist[1].bg,8);
  await p.locator('.sbshot[data-shot="1"] .picbox [data-sbmake]').click();ok('shot 2 uses the beach',await until(async()=>{const s=(await info()).shotlist[1];return s.pic==='ok'&&/sunny_beach/.test(s.bg)},30),(await info()).shotlist[1]);
  // edit the script again: ids stay
  await p.locator('#sbWriteBox').evaluate(x=>{x.open=true});await p.waitForTimeout(200);await p.locator('#sbWrite').fill((await p.locator('#sbWrite').inputValue()).replace('Who built that snowman?','Who built that sandcastle?'));await p.locator('#sbWriteSave').click();
  ok('the changed line saves',await until(async()=>(await info()).shotlist[1].lines[0].text==='Who built that sandcastle?',10));
  d=await info();ok('shots and unchanged lines keep their ids',String(d.shotlist.map(s=>s.id))===String(ids)&&String(d.shotlist[0].lines.map(l=>l.id))===String(lineIds.slice(0,2))&&d.shotlist.every(s=>s.pic==='ok'),d.shotlist);
  await shotPic('board');await names('the storyboard');
  // saving
  await p.locator('#sbSave').click();ok('Save now answers',await until(async()=>/Saved/.test(await p.locator('#sbSavedTop').textContent()),5));
  await p.locator('#sbToProject').click();await p.locator('#pdPick').selectOption('');await p.locator('#pdName').fill('Winter film');await p.locator('#pdSave').click();
  ok('saved to a new project',await until(async()=>(await api('/api/productions')).productions.some(x=>x.title==='Winter film'),8),await p.locator('#pdSays').textContent());
  await p.locator('#sbSavedTop a').click();await p.waitForURL(/projects/);ok('the project lists the cartoon',await until(async()=>/Snow day/.test(await p.evaluate(()=>document.body.innerText)),10));await names('Projects');
  await p.goto(O+'/#project/'+id);await p.locator('#sbSaveAs').click();await p.locator('dialog[open] input').fill('Snow day two');await p.locator('dialog[open] button',{hasText:'Save'}).click();
  ok('save as a new storyboard opens the copy',await until(async()=>!p.url().endsWith(id)&&await p.locator('#pjTitle').inputValue()==='Snow day two',10),p.url());
  // library and What's Cooking
  await p.goto(O+'/#library');await p.locator('#libPicList .card').first().waitFor();const cards=await p.locator('#libPicList').innerText();ok('shot pictures name their background',/Background: .*sunny beach/i.test(cards),cards);
  ok('backgrounds say where they are used',/Used in .*Snow day, shot 1/s.test(await p.locator('#libCartoonBgs').innerText()),await p.locator('#libCartoonBgs').innerText());await shotPic('library');await names('the Library');
  await p.goto(O+'/#home');await p.locator('#jobList a',{hasText:'Keep going'}).first().waitFor({timeout:15000});await shotPic('home');await names('Home');
  ok('a finished picture links to its cartoon',(await p.locator('#jobList a',{hasText:'Keep going'}).first().getAttribute('href')).includes('#project/'+id));
  // voices on the other computer: progress and why it waits, on another page
  await p.goto(O+'/#project/'+id);await until(()=>p.locator('#sbListen:enabled').count(),15);await p.locator('#sbListen').click();
  ok('waiting work says why',await until(async()=>/Waiting: .*needs Dad’s Laptop/s.test(await cooking().innerText()),12),await cooking().innerText());
  await p.goto(O+'/academy');ok('also in Learn',await until(async()=>/Waiting: /.test(await cooking().innerText()),12));await shotPic('academy');await names('Learn');
  await p.goto(O+'/edit');ok('also in Edit',await until(async()=>/Waiting: /.test(await cooking().innerText()),12));await names('Edit');
  // no words
  await p.goto(O+'/#make');await p.locator('#newProj').click();if(await until(()=>dlg.count(),2)){const f=dlg.locator('input');if(await f.count())await f.fill('Silent');await dlg.locator('button').filter({hasNotText:/cancel/i}).first().click()}
  await p.waitForURL(u=>/#project\//.test(u.href)&&!u.href.endsWith(id));await p.locator('#sbAdd').click();await p.locator('.sbshot').first().waitFor();
  ok('a cartoon with no words says so, with the way to fix it',await until(()=>p.locator('#sbWriteGo').count(),8),await p.locator('#sbMake').innerText());ok('voices can’t be made for it',!await p.locator('#sbListen').count());
  await p.locator('#sbWriteGo').click();ok('that opens the script',await p.locator('#sbWrite').isVisible());
  // phone
  await p.setViewportSize({width:384,height:780});await p.goto(O+'/#project/'+id);await p.locator('.sbshot').first().waitFor();await p.waitForTimeout(800);ok('no sideways scroll on a phone',await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),await p.evaluate(()=>document.documentElement.scrollWidth));await shotPic('phone');
  ok('no page errors',!errs.length,errs)
 }catch(e){ok('walk finished',false,e.message.slice(0,900));await shotPic('stopped').catch(()=>{})}
 await br.close();console.log(bad?bad+' FAILED':'ALL PASS');process.exit(bad?1:0)
})();
