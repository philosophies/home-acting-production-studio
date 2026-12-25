// "Use this place in other shots": the real page against a made-up API at phone size. Nothing real is touched.
//   NODE_PATH=<playwright node_modules> node tests/place_button.cjs [selftape folder] [screenshot.png]
const path=require('path'),fs=require('fs'),{chromium}=require('playwright');
const R=(process.argv[2]||path.join(__dirname,'../selftape')).replace(/\\/g,'/').replace(/\/?$/,'/'),shot=process.argv[3],O='http://localhost:18998';
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==','base64');
const PANTRY='Inside of a walkin pantry.  Shelves on 3 walls';
(async()=>{
 const br=await chromium.launch({channel:'chrome',headless:true});let bad=0;
 const ok=(n,pass,info='')=>{if(!pass)bad++;console.log(pass?'PASS':'FAIL',n,pass?'':JSON.stringify(info))};
 async function open(draw=PANTRY,refuse=false,running=[],made=true){
  const st={bgs:[{name:'porch',for:'cartoon',file:'p.png',look:'a porch',mine:true}],running,done:[],posts:[],boards:0}      // `done` and the Library's stamp: how the real Studio says that something arrived
;
  const sh=(image,where,extra)=>({image,who:['mom'],where,bg:'',draw:'',framing:'full',prompt:'',lines:[{who:'MOM',text:'Hi.',note:'',n:1}],pic:'none',made_who:[],art:null,...extra});
  let list=[sh('shot1.png','draw',{draw,pic:'done',art:'shot1.png'}),sh('shot2.png','bg',{bg:'porch'})];
  if(!made)Object.assign(list[0],{pic:'none',art:null});
  const proj=()=>({id:'story_1',title:'Pantry',owner:'performer',board:true,script:'x',shotlist:list,need_art:[],mine:[],chars:[],lines:2,shots:2,with_audio:0,rendered:0,mine_lines:0,mine_recorded:0,to_paint:0,revision:'r'});
  const c=await br.newContext({viewport:{width:384,height:780},hasTouch:true,isMobile:true}),p=await c.newPage();p.errs=[];p.on('pageerror',e=>p.errs.push(e.message));
  await c.route('**/*',async r=>{const q=r.request(),u=new URL(q.url()),k=q.method()+' '+u.pathname;if(u.origin!==O)return r.abort();
   const f={'/':'index.html','/project-bar.js':'project-bar.js','/studio.css':'studio.css'}[u.pathname];
   if(f)return r.fulfill({body:fs.readFileSync(R+f),contentType:f.endsWith('js')?'text/javascript':f.endsWith('css')?'text/css':'text/html; charset=utf-8'});
   if(k==='POST /api/library/background'){const b=JSON.parse(q.postData());st.posts.push(b);
     if(refuse)return r.fulfill({status:400,json:{error:'The painter is resting.'}});
     st.running=[{id:'j',label:'New background: '+b.name}];return r.fulfill({json:{id:'j',where:'here',label:'New background: '+b.name}})}
   if(k==='POST /api/make/story_1/board'){st.boards++;list=JSON.parse(q.postData()).shots.map((s,i)=>({...list[i],...s,lines:s.lines.map(l=>({...l,who:l.who.toUpperCase(),n:1}))}));return r.fulfill({json:proj()})}
   const d={'/api/make/story_1':proj(),'/api/make':[],'/api/voices':[],'/api/jobs':{library:'v'+st.bgs.length,here:{waiting:[],running:st.running,done:st.done,failed:[]},rog:{available:false}},'/api/scenes':[],'/api/takes':[],'/api/productions':{productions:[]},'/api/settings':{},'/api/backgrounds':[],'/api/academy':{revision:0,state:null},'/api/editor':{assets:[],edits:[],audioAssets:[]},'/api/prepare':{total:0,ready:0},
     '/api/library':{stamp:'v'+st.bgs.length,characters:[{key:'mom',name:'Mom',state:'ready',voice:'warm',image:'m.png'}],backgrounds:st.bgs,voices:[],voice_choices:[],helper:true}}[u.pathname];
   if(d)return r.fulfill({json:d});if(/\.png/.test(u.pathname+u.search))return r.fulfill({body:png,contentType:'image/png'});return r.fulfill({status:404,json:{error:'nf'}})});
  await p.goto(O+'/#project/story_1');await p.locator('[data-shot="1"]').waitFor();return {p,st,c}}
 const dlg=p=>p.locator('dialog[open]'),name=async(p,v)=>{await p.locator('[data-sbkeep="0"]').tap();await dlg(p).locator('input').fill(v);await dlg(p).getByRole('button',{name:'Paint it'}).tap();await p.waitForTimeout(500)};
 async function main(){const {p,st}=await open(),b=p.locator('[data-sbkeep]');
  ok('button only where a place is described',await b.count()===1);
  await b.scrollIntoViewIfNeeded();const box=await b.boundingBox();ok('button fits the phone and is easy to tap',box.x>=0&&box.x+box.width<=384&&box.height>=36,box);
  if(shot)await p.screenshot({path:shot});
  ok('page does not scroll sideways',await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await b.tap();await dlg(p).getByRole('button',{name:'Cancel'}).tap();await p.waitForTimeout(200);ok('Cancel paints nothing',st.posts.length===0);
  await name(p,'Porch');ok('a used name is refused',st.posts.length===0&&/already have a place/.test(await p.locator('body').innerText()));
  await p.keyboard.press('Escape');await p.evaluate(()=>document.querySelectorAll('dialog[open]').forEach(d=>d.close()));
  await name(p,'My Pantry!');
  ok('sends the description and a clean name',st.posts.length===1&&JSON.stringify(st.posts[0])===JSON.stringify({name:'my_pantry',look:PANTRY.replace(/\s+/g,' '),for:'cartoon'}),st.posts);
  {const says=p.locator('[data-shot="0"]',{hasText:'Painting my pantry'});await says.waitFor({timeout:4000}).catch(()=>{});ok('says it is being painted',await says.count()===1&&await says.isVisible(),await p.locator('[data-shot="0"]').innerText())}      // the same words; on a busy PC they took up to 1.6 s
  st.done=st.running;st.running=[];st.bgs.push({name:'my_pantry',for:'cartoon',file:'n.png',look:PANTRY.replace(/\s+/g,' '),mine:true});await p.locator('[data-sbbg$=":my_pantry"]').first().waitFor({timeout:15000});   // the page's own refresh
  ok('new place appears under Where in every shot',await p.locator('[data-sbbg$=":my_pantry"]').count()===2);
  ok('says it is saved, and the button goes away',await b.count()===0&&/This place is saved as my pantry/.test(await p.locator('[data-shot="0"]').innerText()));
  await p.locator('[data-sbbg="1:my_pantry"]').tap();await p.waitForTimeout(1200);
  ok('another shot can use it and it is saved',await p.locator('[data-sbbg="1:my_pantry"].on').count()===1&&st.boards>0);
  ok('no page errors',!p.errs.length,p.errs)}
 // Before its picture is made there is nothing to keep yet: it says that the place is saved with the picture (since b95dea8).
 async function unmade(){const {p}=await open(PANTRY,false,[],false),card=p.locator('[data-shot="0"]');
  ok('before the picture is made there is no button, and it says why',await p.locator('[data-sbkeep]').count()===0&&/When the picture is made, this place is saved too/.test(await card.innerText()),await card.innerText());ok('no page errors before the picture',!p.errs.length,p.errs)}
 async function edge(){const {p,st}=await open('');await p.locator('[data-sbkeep]').tap();await p.waitForTimeout(300);
  ok('an empty description is explained',st.posts.length===0&&/Describe the place/.test(await p.locator('body').innerText()));
  const x=await open(PANTRY,true);await name(x.p,'pantry');ok('a refusal is shown',/painter is resting/.test(await x.p.locator('body').innerText()));
  const y=await open();await name(y.p,'pantry');y.st.running=[];await y.p.locator('#toast',{hasText:"wasn't painted"}).waitFor({timeout:15000}).catch(()=>{});
  ok('a failed painting is reported and can be retried',/wasn't painted/.test(await y.p.locator('#toast').innerText())&&await y.p.locator('[data-sbkeep]').count()===1);
  const z=await open(PANTRY,false,[{id:'q',label:'New background: other'}]);const ta=z.p.locator('#sbDraw0');await ta.fill('a moon base');z.st.running=[];await z.p.locator('#toast',{hasText:'other'}).waitFor({timeout:15000});
  ok('typing is kept when a painting finishes',await ta.inputValue()==='a moon base');
  ok('no page errors in edge cases',![p,x.p,y.p,z.p].some(q=>q.errs.length),[p,x.p,y.p,z.p].flatMap(q=>q.errs))}
 await Promise.all([main,edge,unmade].map(f=>f().catch(e=>ok(f.name,false,e.message.slice(0,400)))));
 await br.close();console.log(bad?bad+' FAILED':'ALL PASS');process.exit(bad?1:0)
})();
