// A script as somebody wrote it (title page, cast list, names that aren't in the Library) through every place that takes one.
//   node tests/script_walk.cjs PORT BOX [SCREENSHOT_FOLDER]      with tests/cartoon_studio.py running
const {chromium}=require('./full/hands.cjs'),fs=require('fs'),path=require('path'),O='http://127.0.0.1:'+process.argv[2],dir=process.argv[4];
const F=path.join(__dirname,'sample_script.txt'),S=fs.readFileSync(F,'utf8');
(async()=>{
 const br=await chromium.launch({channel:'chrome',headless:true});let bad=0;const errs=[];
 const ok=(n,pass,info='')=>{if(!pass)bad++;console.log(pass?'PASS':'FAIL',n,pass?'':JSON.stringify(info).slice(0,900))};
 const p=await(await br.newContext({viewport:{width:1280,height:850}})).newPage();p.on('pageerror',e=>errs.push(e.message));p.setDefaultTimeout(15000);
 const until=async(f,s=12)=>{for(const e=Date.now()+s*1000;Date.now()<e;){const v=await f();if(v)return v;await p.waitForTimeout(150)}return null};
 const info=id=>p.evaluate(i=>fetch('/api/make/'+i).then(r=>r.json()),id),shot=n=>dir&&p.screenshot({path:path.join(dir,n+'.png')});
 const said=d=>d.shotlist.flatMap(s=>s.lines.map(l=>l.who.toLowerCase()+': '+l.text)),place='A small lost-property office. One lamp. No windows.';
 const check=(n,d)=>{const l=said(d);ok(n+': 18 lines, right people, right place',l.length===18&&l[0].startsWith('dad: It flew')&&l[17].startsWith('mom: That’s weather')&&d.shotlist.every(s=>s.draw===place),[l,d.shotlist.map(s=>s.draw)])};
 const status=()=>p.locator('#sbWriteSays').textContent(),save=async()=>{await p.locator('#sbWriteSave').click();return until(async()=>{const t=await status();return !/^(|Reading.*|Saving…)$/.test(t)&&t})};
 const part=n=>p.locator(`#sbWriteCast select[data-part="${n}"]`),fresh=async t=>{await p.goto(O+'/#make');await p.locator('#newProj').waitFor();await p.reload();await p.locator('#newProj').click();const g=p.locator('dialog[open]');await g.locator('input').fill(t);await g.locator('button').filter({hasNotText:/cancel/i}).first().click();await p.waitForURL(/#project\//);await p.locator('#sbSaveBar').waitFor();return p.url().split('#project/')[1]};
 try{
  // 1. Cartoon from script, from a file
  await p.goto(O+'/#make');await p.locator('[data-script="make"]').click();await p.locator('#scriptFile:enabled').waitFor();await p.locator('#scriptFile').setInputFiles(F);await p.locator('#scriptReview').waitFor();
  const labels=await p.locator('#scriptCast label').allInnerTexts();
  ok('upload: only GREG and DENNIS need someone',labels.length===2&&/^GREG/.test(labels[0])&&/^DENNIS/.test(labels[1]),labels);ok('upload: their descriptions help her choose',/holding a broken umbrella/.test(labels[0]),labels);
  ok('upload: the title comes from the script',await p.locator('#scriptTitle').inputValue()==='The Umbrella Desk');
  await p.locator('#scriptCast select').nth(0).selectOption('dad');await p.locator('#scriptCast select').nth(1).selectOption('mom');await p.locator('#scriptCast').scrollIntoViewIfNeeded();await shot('1-import');
  await p.locator('#scriptCommit').click();await p.waitForURL(/#project\//);let id=p.url().split('#project/')[1],d=await info(id);check('upload',d);
  // its script box shows her names and title page, and saving again changes nothing
  await p.locator('#sbWriteBox summary').click();await p.locator('#sbWrite').waitFor();const mine=await p.locator('#sbWrite').inputValue();
  ok('the script keeps its title page and names',mine.startsWith('Title: The Umbrella')&&/\nGREG: I lost it/.test(mine)&&!/\nDAD/.test(mine),mine.slice(0,700));
  const ids=JSON.stringify(d.shotlist.map(s=>[s.id,s.lines.map(l=>l.id)]));
  await p.locator('#sbWrite').fill(mine.replace('I lost it on Tuesday.','I lost it on Monday.'));let r=await save();d=await info(id);
  ok('one changed line saves, and every shot stays',/^Saved/.test(r)&&said(d).includes('dad: I lost it on Monday.')&&JSON.stringify(d.shotlist.map(s=>s.id))===JSON.stringify(JSON.parse(ids).map(x=>x[0])),r);
  // somebody else plays GREG
  const other='performer';
  await part('GREG').selectOption(other);r=await save();d=await info(id);
  ok('GREG can be played by somebody else',/^Saved/.test(r)&&said(d)[0].startsWith(other+':')&&d.shotlist.every(s=>!s.who.includes('dad')),[r,d.shotlist.map(s=>s.who)]);
  await part('GREG').selectOption('mom');ok('two parts can’t share one character',/different character/.test(await save()),await status());
  await p.locator('#sbWriteReset').click();ok('Undo puts the parts back',await part('GREG').inputValue()===other);
  // 2. pasted into the script box of a new cartoon, after the "Shot 1" that is there
  id=await fresh('Toaster');await p.locator('#sbWriteBox summary').click();await p.locator('#sbWrite').fill('Shot 1\n'+S);r=await save();
  ok('paste: asks who plays each name',/GREG, DENNIS/.test(r)&&await part('GREG').count()===1,r);await p.locator('#sbWriteCast').scrollIntoViewIfNeeded();await shot('2-paste');
  await part('GREG').selectOption('dad');await part('DENNIS').selectOption('mom');r=await save();ok('paste: saves',/^Saved/.test(r),r);check('paste',await info(id));
  await p.reload();await p.locator('#sbWriteBox summary').click();await until(async()=>(await p.locator('#sbWrite').inputValue()).length>50);
  ok('paste: still there after a reload',/^Title: The Umbrella[^]*\nDENNIS \(sighs\): Oh, dear/.test(await p.locator('#sbWrite').inputValue())&&await part('DENNIS').inputValue()==='mom');
  // 3. only the scene, over everything in the box
  id=await fresh('Scene only');await p.locator('#sbWriteBox summary').click();await p.locator('#sbWrite').fill(S.slice(S.indexOf('SCENE START')));await save();await part('GREG').selectOption('dad');await part('DENNIS').selectOption('mom');r=await save();
  ok('only the scene saves too',/^Saved/.test(r)&&said(await info(id)).length===18,r);
  // 4. Shots with names on their own line and action between
  id=await fresh('Own shots');await p.locator('#sbWriteBox summary').click();await p.locator('#sbWrite').fill('Title: Two\n\nShot 1\n(GREG waves.)\nGREG\nHi.\nDAD\nHello.\n\nShot 2\nGREG (sad): Bye.');await save();await part('GREG').selectOption('mom');r=await save();d=await info(id);
  ok('her own shots with a new name',/^Saved/.test(r)&&said(d).join('|')==='mom: Hi.|dad: Hello.|mom: Bye.'&&d.shotlist.length===2,[r,said(d)]);
  // a slip that was fixed doesn't stay in the list or block saving
  const was=await p.locator('#sbWrite').inputValue();await p.locator('#sbWrite').fill(was+'GREGG: Oops.\n');r=await save();ok('a slip is asked about',/GREGG/.test(r)&&await part('GREGG').count()===1,r);
  await p.locator('#sbWrite').fill(was+'GREG: Oops.\n');r=await save();ok('fixing it saves, and the slip is gone',/^Saved/.test(r)&&!await part('GREGG').count()&&!('GREGG' in (await info(id)).roles),r);
  // 5. Act: rehearsing it
  await p.goto(O+'/#scenes');await p.reload();await p.locator('[data-script="scenes"]').click();await p.locator('#scriptSource').fill(S);await p.locator('#scriptRead').click();await p.locator('#scriptReview').waitFor();
  const o=await p.locator('#scriptCast option').allInnerTexts();ok('Act: the parts are GREG and DENNIS',o.join()==='Choose…,GREG,DENNIS',o);
  await p.locator('#scriptCast select').selectOption('GREG');await p.locator('#scriptCommit').click();await p.waitForURL(/#scene\//);ok('Act: it opens, with its title',await until(async()=>await p.locator('#title').inputValue()==='The Umbrella Desk'));
  // on a phone
  await p.setViewportSize({width:375,height:812});await p.goto(O+'/#project/'+id);await p.reload();await p.locator('#sbWriteBox summary').click();await part('GREG').scrollIntoViewIfNeeded();
  ok('fits a phone',await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await shot('3-phone');
 }catch(e){ok('finished',false,e.message)}
 ok('no page errors',!errs.length,errs);await br.close();console.log(bad?bad+' FAILED':'ALL PASS');process.exit(bad?1:0)})();
