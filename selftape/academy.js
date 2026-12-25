// Injected into the offline curriculum by tests/build.py for hosted use only.
let revision, dirty=false, busy=false, blocked=false, timer, base=null;   // base: the progress this page last shared with the studio
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
// Two devices changed the progress: put both sets of changes together. A note changed on both keeps both versions.
// null when that can't be done without losing something (project notes changed on both, or a note too long).
function merged(old,mine,theirs){
  if(!old)return null;
  const out=decode(JSON.stringify(theirs));
  for(let i=0;i<mine.evidence.length;i++)for(let k=0;k<2;k++){
    const o=old.evidence[i][k],m=mine.evidence[i][k],t=out.evidence[i][k];
    if(m.level!==o.level)t.level=m.level;
    if(m.note===o.note||m.note===t.note)continue;
    if(t.note===o.note){t.note=m.note;continue}
    const both=t.note+'\n\n[Also written on another device]\n'+m.note;
    if(both.length>4000)return null;
    t.note=both;
  }
  if(!same(mine.projects,old.projects)&&!same(mine.projects,theirs.projects)){
    if(!same(theirs.projects,old.projects))return null;
    out.projects=mine.projects;
  }
  return out;
}
function redraw(){   // the lessons show the newest progress; what she is typing in keeps its place
  const id=document.activeElement?.id,from=document.activeElement?.selectionStart,to=document.activeElement?.selectionEnd;
  renderModules();
  if(!projectDraft)renderProjects();
  if(/^evidence-/.test(id||'')){const n=byId(id);n.focus({preventScroll:true});try{n.setSelectionRange(from,to)}catch{}}
}
async function newest(){
  const r=await fetch('/api/academy',{signal:AbortSignal.timeout(12000)});
  if(!r.ok)throw Error();
  const data=await r.json();
  return {revision:data.revision,state:data.state===null?blank():decode(JSON.stringify(data.state))};
}
async function catchUp(){   // back on this tab with nothing unsaved: show what another device saved meanwhile
  if(PREVIEW||dirty||busy||blocked||projectDraft)return;
  try{
    const got=await newest();
    if(dirty||busy||blocked||projectDraft||got.revision===revision)return;
    revision=got.revision;state=got.state;base=JSON.parse(JSON.stringify(state));redraw();
    status('Showing the newest progress');
  }catch{}
}
const status = message => {
  byId('sync').textContent=message;
  byId('project-sync').textContent=message;
};
function save() {
  if(PREVIEW){status("Preview only — export a sample backup if desired");return true;}
  dirty=true;
  if(blocked) return false;
  status('Saving…');
  clearTimeout(timer);
  timer=setTimeout(flush,300);
  return true;
}
async function flush() {
  if(!dirty || busy || blocked) return;
  dirty=false;
  busy=true;
  const sent=JSON.parse(JSON.stringify(state));
  try {
    const response=await fetch('/api/academy',{method:'POST',
      headers:{'Content-Type':'application/json','X-Academy':'1'},
      body:JSON.stringify({revision,state:sent}),signal:AbortSignal.timeout(12000)});
    if(response.status===409){
      const got=await newest(),both=merged(base,state,got.state);
      if(both){
        revision=got.revision;base=got.state;state=both;dirty=true;redraw();
        status('Joined with changes from another device. Saving…');
        return;   // finally, then the save below, sends the joined progress
      }
      blocked=dirty=true;
      byId('retry').hidden=true;
      status('Another tab saved first. Export your edits below, then reload to see newer work.');
      return;
    }
    if(!response.ok) throw Error();
    revision=(await response.json()).revision;base=sent;
    byId('retry').hidden=true;
    if(!dirty) status('Saved to studio');
  } catch {
    dirty=true;
    clearTimeout(timer);
    status('Unsaved. Retry or export a backup before leaving.');
    byId('retry').hidden=false;
    return;
  } finally {
    busy=false;
    if(dirty&&!blocked&&byId('retry').hidden)save();
  }
}
async function start(){
  if(PREVIEW){renderModules();renderProjects();renderEquipment();openFromHash();byId('main').inert=false;status('Preview only — no studio connection or persistent state');return;}
  byId('retry').onclick=flush;
  try {
    const r=await fetch('/api/academy',{signal:AbortSignal.timeout(12000)});
    if(!r.ok) throw Error();
    const data=await r.json();
    if(data.state!==null) state=decode(JSON.stringify(data.state));
    revision=data.revision;
    base=JSON.parse(JSON.stringify(state));
  } catch {
    document.querySelectorAll('main,section').forEach(node=>node.hidden=true);
    status('Could not open progress. Sign in again or reload.');
    byId('retry').hidden=false;
    byId('retry').onclick=()=>location.reload();
    return;
  }
  renderModules();
  renderProjects();
  renderEquipment();
  carryOn();
  openFromHash();
  byId('main').inert=false;
  status('');
  loadStudioProjects();
  addEventListener('beforeunload',event=>{
    if(dirty||busy||projectDraftChanged()){event.preventDefault();event.returnValue=true}
  });
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden) flush(); else catchUp();
  });
}
// The lesson she opened last on this device (a cookie, like the Studio's look): coming back offers it first.
function carryOn(){
  const last=/(?:^|; )vp_lesson=(\d+)/.exec(document.cookie),index=last?Number(last[1]):-1;
  if(modules[index]){
    const p=el('p'),a=el('a','Continue: '+code(index)+' · '+modules[index][0],'pill primary screen-only');
    a.id='carry-on';a.href='#module-'+index;a.onclick=()=>{byId('module-'+index).open=true};
    p.append(a);byId('today').prepend(p);
  }
  byId('module-list').addEventListener('toggle',e=>{
    const m=/^module-(\d+)$/.exec(e.target.id||'');
    if(m&&e.target.open)document.cookie='vp_lesson='+m[1]+';path=/;max-age=31536000;SameSite=Lax';
  },true);
}
const activities=[
 ['takes','Pick a moment','Find five seconds that feel like you. What choice made them work?'],
 ['scenes','Listen before speaking','Rehearse twice. Pause for a different thought each time. Then change the note in brackets on the reader\u2019s line. How did your answer change?'],
 ['make','Build a short','Plan three shots. Can the ending change how we understand the first shot?'],
 ['takes','Compare framing','Try a wide shot and a close-up. Where can you see the change of emotion?'],
 ['takes','Test sound and light','Change one light or mic position. Compare the setup cards and listen back.'],
 ['scene/new','Draft a scene','Give two characters different goals. Remove a line and check what still makes sense.'],
 ['takes','Try a virtual set','Open a take and choose Put me in a set. Compare the direction of light, then check the edges as you move.'],
 ['edit','Choose an edit','Split a clip at two possible cut points. Add a marker to the one that keeps the reaction you want.'],
 ['scenes','Direct a second take','Play the same scene to persuade, then to reassure. What changed in your timing?'],
 ['library','Design a character','Describe an original character with three visible details. Draw one who acts and talks, or draw 3 designs. Which details stayed the same?'],
 ['projects','Check permissions','Open a project and press Edit details. Under Assets, rights and credits, list the source and permission for each sound and image. Keep the screening private.'],
 ['edit','Finish a short','Export a rough cut and screen it privately. Record one change, make it, export again and explain the result.']
];
const workshops=[
 ['Notice a choice','Mute a short moment you like. Watch the hands, eyes and timing. Name one choice you can see.','Play it with sound. Does the meaning change? Save the time and a choice you want to try again.'],
 ['Let the thought arrive','Say “You came back” as a welcome. Then try it as a warning without changing the words.','Have the reader speak first. Let the last word change your expression before you answer. Compare the two pauses.'],
 ['Set up a question','Start with a locked box. Cut to a surprised face. What will the viewer expect inside?','Draw a third frame that answers the question. Show the three frames without explanation and ask what happened.'],
 ['Control attention','Frame a wide view to show where a person is. Move closer to show what they notice.','Shoot the same action both ways. Cut on a hand movement. Check that the hand continues in the same direction.'],
 ['Change one variable','Record one sentence twice at the same distance. Turn toward a soft window for the second recording.','Keep the better light. Move the microphone closer and repeat. Listen for room echo and clothing noise before choosing.'],
 ['Write a playable goal','One person wants the last bus ticket. The other needs it too. Write four lines without naming the ticket.','Read it aloud. Replace one explanation with an action. Ask a listener what each person wanted.'],
 ['Match two spaces','Find the brightest edge of an object in the background. Arrange your light on that side.','Compare a still pose with a slow hand wave. Look at fingers and hair. Record where the background shows through.'],
 ['Choose when to cut','Try a cut on the last word. Try again after the other person reacts. Use the same clips for both.','Listen with your eyes closed for a sudden sound change. Leave room tone under the cut and compare again.'],
 ['Give a playable direction','Instead of asking for more emotion, ask the actor to keep someone from leaving.','Try the same lines to get the person to leave. Compare eye contact, pace and distance. Describe one visible difference.'],
 ['Keep a design consistent','Choose an original silhouette, a color and a prop. Write them down before making a design.','Use the same saved character in two shots with a different feeling in each. Check that the three details still match, and note what to fix before you make the film.'],
 ['Trace each asset','Make a list of the images, dialogue and music. Record who made each and where permission is documented.','Choose a private audience. Replace anything with unclear permission and remove personal details from the credits.'],
 ['Plan a tiny premiere','Write one sentence about the story. Choose three essential shots and one sound you can make yourself.','Screen a first cut privately. Ask what your viewer understood. Change one moment and save both versions for comparison.']
];

// Directing, with the cartoon maker as the actors. Extra to the module: it changes no stored progress.
function directCartoon(card){
  const box=el('details'),steps=el('ol'),go=el('a','Open Cartoons','pill');
  box.id='direct-cartoon';box.append(el('summary','Direct a cartoon: same line, two feelings'));
  for(const text of ['Write one short line that could mean two things, such as \u201CYou came back.\u201D Give it to one character who acts and talks, in one shot.',
    'Decide what they want the first time. The Studio may suggest a face and a pose, but you are the director: choose the feeling, how strong it is and a pose that fits.',
    'Copy the shot with \u29C9. Keep the words, place and framing. Change only what they want, then the feeling and pose.',
    'For each shot, answer one question: what should we notice? Use Closer for a face and Whole bodies for how they stand.',
    'Make the drawn version and watch it once without sound. Ask somebody what each one wanted before you tell them.',
    'Try a reaction. Add an answer from somebody else, then press \u2702 New shot from here between the two lines. What does the wait make us feel?',
    'Keep the shot that says more. Write down the one choice that changed the meaning.'])steps.append(el('li',text));
  go.href=studioLink('make');box.append(steps,go);card.append(box);
}
function practice(card,index){
  const [route,title,task]=activities[index];
  const go=el('a','Open '+studioPlace(route),'pill');
  go.href=studioLink(route);   // same tab: unsaved Academy work is offered Save and continue first (project-bar.js)
  if(index===8)directCartoon(card);
  const [skill,demo,repeat]=workshops[index]; card.append(el('h3','Lesson 1 · '+skill),el('p',demo),el('h3','Lesson 2 · Compare two versions'),el('p',repeat),el('h3','Studio challenge · '+title),el('p',task),go,el('p','Optional review together — ask someone you trust what they noticed first. Add their words and your next change to your evidence note.','quiet'));
}
function attach(card,note){
  const button=el('button','Link studio work','screen-only');
  button.type='button';
  const select=el('select',undefined,'screen-only');
  select.setAttribute('aria-label','Choose work to link');
  select.hidden=true;
  if(PREVIEW){button.disabled=true;button.textContent='Studio links available when signed in';}
  button.onclick=async()=>{
    if(PREVIEW)return;
    button.disabled=true;
    select.replaceChildren(new Option('Choose a scene, take, cartoon or edit',''));
    let failed=false;
    for(const [api,kind] of [['scenes','scene'],['takes','take'],['make','project'],['editor','edit']]){
      try{
        const r=await fetch('/api/'+api);
        if(!r.ok) throw Error();
        const found=await r.json();
        for(const work of kind==='edit'?found.edits.map(e=>({id:e.id,title:e.plan.title})):found){
          if(/^[a-zA-Z0-9_-]+$/.test(work.id))
            select.add(new Option((kind==='project'?'cartoon':kind)+' · '+(work.title||work.id),kind+'/'+work.id));
        }
      }catch{failed=true}
    }
    button.disabled=false;
    select.hidden=false;
    select.options[0].text=failed?'Some lists unavailable. Retry if needed.':select.length===1?'No work yet. Try a studio activity first.':'Choose a scene, take, cartoon or edit';
    select.focus();
  };
  select.onchange=()=>{
    if(!select.value)return;
    const next=(note.value+'\n[#'+select.value+'] '+select.selectedOptions[0].text).trim();
    if(next.length>4000){tell('Shorten the note first.');return}
    note.value=next;note.dispatchEvent(new Event('input'));select.hidden=true;
  };
  card.append(button,select);
}
function portfolio(){
  let work=byId('work');
  if(!work){work=el('div');work.id='work';byId('portfolio').append(work)}
  work.replaceChildren(el('h3','My evidence'));
  state.evidence.forEach((pair,i)=>{
    if(!pair.some(item=>item.note.trim()))return;
    const link=el('a',modules[i][0]+(complete(pair)?' ✓':''));
    link.href='#module-'+i;work.append(link);
    for(const item of pair){
      if(!item.note.trim())continue;
      const p=el('p',item.note);p.style.overflowWrap='anywhere';work.append(p);
      for(const match of item.note.matchAll(/\[#((scene|take|project|edit)\/([a-zA-Z0-9_-]+))\]/g)){
        const ref=el('a','Open '+({project:'cartoon'}[match[2]]||match[2]),'pill');
        ref.href=match[2]==='edit'?'/edit?edit='+match[3]:'/#'+match[1];work.append(ref);
      }
    }
  });
  if(work.children.length===1)work.append(el('p','Add an evidence note in any module to see it here.'));
}
