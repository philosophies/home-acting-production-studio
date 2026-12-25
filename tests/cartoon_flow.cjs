// The cartoon page, step by step: faces and poses chosen for her, pictures used again, one character for another, what is
// still missing, the two ways to make it, and work for Dad's Laptop with its notice on every page.
//   node tests/cartoon_flow.cjs PORT BOX [SCREENSHOT_FOLDER]      with tests/cartoon_studio.py running
const {chromium}=require('./full/hands.cjs'),fs=require('fs'),path=require('path'),O='http://127.0.0.1:'+process.argv[2],box=process.argv[3],dir=process.argv[4];
const SCRIPT='INT. HALL - DAY\n\nMAYA\nYou told Mom I was not at practice.\n\nJONAH\n(shocked)\nI did not tell her anything at all, honest.\n\nMAYA\n(small smile)\nI know you did not say a word.\n\nJONAH\nOkay. Where were you then?\n\nINT. YARD - DAY\n\nMAYA\n(angry)\nI was at the audition for the summer play.\n\nJONAH\nDid you get it?';
(async()=>{
 const br=await chromium.launch({channel:'chrome',headless:true});let bad=0;const errs=[];
 const ok=(n,pass,info='')=>{if(!pass)bad++;console.log(pass?'PASS':'FAIL',n,pass?'':JSON.stringify(info).slice(0,900))};
 const p=await(await br.newContext({viewport:{width:1280,height:850}})).newPage();p.on('pageerror',e=>errs.push(e.message));p.setDefaultTimeout(12000);
 const until=async(f,s=12)=>{for(const e=Date.now()+s*1000;Date.now()<e;){const v=await f();if(v)return v;await p.waitForTimeout(150)}return null};
 const info=()=>p.evaluate(()=>fetch('/api/make/'+location.hash.split('/')[1]).then(r=>r.json())),snap=(n,full=true)=>dir&&p.screenshot({path:path.join(dir,n+'.png'),fullPage:full});
 const jobs=()=>p.evaluate(()=>fetch('/api/jobs').then(r=>r.json())),shot=n=>p.locator(`.sbshot[data-shot="${n}"]`),ask=t=>p.locator('dialog.vp-leave button',{hasText:t});
 const quiet=()=>until(async()=>{const j=await jobs();return !j.here.waiting.length&&!j.here.running.length},40),lap=(ac=true)=>fs.writeFileSync(path.join(box,'rog-queue/status.json'),JSON.stringify({time:new Date().toISOString(),state:'waiting-for-idle',on_ac:ac,note:''}));
 try{
  // 1. Import: a missing part is pointed at; a face and a pose for every line; hers win
  await p.goto(O+'/#make');await p.locator('[data-script="make"]').click();await p.locator('#scriptSource:enabled').waitFor();await p.locator('#scriptSource').fill(SCRIPT);await p.locator('#scriptRead').click();await p.locator('#scriptReview').waitFor();
  const rows=p.locator('#scriptLines .actrow'),face=n=>rows.nth(n).locator('select').nth(0).inputValue(),how=n=>rows.nth(n).locator('select').nth(1).inputValue(),pose=n=>rows.nth(n).locator('select').nth(2).inputValue();
  ok('every line has a face and a pose to choose',await rows.count()===6);ok('directions choose faces at once',await face(1)==='surprised'&&await face(2)==='happy'&&await how(2)==='1'&&await face(4)==='angry',[await face(1),await face(2),await how(2),await face(4)]);
  await rows.nth(3).locator('select').nth(0).selectOption('worried');await rows.nth(3).locator('select').nth(2).selectOption('neck');
  await p.locator('#scriptCast select').nth(0).selectOption('mom');await p.locator('#scriptCommit').click();
  ok('a skipped part is named, next to the button',/who plays JONAH/.test(await p.locator('#scriptNeed').innerText()));ok('and she is taken to it',await until(()=>p.evaluate(()=>document.activeElement===document.querySelectorAll('#scriptCast select')[1]),3));
  ok('the helper improves what the script didn’t say',await until(async()=>await face(0)==='surprised'),await face(0));ok('but not what she chose or the script says',await face(2)==='happy'&&await face(4)==='angry'&&await face(3)==='worried'&&await pose(3)==='neck');
  await p.locator('#scriptLines').scrollIntoViewIfNeeded();await snap('1-import',false);
  await p.locator('#scriptCast select').nth(1).selectOption('dad');await p.locator('#scriptCommit').click();await p.waitForURL(/#project\//);await p.locator('.sbshot').first().waitFor();
  let d=await info(),ls=d.shotlist.flatMap(s=>s.lines);const id=d.id;
  ok('they are saved with the lines',ls.length===6&&ls.every(l=>l.feel.length)&&ls[3].feel[0][1]==='worried'&&ls[3].pose==='neck'&&ls[4].feel[0][1]==='angry',ls.map(l=>[l.feel,l.pose]));
  // 2. order of the page, and the drawn version isn't locked for want of voices
  const tops=await p.evaluate(()=>['sbMake','sbVoicesBox','sbDrawnBox','sbAnimBox'].map(i=>document.getElementById(i).getBoundingClientRect().top));ok('voices and the drawn version come before the animated one',tops[0]<tops[1]&&tops[1]<tops[2]&&tops[2]<=tops[3],tops);
  ok('the list goes to what is missing',await (async()=>{await p.locator('#sbMake .goto',{hasText:'Shot 2: make its picture'}).click();return until(()=>p.evaluate(()=>document.activeElement?.dataset.sbmake==='1'),4)})());
  // 3. pictures: made once, used again, copied with the shot
  await shot(0).locator('.picbox [data-sbmake]').click();await until(async()=>(await info()).shotlist[0].pic==='ok',45);await quiet();d=await info();ok('the first picture is made',d.shotlist[0].pic==='ok',d.shotlist[0]);
  await shot(1).locator('[data-sbpics]').click();await shot(1).locator('[data-sbpu]').first().waitFor();await snap('2-pictures');await shot(1).locator('[data-sbpu]').first().click();
  ok('its picture is used in shot 2 as well',await until(async()=>(await info()).shotlist[1].pic==='ok'));d=await info();
  const art=n=>fs.readFileSync(path.join(box,'pipeline/animate',id,'art',n));ok('the same picture, under its own name',d.shotlist[0].image!==d.shotlist[1].image&&art(d.shotlist[0].image).equals(art(d.shotlist[1].image)));
  await p.locator('[data-sbcp="1"]').click();ok('copying a shot copies its picture',await until(async()=>{d=await info();return d.shotlist.length===3&&d.shotlist[2].pic==='ok'}),d.shotlist.map(s=>s.pic));
  await p.locator('#sbAdd').click();ok('a new shot starts with the last one’s picture',await until(async()=>{d=await info();return d.shotlist.length===4&&d.shotlist[3].pic==='ok'}),d.shotlist.map(s=>s.pic));
  // 4. skipped steps
  await shot(3).locator('[data-sbwx]').first().click();await p.waitForTimeout(100);await shot(3).locator('[data-sbwx]').first().click();
  ok('a skipped step is marked where it is',await until(async()=>/still needed/.test(await shot(3).locator('.lbl').first().innerText()),4));ok('and under the shot, as a button',await shot(3).locator('.warnbox .goto',{hasText:'Choose who’s in it'}).count()===1);
  await shot(3).scrollIntoViewIfNeeded();await snap('3-skipped',false);await shot(3).locator('.warnbox .goto').first().click();ok('which opens the characters',await until(()=>shot(3).locator('[data-sbwa]').count(),4));
  await p.locator('[data-sbdel="3"]').click();if(await ask('Delete shot').count())await ask('Delete shot').click();await until(async()=>(await info()).shotlist.length===3);
  // 5. one character for another
  await shot(2).locator('[data-sbws="2:1"]').click();await shot(2).locator('[data-sbwt="2:dad:performer"]').click();await ask('Only in shot 3').click();
  ok('only in this shot: the lines follow',await until(async()=>{d=await info();return d.shotlist[2].who.join()==='mom,performer'&&d.shotlist[2].lines[1].who==='PERFORMER'&&d.shotlist[0].who.join()==='mom,dad'}),d.shotlist.map(s=>[s.who,s.lines.map(l=>l.who)]));
  ok('and its picture is made again by itself',await until(async()=>{d=await info();return d.shotlist[2].pic==='ok'},45),d.shotlist[2].pic);ok('her own part is hers to record',d.mine.join()==='PERFORMER'&&d.chars.map(c=>c.name).sort().join()==='DAD,MOM',d.chars);
  await p.locator('[data-sbdel="2"]').click();await ask('Delete shot').click();await until(async()=>(await info()).shotlist.length===2);await p.waitForTimeout(500);
  await shot(0).locator('[data-sbws="0:1"]').click();await shot(0).locator('[data-sbwt="0:dad:performer"]').click();await snap('4-swap',false);await ask('In every shot').click();
  ok('in every shot: people, lines, voices and the part',await until(async()=>{d=await info();return d.shotlist.every(s=>s.who.join()==='mom,performer'&&s.lines.every(l=>l.who!=='DAD'))&&d.chars.map(c=>c.name).sort().join()==='MOM'&&d.roles.JONAH==='performer'}),[d.roles,d.chars]);
  ok('every picture follows',await until(async()=>(await info()).shotlist.every(s=>s.pic==='ok'),60));await quiet();
  await shot(1).locator('[data-sbwx="1:1"]').click();await ask('Choose who takes over').click();await shot(1).locator('[data-sbwt="1:performer:dad"]').click();await ask('Only in shot 2').click();ok('taking somebody out offers who takes over',await until(async()=>{d=await info();return d.shotlist[1].lines[1].who==='DAD'}));
  await until(async()=>(await info()).shotlist[1].pic==='ok',45);await quiet();await shot(1).locator('[data-sbwx="1:1"]').click();await ask('Take out, with the line').click();ok('or the lines go too',await until(async()=>{d=await info();return d.shotlist[1].who.join()==='mom'&&d.shotlist[1].lines.length===1}));
  // a board saved before this, where somebody was taken out and the lines stayed
  await p.evaluate(async()=>{const id=location.hash.split('/')[1],d=await fetch('/api/make/'+id).then(r=>r.json());const shots=d.shotlist;shots[0].who=['mom'];await fetch('/api/make/'+id+'/board',{method:'POST',body:JSON.stringify({shots,revision:d.revision})})});await p.reload();await shot(0).locator('[data-sbadd]').click();await shot(0).locator('[data-sbwa="0:dad"]').click();
  ok('old leftovers go to the person who comes in',await until(async()=>{d=await info();return d.shotlist[0].who.join()==='mom,dad'&&d.shotlist[0].lines.every(l=>l.who!=='PERFORMER')}),d.shotlist[0]);
  // 6. pasted and typed lines
  await p.locator('#sbWriteBox summary').click();await until(async()=>(await p.locator('#sbWrite').inputValue()).length>40);const was=await p.locator('#sbWrite').inputValue();await p.locator('#sbWrite').fill(was.trimEnd()+'\nMAYA (sad): I miss the old summer play so much.\n');await p.locator('#sbWriteSave').click();
  ok('a line added in the script box gets a face too',await until(async()=>{d=await info();const l=d.shotlist.at(-1).lines.at(-1);return /old summer/.test(l.text)&&l.feel[0]?.[1]==='sad'}),d.shotlist.at(-1).lines);
  await until(async()=>!/Now reading/.test(await p.locator('#sbActBox').innerText().catch(()=>'')));await p.waitForTimeout(600);
  await shot(1).locator('[data-sbla]').click();await p.keyboard.type('What a very strange day this is!');await p.waitForTimeout(2200);await p.locator('#pjStatus').click();await p.locator('#sbAct').click();ok('a typed line gets one when she asks',await until(async()=>{d=await info();return d.shotlist[1].lines.at(-1).feel.length}),d.shotlist[1].lines.at(-1));
  await until(async()=>!/Now reading/.test(await p.locator('#sbActBox').innerText().catch(()=>'')));await p.waitForTimeout(800);
  // 7. the drawn version asks for the voices itself, and Dad's Laptop is announced
  await quiet();await until(async()=>(await info()).shotlist.every(s=>s.pic==='ok')||(await p.locator('#sbPics').count()&&await p.locator('#sbPics').click().then(()=>0,()=>0)),60);await quiet();await p.reload();await p.locator('#sbDrawn').waitFor();
  ok('it can be pressed before there are voices, and says so',await until(()=>p.locator('#sbDrawn').isEnabled())&&/makes \d+ voice lines first/.test(await p.locator('#sbDrawnBox').innerText()),await p.locator('#sbDrawnBox').innerText());await p.locator('#sbMake').scrollIntoViewIfNeeded();await snap('5-make');
  lap();await p.locator('#sbDrawn').click();const note=p.locator('.vp-laptop');ok('a notice says it went to Dad’s Laptop',await until(async()=>/Sent to Dad’s Laptop/.test(await note.innerText())),await note.innerText());ok('it is on screen wherever she has scrolled',await p.evaluate(()=>{const r=document.querySelector('.vp-laptop').getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight}));await snap('6-notice',false);
  ok('no internal names in what she reads',!/story_\w/.test(await p.evaluate(()=>document.body.innerText)),(await p.evaluate(()=>document.body.innerText)).match(/.{0,40}story_\w+/g));
  let j=await jobs();ok('voices on Dad’s Laptop, the drawing waits for them',j.rog.waiting[0]?.kind==='animate_voices'&&j.here.waiting[0]?.kind==='animate_stage'&&j.here.waiting[0].held,j);ok('and the page says so',await until(async()=>/then this is drawn by itself/.test(await p.locator('#sbDrawnBox').innerText())),await p.locator('#sbDrawnBox').innerText());
  for(const u of ['/edit','/projects','/academy']){lap();await p.goto(O+u);ok('the notice is on '+u,await until(async()=>/Sent to Dad’s Laptop/.test(await note.innerText().catch(()=>'')),15))}
  lap();await note.locator('.vp-start').click();ok('Start it now starts it',await until(async()=>/is starting it/.test(await note.innerText()))&&(await jobs()).rog.run_now?.left===1,[await note.innerText(),(await jobs()).rog.run_now]);
  await note.locator('button',{hasText:'OK'}).click();await p.goto(O+'/#home');await p.waitForTimeout(1500);ok('once answered it stays away',!(await note.innerText()).trim());
  await p.setViewportSize({width:375,height:812});await p.evaluate(()=>fetch('/api/library/voice',{method:'POST',body:JSON.stringify({name:'space_captain',describe:'a brave captain'})}));lap(false);ok('unplugged: it says to plug it in, and that another goes first',await until(async()=>/once Dad’s Laptop is plugged in/.test(await note.innerText())&&/goes first/.test(await note.innerText()),40),await note.innerText());await snap('7-phone-notice',false);
  ok('it fits a phone',await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await note.locator('button',{hasText:'It can wait'}).click();
  // 8. clear all
  await p.setViewportSize({width:1280,height:850});await p.goto(O+'/#home');await p.reload();await p.locator('[data-clearall]').waitFor();const cook=()=>p.locator('#jobList .job:not(.runnow)').evaluateAll(a=>a.map(e=>[e.innerText.replace(/\s+/g,' '),e.querySelector('.dev')?.innerText]));
  await until(async()=>(await cook()).filter(x=>/^Waiting/.test(x[0])).length===3);const ck=(await cook()).filter(x=>/^(Waiting|Working|Ready)/.test(x[0]));
  ok('every job says which computer it is on',ck.length>3&&ck.every(x=>x[1]===(/^Waiting.*voice/i.test(x[0])&&!/Drawn cartoon/.test(x[0])?'Dad’s Laptop':'Family Desktop')),ck);await snap('8-cooking');await p.locator('[data-clearall]').click();
  ok('Clear all finished clears them, and only them',await until(async()=>{j=await jobs();return !j.here.done.length&&!j.rog.finished.length&&j.rog.waiting.length===2&&!await p.locator('[data-clearall]').count()}),j);ok('their records stay on the computer',fs.readdirSync(path.join(box,'studio-jobs/done')).length>4);
  await p.setViewportSize({width:375,height:812});await p.goto(O+'/#project/'+id);await p.reload();await p.locator('.sbshot').first().waitFor();ok('the cartoon page fits a phone',await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await snap('9-phone');
 }catch(e){ok('finished',false,e.message);await snap('error')}
 ok('no page errors',!errs.length,errs);await br.close();console.log(bad?bad+' FAILED':'ALL PASS');process.exit(bad?1:0)})();
