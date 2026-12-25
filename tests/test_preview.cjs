// Run the shipped player logic against a fake media element and local job responses.
const assert=require('node:assert/strict'), test=require('node:test');
const fs=require('node:fs'), vm=require('node:vm');
const html=fs.readFileSync(require.resolve('../selftape/index.html'),'utf8');
const code=html.slice(html.indexOf('let previewRequest='),html.indexOf('async function openTake('));
function fixture(ok=true){
  const video={getAttribute(k){return this[k]},readyState:1,videoWidth:0};
  const nodes={tkVideo:video,previewMake:{},previewOriginal:{},previewNote:{}};
  const calls=[],here={waiting:[],running:[],failed:[]};
  const ctx={S:{jobs:{here}},takeId:'first',location:{hash:'#take/first'},
    $:key=>nodes[key],media:f=>'/media/'+f,openTake:()=>{},jobs:async()=>{},
    fetch:async(url,opts)=>{calls.push([url,opts.method,JSON.parse(opts.body).id]);return {ok,json:async()=>({id:'job'})}}};
  vm.runInNewContext(code,ctx);
  const draw=preview=>ctx.takePlayer({id:'first',file:'original.mp4',preview});
  draw();
  return {video,nodes,calls,draw,here,ctx};
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
test('audio-only HEVC starts one preview and switches to it without casting',async()=>{
  const {video,nodes,calls,draw,here}=fixture();
  video.onloadedmetadata();video.onloadedmetadata();
  await tick();
  assert.deepEqual(calls,[['/api/takes/preview','POST','first']]);
  here.waiting.push({kind:'take_preview',clip:'first'});
  assert.equal(draw(),true);
  assert.equal(nodes.previewMake.disabled,true);
  draw('playable.mp4');
  assert.equal(video.src,'/media/playable.mp4');
  assert.equal(nodes.previewOriginal.href,'/media/original.mp4');
  video.onerror();
  assert.equal(calls.length,1);
});
test('working video and network errors do not trigger a conversion',async()=>{
  const {video,nodes,calls}=fixture();
  video.videoWidth=1920;video.onloadedmetadata();
  video.error={code:2};video.onerror();
  assert.equal(calls.length,0);
  await nodes.previewMake.onclick();
  assert.equal(calls.length,1);
});
test('decoder failure allows manual retry without repeated automatic submissions',async()=>{
  const {video,nodes,calls,draw}=fixture(false);
  video.error={code:4};video.onerror();await tick();draw();video.onerror();
  assert.equal(calls.length,1);
  assert.equal(nodes.previewMake.disabled,false);
  assert.match(nodes.previewNote.textContent,/original is safe/);
  await nodes.previewMake.onclick();
  assert.equal(calls.length,2);
});
test('failed queue item and stale take events never auto-submit',()=>{
  const {video,nodes,calls,draw,here,ctx}=fixture();
  ctx.takeId='next';video.onloadedmetadata();
  ctx.takeId='first';here.failed.push({kind:'take_preview',clip:'first'});
  draw();video.onloadedmetadata();
  assert.equal(calls.length,0);
  assert.match(nodes.previewNote.textContent,/failed/);
});
