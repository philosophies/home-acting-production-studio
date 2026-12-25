// One journey at a time, started by tests/full/journeys.py: PORT BOX PART [SCREENSHOT_FOLDER]
const {chromium}=require('./hands.cjs'),fs=require('fs'),path=require('path'),[,,port,box,part,dir]=process.argv,O='http://127.0.0.1:'+port;
const SCRIPT=['Title: The Lost Key','Characters:','* MIA (14): A careful girl.','* BEN (15): Her brother.','','INT. HALL - DAY','','Mia hides a key under the mat.','','MIA','Did you move the mat?','','BEN','(nervous)','No. I would never touch it.','','MIA','Then who did?','','EXT. GARDEN - DAY','','Mia buries the key.','','INT. ROOF - NIGHT','','BEN','I saw where you put it.','','MIA','(angry)','You promised me!'].join('\n');
(async()=>{
 const br=await chromium.launch({channel:'chrome',headless:true}),errs=[];let bad=0;
 const ok=(n,pass,info='')=>{if(!pass)bad++;console.log(pass?'PASS':'FAIL',n,pass?'':(typeof info==='string'?info:JSON.stringify(info)??'').slice(0,900))};
 const ctx=await br.newContext({viewport:{width:1280,height:850}}),p=await ctx.newPage();p.on('pageerror',e=>errs.push(e.message));p.setDefaultTimeout(12000);
 const until=async(f,s=15)=>{for(const e=Date.now()+s*1000;Date.now()<e;){let v;try{v=await f()}catch{}if(v)return v;await p.waitForTimeout(200)}return null};
 const get=u=>p.evaluate(u=>fetch(u).then(r=>r.json()),u),post=(u,b)=>p.evaluate(([u,b])=>fetch(u,{method:'POST',body:JSON.stringify(b)}).then(async r=>({ok:r.ok,...await r.json()})),[u,b]);
 const info=id=>get('/api/make/'+(id||p.url().split('#project/')[1])),snap=async(n,full=true)=>{if(dir){fs.mkdirSync(dir,{recursive:true});await p.screenshot({path:path.join(dir,part+'-'+n+'.png'),fullPage:full})}};
 const shot=n=>p.locator(`.sbshot[data-shot="${n}"]`),ask=t=>p.locator('dialog.vp-leave button',{hasText:t}),laptop=on=>{const f=path.join(box,'laptop-on');on?fs.writeFileSync(f,''):fs.existsSync(f)&&fs.unlinkSync(f)};
 const text=s=>p.locator(s).innerText(),people=async()=>(await get('/api/library')).characters,who=async k=>(await people()).find(c=>c.key===k);
 const wavSays=f=>{const b=fs.readFileSync(f).toString('latin1'),m=/<<(.*?)\|(.*?)>>/.exec(b);return m?{voice:m[1],text:m[2]}:null};
 const cartoon=async(title,shots)=>{const n=await post('/api/make/new',{title}),d=await get('/api/make/'+n.id),r=await post(`/api/make/${n.id}/board`,{shots,revision:d.revision});if(!r.ok)throw Error(r.error);return n.id};
 const line=(who,text,more={})=>({who,text,note:'',pose:'',feel:[],...more}),scene=(who,lines,bg='hall')=>({who,where:'bg',bg,framing:'full',lines});
 const open=async(id)=>{await p.goto(O+'/#project/'+id);await p.locator('.sbshot').first().waitFor()};
 const importScript=async(parts={})=>{await p.goto(O+'/#make');await p.locator('[data-script="make"]').click();await p.locator('#scriptSource:enabled').waitFor();await p.locator('#scriptSource').fill(SCRIPT);await p.locator('#scriptRead').click();await p.locator('#scriptReview').waitFor();
   const sel=p.locator('#scriptCast select');await sel.nth(0).selectOption(parts.MIA||'mom');await sel.nth(1).selectOption(parts.BEN||'dad')};
 const T={
 // A brand-new character, from "picture only" to acting in a drawn cartoon, and every wrong turn on the way.
 async cast(){
  await importScript({MIA:'dad',BEN:'the_man'});
  ok('the parts list says who is a picture only',/The Man · picture only/.test(await text('#scriptCast')));ok('and what that means, before the cartoon exists',/picture/i.test(await text('#scriptReview'))&&/drawn version|act/i.test(await p.evaluate(()=>document.getElementById('scriptReview').innerText)));
  await snap('1-import',false);await p.locator('#scriptCommit').click();await p.waitForURL(/#project\//);await p.locator('.sbshot').first().waitFor();const id=p.url().split('#project/')[1];
  ok('the first shot with them says so, with a way out',await shot(0).locator('[data-teach="the_man"]').count()===1,await shot(0).innerText());ok('once, not in every shot',await p.locator('#sbShots [data-teach]').count()===1);
  ok('a character who acts has poses, one who does not has none yet',await shot(0).locator('[data-sbpose]').count()===2&&/hasn’t learned|picture only/i.test(await shot(0).innerText()));
  ok('the drawn version is blocked for that one reason',(await info()).drawn.why.every(w=>/The Man is a picture only|make its picture/.test(w)),(await info()).drawn.why);ok('and its box has the button that solves it',await p.locator('#sbDrawnBox [data-teach="the_man"]').count()===1);
  await snap('2-picture-only');await p.locator('#sbDrawnBox [data-teach="the_man"]').click();
  ok('it says they are learning',await until(async()=>/is learning to act/.test(await text('#sbDrawnBox'))),await text('#sbDrawnBox'));ok('they can still be in cartoons meanwhile',!!(await who('the_man')));
  ok('the page says when they are drawn, without a reload',await until(async()=>/The Man is drawn/.test(await text('#sbDrawnBox')),40),await text('#sbDrawnBox'));
  await p.locator('#sbDrawnBox [data-openchar]').click();await p.locator('[data-tkeep="the_man"]').waitFor();ok('the button leads to their drawings, open',await p.locator('.talkers img').count()>3);await snap('3-check');
  await p.locator('[data-tkeep="the_man"]').click();ok('after Looks right they act',await until(async()=>(await who('the_man')).can_act));const c=await who('the_man');ok('same name and voice as before',c.name==='The Man'&&!!c.speaks,c);
  await open(id);ok('now every line has a face and a pose to choose',await until(async()=>await p.locator('[data-sbpose]').count()===5&&await p.locator('[data-sbfeel]').count()===5),await p.locator('[data-sbpose]').count());
  ok('no warning is left',await until(async()=>await p.locator('.sb [data-teach],#sbDrawnBox [data-teach]').count()===0)&&(await info()).drawn.why.every(w=>/^Shot \d: make its picture first\.$/.test(w)),[await p.locator('[data-teach]').evaluateAll(a=>a.map(b=>b.outerHTML)),(await info()).drawn.why]);
  const m=await shot(0).locator('[data-sbpose]').nth(1);const v=await m.locator('option').nth(1).getAttribute('value');await m.selectOption(v);ok('a pose for them is saved',await until(async()=>(await info()).shotlist[0].lines[1].pose===v));
  await p.reload();await p.locator('.sbshot').first().waitFor();ok('and is there after a reload',await shot(0).locator('[data-sbpose]').nth(1).inputValue()===v);
  ok('the quiet shot kept what happens in it',/buries the key/.test(await shot(1).innerText()),await shot(1).innerText());
  await importScript({MIA:'mom',BEN:'dad'});await p.locator('[aria-label^="Pose: Did you move"]').selectOption('crossed').catch(()=>{});const mineFeel=p.locator('[aria-label^="Face: Did you move"]');await mineFeel.selectOption('angry');await p.locator('#scriptCommit').click();await p.waitForURL(u=>/#project\//.test(u.href)&&!u.href.endsWith(id));
  ok('sent in before the helper had read it: its faces still come',await until(async()=>(await info()).shotlist.flatMap(s=>s.lines).filter(l=>l.feel?.[0]?.[1]==='surprised').length>=1,25),(await info()).shotlist.flatMap(s=>s.lines).map(l=>l.feel));ok('and the one she chose herself stays',(await info()).shotlist[0].lines[0].feel[0][1]==='angry');await open(id);
  await p.locator('#sbPics').click();ok('with the pictures made, the drawn version can be made',await until(async()=>await p.locator('#sbDrawn').isEnabled(),75),(await info()).drawn.why);await snap('3b-ready');
  // teaching that goes wrong
  await post('/api/library/character-edit',{key:'robot',look:'a robot, fail please'});await open(await cartoon('Robots',[scene(['robot','mom'],[line('robot','Beep.'),line('mom','Hello.')])]));
  ok('a character with no voice says that it has none',/voice/i.test(await text('#sbShots')+await text('#sbVoicesBox')));await p.locator('[data-teach="robot"]').first().click();
  ok('a failed drawing says so and offers another try',await until(async()=>/couldn’t be drawn/.test(await text('#sbShots'))&&await p.locator('[data-teachagain="robot"]').count(),40),await text('#sbShots'));await snap('4-failed');
  ok('they are still usable as a picture',(await who('robot')).state==='ready'||(await who('robot')).ready===true,await who('robot'));
 },
 // Whose voice is it? Defaults, other voices for one cartoon, and new ones that arrive while the page is open.
 async voices(){
  const id=await cartoon('Voices',[scene(['dad','the_man'],[line('dad','I would like a new toaster.'),line('the_man','That is a classic event.')]),scene(['mom','performer'],[line('mom','Dinner!'),line('performer','Coming.')],'roof')]);await open(id);
  const desc=async()=>Object.fromEntries((await info(id)).chars.map(c=>[c.name,c.desc]));let d=await desc();ok('a saved voice with the character’s name is used without asking',d.DAD==='@dad'&&d.THE_MAN==='@the_man',d);ok('Mom has her description, and I record my own',d.MOM&&!d.MOM.startsWith('@')&&!d.PERFORMER,d);
  ok('everybody who speaks has a voice menu',await until(async()=>await p.locator('[data-charvoice]').count()===4),await p.locator('[data-charvoice]').count());
  await p.locator('#sbListen').click();const file=n=>path.join(box,'pipeline/animate',id,'lines',String(n).padStart(3,'0')+'.wav');
  ok('the voices come home and show by themselves',await until(async()=>await shot(0).locator('audio').count()===2&&await shot(1).locator('audio').count()===1,60),(await info(id)).shotlist.map(s=>s.lines.map(l=>l.audio)));
  ok('each line has its own words in its own voice',wavSays(file(1))?.voice==='@dad'&&/toaster/.test(wavSays(file(1)).text)&&wavSays(file(2))?.voice==='@the_man'&&/classic/.test(wavSays(file(2)).text),[wavSays(file(1)),wavSays(file(2))]);await snap('1-voices');
  // another saved voice for this cartoon only
  const offered=await p.locator('[data-charvoice="THE_MAN"] option').evaluateAll(a=>a.map(o=>o.value));ok('every saved voice is on offer',offered.includes('@captain')&&offered.includes('@dad'),offered);await p.locator('[data-charvoice="THE_MAN"]').selectOption('@captain');await ask('Use this voice').click();
  ok('one character gets another voice in this cartoon',await until(async()=>(await desc()).THE_MAN==='@captain'),await desc());ok('only their lines have to be made again',!fs.existsSync(file(2))&&fs.existsSync(file(1)));
  await p.waitForTimeout(500);await p.locator('#sbListen').click();ok('and are, in the new voice',await until(()=>fs.existsSync(file(2))&&wavSays(file(2)).voice==='@captain',60),fs.existsSync(file(2))&&wavSays(file(2)));
  const other=await cartoon('Voices again',[scene(['the_man'],[line('the_man','Another day.')])]);ok('other cartoons keep the usual one',(await info(other)).chars[0].desc==='@the_man',(await info(other)).chars);
  // a new voice arrives while the page is open
  await p.waitForTimeout(500);await post('/api/library/voice',{name:'space_queen',describe:'a grand voice'});await until(async()=>(await get('/api/library')).choices?.length||JSON.stringify(await get('/api/library')).includes('space_queen'),40);
  await p.goto(O+'/#library');ok('its three choices show',await until(()=>p.locator('audio[src*="space_queen_1"]').count(),20));
  await open(id);await p.evaluate(()=>{window.__same=1});const pick=await post('/api/library/voice-pick',{name:'space_queen',k:1});
  const menu=()=>p.locator('[data-charvoice="MOM"] option').allInnerTexts();ok('a voice picked elsewhere joins the open menu',await until(async()=>(await menu()).some(t=>/space queen/i.test(t)),30),[pick,await menu()]);ok('without reloading the page',await p.evaluate(()=>window.__same===1));
  await p.locator('[data-charvoice="MOM"]').selectOption('@space_queen');await ask('Use this voice').click();ok('and it can be used at once',await until(async()=>(await desc()).MOM==='@space_queen'),await desc());
  // the usual voice, set in the Library
  const r=await post('/api/library/character-voice',{key:'mom',bank:'space_queen'});ok('a usual voice can be chosen for anybody',r.ok,r);const next=await cartoon('Later',[scene(['mom'],[line('mom','Hello.')])]);ok('and the next cartoon starts with it',(await info(next)).chars[0].desc==='@space_queen',(await info(next)).chars);
  await p.goto(O+'/#library');await until(()=>p.locator('[data-uvoice]').count());ok('every character card in the Library has it',await p.evaluate(async()=>{const l=await fetch('/api/library').then(r=>r.json());return document.querySelectorAll('[data-uvoice]').length>=l.characters.length-1}),await p.locator('[data-uvoice]').count());
  // new places arrive on an open board
  await open(id);await p.evaluate(()=>{window.__same=2});await post('/api/library/background',{name:'moon_base',look:'a quiet moon base',for:'cartoon'});
  ok('a new place joins the open board',await until(async()=>/moon base/i.test(await shot(0).locator('.tiles.where').innerText())||/moon/.test(await p.locator('.tiles.where').first().innerHTML()),45),await shot(0).locator('.tiles.where').innerText());ok('again without a reload',await p.evaluate(()=>window.__same===2));
  // a saved voice is changed after a cartoon was made with it
  await open(id);const cn=(await info(id)).chars.map(c=>c.outdated);ok('no cartoon voice is called outdated for no reason',cn.every(x=>!x),cn);
  await post('/api/library/voice',{name:'dad',describe:'a livelier voice'});await until(async()=>(await get('/api/library')).voice_choices.some(v=>v.name==='dad'),40);const vb=path.join(box,'pipeline/animate',id,'voices/DAD.wav'),old=wavSays(vb).voice;await post('/api/library/voice-pick',{name:'dad',k:2});
  ok('the open cartoon says that Dad’s saved voice was changed',await until(async()=>/Dad.s saved voice was changed/.test(await text('#sbVoicesNow')),40),await text('#sbVoicesNow'));await snap('4-changed');
  await p.locator('[data-newvoice="DAD"]').click();ok('his old lines are put aside',await until(()=>!fs.existsSync(file(1))));await p.waitForTimeout(600);await p.locator('#sbListen').click();
  ok('and made again in the new one',await until(()=>fs.existsSync(file(1))&&wavSays(vb).voice==='dad2',60),[old,fs.existsSync(vb)&&wavSays(vb)]);ok('then nothing is outdated',await until(async()=>!/was changed/.test(await text('#sbVoicesNow'))),await text('#sbVoicesNow'));
  // typing is never interrupted by something arriving
  const t=shot(0).locator('textarea.lt').first();await t.click();await p.keyboard.press('End');await p.keyboard.type(' Please');await post('/api/library/background',{name:'dark_cave',look:'a dark cave',for:'cartoon'});for(const c of ' and thank you very much indeed')await p.keyboard.type(c,{delay:380});
  ok('a line being typed survives an arrival',await t.inputValue()==='I would like a new toaster. Please and thank you very much indeed',await t.inputValue());
 },
 // Lose shots, get them back, cut them, join them, and change things while something is being made.
 async shots(){
  await p.goto(O+'/#make');await p.locator('[data-script="make"]').click();await p.locator('#scriptSource:enabled').waitFor();await p.locator('#scriptSource').fill(SCRIPT);await p.locator('#scriptKeep').click();
  ok('a pasted script can be kept',await until(async()=>/Saved/.test(await text('#scriptKept'))),await text('#scriptKept'));ok('and is in Scenes',(await get('/api/scenes')).some(s=>/Lost Key/.test(s.title)),await get('/api/scenes'));await p.locator('#scriptClose').click();
  await importScript();ok('the review tells what happens and names the quiet shot',/What happens: Mia hides a key/.test(await text('#scriptLines'))&&/quiet shot/.test(await text('#scriptStatus')),await text('#scriptStatus'));await p.locator('#scriptCommit').click();await p.waitForURL(/#project\//);await p.locator('.sbshot').first().waitFor();
  const words=async()=>(await info()).shotlist.map(s=>s.lines.map(l=>l.text.split(' ')[0])),first=JSON.stringify(await words());ok('three shots, one of them quiet',(await words()).map(x=>x.length).join()==='3,0,2',await words());
  await shot(1).locator('[data-sbact]').click();ok('what happens becomes how they move',await until(async()=>/buries the key/.test((await info()).shotlist[1].prompt)));
  const del=async n=>{const k=(await info()).shotlist.length;await p.locator(`[data-sbdel="${n}"]`).click();await p.waitForTimeout(200);if(await ask('Delete shot').count())await ask('Delete shot').click();await until(async()=>(await info()).shotlist.length===k-1)};
  await del(2);await p.locator('#sbUndo').click();ok('undo brings a deleted shot back',await until(async()=>JSON.stringify(await words())===first),await words());await del(2);await del(1);await p.reload();await p.locator('.sbshot').first().waitFor();
  await p.locator('#sbArrange').click();await p.locator('#arBack').waitFor();ok('the script knows which lines are missing',await p.locator('[data-back]').count()===3&&/I saw where/.test(await text('#arMissing'))&&/quiet shot.*buries the key/i.test(await text('#arMissing')),await text('#arMissing'));await snap('1-missing',false);await p.locator('#arBack').click();
  ok('and brings them back where they belong',await until(async()=>JSON.stringify(await words())===first),await words());ok('in their place',/ROOF/i.test((await info()).shotlist.at(-1).draw),(await info()).shotlist.at(-1));
  await shot(0).locator('[data-sbcut="0:2"]').click();ok('a shot is cut between two lines',await until(async()=>(await words()).slice(0,2).map(x=>x.length).join()==='2,1'),await words());ok('what happens stays with the first part',/hides a key/.test((await info()).shotlist[0].action)&&!(await info()).shotlist[1].action);
  await p.locator('[data-sbjoin="0"]').click();ok('and joined again',await until(async()=>(await words())[0].length===3),await words());
  await p.locator('#sbArrange').click();await until(async()=>!/Reading/.test(await text('#arMissing')));await p.locator('#arSize').selectOption('1');await p.locator('#arGo').click();ok('one line a shot',await until(async()=>{const w=await words();return w.length===6&&w.map(x=>x.length).join()==='1,1,1,0,1,1'}),await words());
  await p.locator('#sbUndo').click();ok('undone in one step',await until(async()=>(await words())[0].length===3),await words());
  // everything removed, then made again from the script
  while((await info()).shotlist.length)await del(0);await p.locator('#sbArrange').click();await until(()=>p.locator('#arBack').count());await p.locator('#arSize').selectOption('0');await p.locator('#arGo').click();ok('an empty cartoon is rebuilt from its script',await until(async()=>JSON.stringify(await words())===first),await words());ok('who plays whom is remembered',(await info()).shotlist[0].who.join()==='mom,dad',(await info()).shotlist[0].who);
  // changes while the voices are being made
  await p.waitForTimeout(800);await p.locator('#sbListen').click();await until(async()=>(await get('/api/jobs')).rog.running.length,15);const l=shot(0).locator('textarea.lt').nth(1);await l.fill('No. Not me.');await p.locator('#pjStatus').click();await until(async()=>(await info()).shotlist[0].lines[1].text==='No. Not me.');
  ok('voices that still fit are kept after a change',await until(async()=>{const x=(await info()).shotlist.flatMap(s=>s.lines).map(l=>!!l.audio);return x.filter(Boolean).length===4&&!x[1]},40),(await info()).shotlist.flatMap(s=>s.lines).map(l=>[l.text,!!l.audio]));
  ok('nothing is listed as failed',!(await get('/api/jobs')).rog.failed.length,(await get('/api/jobs')).rog.failed);const id=p.url().split('#project/')[1],dirL=path.join(box,'pipeline/animate',id,'lines');
  ok('each kept voice says its own line',(await info()).shotlist.flatMap(s=>s.lines).every(l=>!l.audio||wavSays(path.join(dirL,String(l.n).padStart(3,'0')+'.wav')).text===l.text));
  ok('only the changed one is left to make',await until(async()=>/1 line has no voice yet/.test(await text('#sbVoicesNow'))),await text('#sbVoicesNow'));await snap('2-kept');
  // the drawn film, its place in the list, and Studio Edit
  const d=path.join(box,'pipeline/animate',id,'work/stage');fs.mkdirSync(d,{recursive:true});require('child_process').execFileSync('ffmpeg',['-v','error','-y','-f','lavfi','-i','testsrc2=s=180x320:r=10','-t','1','-pix_fmt','yuv420p',path.join(d,'film.mp4')]);
  await p.locator('#sbListen').click();await until(async()=>(await info()).with_audio===5,40);fs.utimesSync(path.join(d,'film.mp4'),Date.now()/1000+5,Date.now()/1000+5);fs.writeFileSync(path.join(d,'film.json'),JSON.stringify({revision:(await info()).revision}));
  const mine=(await get('/api/make')).find(x=>x.id===id);ok('the list knows a drawn film',!!mine.film,mine);ok('Studio Edit offers it',(await get('/api/editor')).assets.some(a=>a.make===id&&/drawn version/.test(a.title)),(await get('/api/editor')).assets);
  await p.reload();ok('with a link beside the film',await until(async()=>(await p.locator('#sbDrawnBox a',{hasText:'Studio Edit'}).getAttribute('href')||'').endsWith('film.mp4')),await text('#sbDrawnBox'));
  // the saved script starts a cartoon later on
  await p.goto(O+'/#make');await p.locator('[data-script="make"]').click();await p.locator('#scriptSource:enabled').waitFor();await until(()=>p.locator('#scriptSaved option',{hasText:'Lost Key'}).count());await p.locator('#scriptSaved').selectOption({label:'The Lost Key'});ok('the kept script opens again, word for word',await until(async()=>/buries the key/.test(await p.locator('#scriptSource').inputValue())&&await p.locator('#scriptCast select').count()===2));
 },
 // Several things at once: a line and a bar for each, in every page's own bar, that move and agree with the queue.
 async jobs(){
  const id=await cartoon('Busy',[scene(['dad','mom'],[line('dad','One.'),line('mom','Two.')]),scene(['dad'],[line('dad','Three.')],'roof')]);laptop(false);await p.goto(O+'/#home');
  for(const [n,l] of [['moon','a moon'],['cave','a cave'],['lake','a lake']])await post('/api/library/background',{name:n,look:l,for:'cartoon'});await post('/api/library/voice',{name:'bird',describe:'a small voice'});const x=await get('/api/make/'+id);await post(`/api/make/${id}/run`,{what:'voices',revision:x.revision});
  const rows=()=>p.evaluate(()=>[...document.querySelectorAll('.vp-job-now [data-job]')].map(d=>({id:d.dataset.job,on:d.classList.contains('vp-on'),text:d.innerText.replace(/\s+/g,' '),bar:parseFloat(d.querySelector('[role=progressbar]')?.getAttribute('aria-valuenow')??d.querySelector('progress')?.value??NaN),bars:d.querySelectorAll('[role=progressbar],progress').length})));
  const queue=async()=>{const j=await get('/api/jobs');return [...j.here.running,...j.rog.running,...j.here.waiting,...j.rog.waiting].map(r=>r.id)};
  for(const u of ['/edit','/projects','/academy']){await p.goto(O+u);if(u==='/edit'){const b=p.locator('.vp-jobs [data-more]');ok('/edit on a laptop: one job and a button for the rest, so the picture keeps its room',await until(async()=>/Show \d+ more/.test(await b.innerText())&&(await rows()).length===1,20)&&await until(()=>p.evaluate(()=>document.querySelector('.vp-jobs').getBoundingClientRect().height<100),5),await p.evaluate(()=>[document.body.className,document.querySelector('#status')?.innerText,document.querySelector('.vp-jobs')?.innerText]));await b.click()}const r=await until(async()=>{const a=await rows();return a.length>=3&&a.some(x=>x.on)&&a.some(x=>!x.on)&&a},20);const q=await queue();ok(u+': one line for each thing, running and waiting',!!r&&new Set(r.map(x=>x.id)).size===r.length&&r.filter(x=>q.includes(x.id)).length>=Math.min(q.length,4)-1,[r,q]);ok(u+': what runs has a bar, what waits says when',!!r&&r.filter(x=>x.on).every(x=>x.bars===1)&&r.filter(x=>!x.on).every(x=>/wait|next|after|start|in line|once|when/i.test(x.text)),r);await snap(u.slice(1),false)}
  await p.goto(O+'/#home');await p.waitForTimeout(1200);ok('Activity shows each with its own bar too',/moon|cave|lake/i.test(await p.evaluate(()=>document.body.innerText)));await snap('home');
  const times=await p.evaluate(()=>[...Array(700).keys()].map(n=>window.vpTime({usual_s:n+60},'waiting')).filter(t=>/ 0 s|NaN/.test(t)));ok('no odd times like “4 min 0 s”',!times.length,times.slice(0,4));
  laptop(true);await p.goto(O+'/projects');const seen={};let back=null;const end=Date.now()+110000;while(Date.now()<end){for(const r of await rows())if(r.on&&!Number.isNaN(r.bar)){if(seen[r.id]!=null&&r.bar<seen[r.id]-3)back=[r,seen[r.id]];seen[r.id]=r.bar}if(!(await queue()).length)break;await p.waitForTimeout(700)}
  ok('bars only move forward',!back,back);ok('more than one was followed',Object.keys(seen).length>=3,seen);ok('everything finished',await until(async()=>!(await queue()).length,30),await queue());
  ok('and the lines go away',await until(async()=>!(await rows()).length,20),await rows());await p.reload();ok('and stay away',await until(async()=>!(await rows()).length,8));
  ok('nothing failed on the way',!(await get('/api/jobs')).here.failed.length&&!(await get('/api/jobs')).rog.failed.length,(await get('/api/jobs')).here.failed.map(f=>f.error));
  // the laptop is away
  laptop(false);await post('/api/library/voice',{name:'bear',describe:'a big voice'});await until(async()=>(await rows()).length,15);ok('waiting for Dad’s Laptop is said in so many words',/Dad’s Laptop/.test(await text('.vp-job-now')),await text('.vp-job-now'));
 },
 // Every kind of character in every step: what is refused must say why and how to get past it.
 async table(){
  await p.goto(O+'/#home');const cast=(await people()).filter(c=>c.state==='ready'||c.ready).map(c=>c.key),bank=['','@captain','@dad'];ok('all kinds are here',['performer','mom','dad','the_man','robot'].every(k=>cast.includes(k)),cast);
  const FIX=/record your|picture only|choose|describe|make its|add |no voice|place/i;const odd=[],lost=[];let n=0;
  for(const k of ['performer','mom','the_man','robot'])for(const v of bank)for(const where of ['bg','draw','']){
   const other=k==='dad'?'mom':'dad',id=await cartoon('T'+n++,[{who:[k,other],where,bg:where==='bg'?'hall':'',draw:where==='draw'?'a hill':'',framing:n%2?'bust':'full',lines:[line(k,'Hello there my friend.',{feel:[[0,'happy',2]]}),line(other,'Hi.')]}]);
   if(v){const d=await info(id),r=await post(`/api/make/${id}/charvoice`,{char:k.toUpperCase(),bank:v.slice(1),revision:d.revision});if(!r.ok)odd.push([k,v,where,'voice refused: '+r.error])}
   const d=await info(id),me=d.shotlist[0].lines[0],desc=(d.chars.find(c=>c.name===k.toUpperCase())||{}).desc;if(v&&desc!==v)lost.push([k,v,desc]);if(v&&me.mine)lost.push([k,v,'still to be recorded']);if(!v&&!desc&&!me.mine)lost.push([k,'has no voice and nobody is asked to record it']);
   if(me.feel[0]?.[1]!=='happy')lost.push([k,'the feeling was not kept']);
   for(const w of d.drawn.why)if(!FIX.test(w))odd.push([k,v,where,w]);if(!d.drawn.why.length&&(k==='the_man'||k==='robot'||!where))odd.push([k,v,where,'nothing said, though it cannot be drawn']);
   const run=await post(`/api/make/${id}/run`,{what:'drawn',revision:(await info(id)).revision});if(run.ok!==!d.drawn.why.length)odd.push([k,v,where,'the page and the studio disagree',run,d.drawn.why]);if(run.ok)for(const s of ['here','rog'])for(const j of (await get('/api/jobs'))[s].waiting)await post('/api/jobs/action',{action:'cancel',id:j.id,where:s});
   const cp=await post(`/api/make/${id}/copy`,{title:'Copy',revision:(await info(id)).revision});if(!cp.ok)odd.push([k,'copy refused',cp.error]);else{const c=await info(cp.id);if(JSON.stringify(c.chars.map(x=>[x.name,x.desc]))!==JSON.stringify(d.chars.map(x=>[x.name,x.desc])))lost.push([k,v,'the copy has other voices'])}}
  ok(`${n} mixes of character, voice and place: every refusal has a way out`,!odd.length,odd.slice(0,6));ok('and what was chosen is kept',!lost.length,lost.slice(0,6));
 },
 // Every page: a control that can't be used must have its reason in sight.
 async reasons(){
  const id=await cartoon('Empty',[]),id2=await cartoon('Halfway',[scene(['the_man','dad'],[line('the_man','Hello.'),line('dad','')]),{who:[],where:'',lines:[]}]);await post('/api/scenes',{title:'A scene',text:'MIA: Hi.\nBEN: Hello.'});
  const blocked=()=>p.evaluate(()=>{const seen=e=>{const r=e.getBoundingClientRect();return r.width>1&&r.height>1&&getComputedStyle(e).visibility!=='hidden'&&!e.closest('[hidden],[inert]')};
   return [...document.querySelectorAll('button:disabled,select:disabled,input:disabled,textarea:disabled')].filter(seen).filter(e=>{
    if(e.title||e.getAttribute('aria-describedby')||/^(undo|redo)$/.test(e.id))return false;const home=e.closest('.sbshot,.card,.row,fieldset,form,dialog,section,details')||document.body;
    const near=[...home.querySelectorAll('.note,.warnbox,.todo,[role=status],.offnote,.empty,p'),...(e.closest('#actionBar')?document.querySelectorAll('#status'):[])].filter(seen).map(x=>x.innerText).join(' ');
    return !/first|choose|pick|add|need|when|until|before|once|wait|sav|select|no .* yet|nothing|open|unavailable|while|at least|reading|checking|loading/i.test(near)}).map(e=>`${e.tagName.toLowerCase()}#${e.id} “${(e.innerText||e.getAttribute('aria-label')||e.placeholder||'').trim().slice(0,40)}”`)});
  const silent=[];for(const size of [[1280,850],[375,812]]){await p.setViewportSize({width:size[0],height:size[1]});
   for(const u of ['/#home','/#scenes','/#scene/new','/#takes','/#make','/#project/'+id,'/#project/'+id2,'/#library','/#activity','/projects','/edit','/academy']){await p.goto(O+'/blank-'+Math.random()).catch(()=>{});await p.goto(O+u);await p.waitForTimeout(1300);
    await p.evaluate(()=>{for(const d of document.querySelectorAll('details'))d.open=true});await p.waitForTimeout(250);for(const b of await blocked())silent.push([size[0],u.replace(/story_\w+/,'…'),b]);
    const wide=await p.evaluate(()=>document.documentElement.scrollWidth-innerWidth);if(wide>2)silent.push([size[0],u,`the page is ${wide} px too wide`]);
    const names=await p.evaluate(()=>(document.body.innerText.match(/\b(?:undefined|NaN|\[object Object\]|story_[0-9a-f]{6,}|ROG|Ryzen)\b/g)||[]));if(names.length)silent.push([size[0],u,'odd words: '+[...new Set(names)]])}}
  ok('no control is blocked without a reason in sight',!silent.length,[...new Set(silent.map(s=>s.join(' ')))].join('\n     '));
  await p.setViewportSize({width:1280,height:850});await p.goto(O+'/#project/'+id2);await p.locator('.sbshot').first().waitFor();const todo=p.locator('#sbMake .goto');ok('what is still to do is a list of buttons',await todo.count()>=2,await text('#sbMake'));
  for(let i=0;i<Math.min(4,await todo.count());i++){const t=await todo.nth(i).innerText();await todo.nth(i).click();ok(`“${t}” goes somewhere useful`,await until(()=>p.evaluate(()=>{const a=document.activeElement,r=a?.getBoundingClientRect();return a&&a!==document.body&&!!a.closest('.sbshot')&&r.top>=-5&&r.top<innerHeight}),4))}
 }};
 try{await p.goto(O+'/#home');await T[part]()}catch(e){bad++;console.log('FAIL',part,'stopped:',e.stack?.split('\n').slice(0,4).join(' | '))}
 ok('no script errors',!errs.length,errs);await snap('end').catch(()=>{});await br.close();process.exit(bad?1:0);
})();
