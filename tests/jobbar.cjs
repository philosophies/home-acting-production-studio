// The bar that says what the studio is making, on the pages where others may be watching, and in the editor.
//   <selftape venv python> tests/full/box.py --run node tests/jobbar.cjs
const {chromium}=require('./full/hands.cjs'),base=process.argv.at(-1),seed=JSON.parse(process.env.VP_SEED);let bad=0;
const ok=(n,pass,i='')=>{if(!pass)bad++;console.log(pass?'PASS':'FAIL',n,pass?'':JSON.stringify(i))};
(async()=>{
 const br=await chromium.launch({channel:'chrome',headless:true}),p=await br.newPage({viewport:{width:1366,height:768}});
 const post=(u,b)=>p.evaluate(([u,b])=>fetch(u,{method:'POST',body:JSON.stringify(b)}).then(r=>r.json()),[u,b]);
 await p.goto(base+'/#home');await post('/api/library/voice',{name:'space_captain',describe:'a brave captain'});
 const now=()=>p.locator('.vp-job-now').innerText();
 for(const [n,u] of [['Edit','/edit'],['Projects','/projects'],['Learn','/academy']]){await p.goto(base+u);await p.locator('.vp-job-now > div').first().waitFor({timeout:15000});ok(n+' says what is waiting and why',/space captain.*Dad’s Laptop/s.test(await now()),await now());
  if(process.env.VP_SHOTS)await p.screenshot({path:process.env.VP_SHOTS+'/bar-'+n+'.png'})}
 await p.goto(base+'/projects?project='+seed.projects['Park film']);await p.goto(base+'/?project='+seed.projects['Park film']+'#takes');await p.waitForFunction(()=>document.body.dataset.workspace==='friends');await p.waitForTimeout(2500);
 const t=await now();ok('with friends: no names, no links',/Waiting/.test(t)&&!/captain/i.test(t)&&!await p.locator('.vp-jobs a').count(),t);
 await p.evaluate(()=>localStorage.setItem('vp.jobs',JSON.stringify({active:{},news:[{id:'x',label:'Secret story',open:'/#project/x'}]})));await p.reload();await p.waitForTimeout(2500);
 ok('with friends: a finished thing isn’t named',/Something is ready/.test(await p.locator('.vp-job-news').innerText())&&!/Secret/.test(await p.evaluate(()=>document.body.innerText)));
 await p.locator('.vp-job-news button').click();ok('Dismiss clears it',!await p.locator('.vp-job-news > div').count());
 await br.close();console.log(bad?bad+' FAILED':'ALL PASS');process.exit(bad?1:0)})().catch(e=>{console.log('FAIL',e.message);process.exit(1)});
