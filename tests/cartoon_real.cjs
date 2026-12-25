// A finished cartoon from nothing with nothing faked: describe helper, painter, voices, drawn film and animated film, then
// found again. cartoon_studio.py with VP_REAL=1, a running ComfyUI, and a stand-in for the heavy-jobs computer (README.md).
const {chromium}=require('playwright'),path=require('path'),fs=require('fs'),O='http://127.0.0.1:'+process.argv[2],dir=process.argv[3];
(async()=>{
 const br=await chromium.launch({channel:'chrome',headless:true});let bad=0;const errs=[];
 const ok=(n,pass,info='')=>{if(!pass)bad++;console.log(new Date().toLocaleTimeString(),pass?'PASS':'FAIL',n,pass?'':JSON.stringify(info))};
 const p=await (await br.newContext({viewport:{width:1280,height:850}})).newPage();p.on('pageerror',e=>errs.push(e.message));
 const api=u=>p.evaluate(u=>fetch(u).then(r=>r.json()),u),snap=n=>p.screenshot({path:path.join(dir,n+'.png'),fullPage:true});
 let id;const info=()=>api('/api/make/'+id);
 const until=async(f,s)=>{for(const e=Date.now()+s*1000;Date.now()<e;){const v=await f().catch(()=>0);if(v)return v;const j=await api('/api/jobs').catch(()=>null);const f1=[...(j?.here?.failed||[]),...(j?.rog?.failed||[])][0];if(f1)throw Error('job failed: '+JSON.stringify(f1).slice(0,500));await p.waitForTimeout(2000)}return null};
 const time=async(n,f,s)=>{const t=Date.now(),v=await f(s);ok(n+` (${Math.round((Date.now()-t)/1000)} s)`,v);return v};
 const bar=()=>p.locator('.vp-job-now').innerText().catch(()=>'');
 try{
  const drawing=path.join(dir,'drawing.png');
  if(fs.existsSync(drawing)){      // her own drawing, cut out of its paper: the outline has to be the one that was put in
   await p.goto(O+'/#library');await p.locator('#newChar summary').click();await p.locator('#ncName').fill('Buddy');await p.locator('#ncLook').fill('a friendly man in a sweater');await p.locator('#ncFile').setInputFiles(drawing);
   const mine=path.join(dir,'box/pipeline/cast/mine'),cut=()=>fs.existsSync(mine)&&fs.readdirSync(mine).map(k=>path.join(mine,k,'cutout.png')).find(f=>fs.existsSync(f));
   const f=await time('her drawing is cut out',s=>until(async()=>cut(),s),420);await p.waitForTimeout(1500);
   const same=+require('child_process').execFileSync(process.env.VP_TTS_PY||'C:\\HomeActingStudio\\tts\\venv\\Scripts\\python.exe',['-c',`import sys,numpy as np
from PIL import Image
m=[]
for f in sys.argv[1:]:
    a=Image.open(f).convert('RGBA').getchannel('A').point(lambda v:255*(v>127));a=a.crop(a.getbbox());m.append(np.array(a.resize((300,600)))>127)
print((m[0]&m[1]).sum()/(m[0]|m[1]).sum())`,f,path.join(dir,'outline.png')],{encoding:'utf8'});ok('and keeps its outline',same>.93,same);console.log('   outline the same for',Math.round(same*100)+'%');
  }
  await p.goto(O+'/#make');await p.locator('#newProj').click();await p.locator('dialog[open] input').fill('First snow');await p.locator('dialog[open] button',{hasText:'Start cartoon'}).click();
  await p.waitForURL(/#project\//);id=p.url().split('#project/')[1];
  await p.locator('#sbWriteBox summary').click();await p.locator('#sbWrite').fill('Shot 1\nDAD (excited): Look, it snowed all night!\nMOM: Then nobody is going anywhere.');await p.locator('#sbWriteSave').click();
  ok('script saved',await until(async()=>(await info()).lines===2,20));
  await p.locator('[data-sbwhere="0:draw"]').click();await p.locator('#sbDraw0').fill('front porch in snow morning');
  await p.locator('#sbShots [data-h=go]').first().click();
  await time('the real helper writes a description',s=>until(async()=>(await info()).shotlist[0].draw.length>40,s),180);console.log('  ',(await info()).shotlist[0].draw);
  await p.locator('#sbPics').click();await p.waitForTimeout(9000);console.log('   bar:',await bar());await snap('1-painting');
  await time('the real painter makes the picture',s=>until(async()=>(await info()).shotlist[0].pic==='ok',s),420);
  await until(async()=>await p.locator('#sbListen').isEnabled(),40);await snap('2-picture');await p.locator('#sbListen').click();await p.waitForTimeout(12000);console.log('   bar:',await bar());
  await time('real voices for both lines',s=>until(async()=>(await info()).with_audio===2,s),900);
  await p.reload();await until(async()=>await p.locator('#sbDrawn').isEnabled(),40);await snap('3-voices');await p.locator('#sbDrawn').click();
  await time('the drawn film, from a described place',s=>until(async()=>(await info()).drawn.current,s),900);
  await p.reload();await p.locator('#sbDrawnBox video').waitFor();const v=p.locator('#sbDrawnBox video');await v.evaluate(x=>{x.muted=true;return x.play()});await p.waitForTimeout(1500);
  ok('it plays, tall and with length',await v.evaluate(x=>x.videoHeight===1920&&x.duration>3&&x.currentTime>.3));
  if(process.env.VP_ALL!==''){                          // VP_ALL= stops here
  await until(async()=>await p.locator('#sbGo').isEnabled(),40);await p.locator('#sbGo').click();await p.waitForTimeout(15000);console.log('   bar:',await bar());
  // while that runs: other things, on other pages
  await p.goto(O+'/#library');await p.locator('#newBg summary').click();await p.locator('#nbName').fill('moon_kitchen');await p.locator('#nbLook').fill('a cozy kitchen inside a moon base, round windows showing stars');await p.locator('#nbPaint').click();
  await time('a new background, while the cartoon is being animated',s=>until(async()=>(await api('/api/library')).backgrounds.some(b=>b.name==='moon_kitchen'),s),1500);
  await p.goto(O+'/academy');await p.waitForTimeout(4000);console.log('   bar in Learn:',await bar());
  await time('the animated film is finished',s=>until(async()=>(await info()).final,s),3000);
  await p.goto(O+'/#home');const a=p.locator('#jobList .job',{hasText:'First snow'}).filter({hasText:/whole cartoon|cartoon/i}).locator('a',{hasText:'Keep going'}).first();await a.waitFor({timeout:60000});await snap('4-home');await a.click();
  await p.waitForURL(/#project\//);await p.locator('#pjFinal video').waitFor({timeout:20000});ok('What’s Cooking opens the finished cartoon',await until(()=>p.locator('#pjFinal video').evaluate(x=>x.duration>3),20));await snap('5-finished');
  }
  await p.goto(O+'/#library');await p.locator('#libPicList .card').first().waitFor();await snap('6-library');
  ok('no page errors',!errs.length,errs)
 }catch(e){ok('walk finished',false,e.message.slice(0,900));await snap('stopped').catch(()=>{})}
 await br.close();console.log(bad?bad+' FAILED':'ALL PASS');process.exit(bad?1:0)
})();
