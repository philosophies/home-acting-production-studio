// The 36 looks and their menu. Run through Validation/tests/acceptance_studio.py --run node <this file>.
const assert=require('node:assert/strict'),{chromium}=require('playwright');
const base=process.argv.at(-1),shots=process.env.VP_THEME_SHOTS;
const faint=require('./full/faint.cjs');       // every visible word against what is painted behind it
(async()=>{const browser=await chromium.launch({channel:'chrome'});let failed=0;try{
 const screens={laptop:{viewport:{width:1280,height:760}},phone:{viewport:{width:384,height:832},isMobile:true,hasTouch:true}};
 const walk=async(size,name)=>{
  const context=await browser.newContext({baseURL:base,...screens[size],reducedMotion:'reduce'}),page=await context.newPage(),errors=[],bad={};page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(9000);
  const steps={home:['/',[null]],act:['/#scenes',[null]],cartoons:['/#make',[null]],projects:['/projects',[null]],learn:['/academy',[null]],edit:['/edit',['film','clip','picture','speed','fades','color','markers','titles','sound','media','edits']]}[name];
  await page.goto(steps[0],{waitUntil:'networkidle'});const looks=await page.evaluate(async()=>{document.querySelector('.vp-look').click();const ids=[...document.querySelectorAll('.vp-look-item [data-look]')].map(b=>b.dataset.look);document.querySelector('.vp-look-row .primary').click();return ids});assert.equal(looks.length,36);
  if(name==='edit'){if(size==='phone')await page.locator('[data-show=media]').click();await page.locator('#assets .asset').first().getByRole('button',{name:'Add to edit'}).click();await page.waitForTimeout(500);await page.locator('[data-show=titles]').click();await page.locator('#addTitle').click()}
  for(const step of steps[1]){
   if(step){const pick=page.locator(`[data-pick=${step}]`);if(await pick.count()){await page.locator('[data-show=cut]').click();if(await pick.isVisible())await pick.click();else if(step!=='film')continue;else for(const id of ['clipInspector','vloPanel'])await page.locator('#'+id).evaluate(e=>{e.open=true;for(const d of e.querySelectorAll('.effects details'))d.open=true})}else await page.locator(`[data-show=${step}]`).click()}
   for(const id of looks){await page.evaluate(id=>{document.documentElement.dataset.look=id},id);await page.evaluate(()=>new Promise(r=>requestAnimationFrame(r)));for(const f of await page.evaluate(faint)){const k=(step||name)+': '+f.replace(/^\S+ /,'');(bad[k]??=[]).push(id+' '+f.split(' ')[0])}
    const [w,h]=await page.evaluate(()=>[document.documentElement.scrollWidth-innerWidth,document.body.classList.contains('laptop')?document.documentElement.scrollHeight-innerHeight:0]);if(w>0||h>0&&step!=='media')(bad['does not fit: '+(step||name)]??=[]).push(`${id} ${w} ${h}`)}
  }
  assert.deepEqual(errors,[]);await context.close();const list=Object.entries(bad);if(list.length){failed=1;console.log(`FAINT ${size} ${name}: `+list.map(([k,v])=>`${k} [${v.length}: ${v.slice(0,4).join(', ')}]`).join(' | ').slice(0,1800))}else console.log(`PASS ${size} ${name}: all 36 looks readable`);
 };
 const menu=async size=>{
  const context=await browser.newContext({baseURL:base,...screens[size]}),page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(9000);await page.goto('/',{waitUntil:'networkidle'});
  const look=p=>p.evaluate(()=>document.documentElement.dataset.look),d=page.locator('.vp-look-pop'),count=()=>d.locator('.vp-look-item').count(),open=()=>page.locator('.vp-look').click();
  await open();assert.equal(await count(),36);const box=await d.boundingBox(),v=page.viewportSize();assert(box.x>=0&&box.y>=0&&box.x+box.width<=v.width&&box.y+box.height<=v.height,JSON.stringify(box));assert(await d.getByRole('button',{name:'Done'}).isVisible());
  const wide=await d.evaluate(e=>[...e.querySelectorAll('button,input,select')].filter(b=>b.scrollWidth>b.clientWidth+2).map(b=>b.textContent));assert.deepEqual(wide,[]);
  if(shots)await page.screenshot({path:`${shots}/menu-${size}.png`});
  await d.getByLabel('Search looks').fill('porce');assert.equal(await count(),1);await d.locator('[data-look=porcelain_tide]').click();assert.equal(await look(page),'porcelain_tide');
  await d.getByLabel('Favorite Porcelain Tide').click();await d.getByLabel('Search looks').fill('zzz');assert.equal(await count(),0);await d.getByLabel('Search looks').fill('');
  await d.getByLabel('Show',{exact:true}).selectOption('Favorites');assert.equal(await count(),1);await d.getByLabel('Show',{exact:true}).selectOption('Recent');assert.equal(await count(),1);await d.getByLabel('Show',{exact:true}).selectOption('Light');const light=await count();await d.getByLabel('Show',{exact:true}).selectOption('Dark');assert.equal(light+await count(),36);
  await d.getByRole('button',{name:/Motion/}).click();await d.getByRole('button',{name:'Done'}).click();assert.equal(await d.count(),0);
  for(const url of ['/edit','/academy','/projects','/']){   // kept on every page, before the first paint
   await page.goto(url,{waitUntil:'networkidle'});assert.equal(await look(page),'porcelain_tide',url);assert.equal(await page.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue('--c-accent').trim()),'#234597');assert.equal(await page.evaluate(()=>document.documentElement.dataset.fx),'off')}
  const other=await context.newPage();await other.goto('/edit',{waitUntil:'networkidle'});await open();await d.locator('[data-look=laser_tag]').click();await other.waitForFunction(()=>document.documentElement.dataset.look==='laser_tag');
  await page.keyboard.press('Escape');await page.waitForTimeout(200);assert.equal(await d.count(),0);
  await context.addCookies([{name:'vp_look',value:'gone',url:base}]);await page.goto('/',{waitUntil:'networkidle'});assert.equal(await look(page),'prompt_book','an unknown look falls back');
  assert.deepEqual(errors,[]);await context.close();console.log(`PASS menu ${size}: 36 looks, search, favorites, recent, groups, kept on every page and tab`);
 };
 const jobs=(process.env.VP_THEME_PART||'menu,laptop,phone').split(',').flatMap(p=>p==='menu'?[()=>menu('laptop'),()=>menu('phone')]:(process.env.VP_THEME_PAGES||'home,act,cartoons,projects,learn,edit').split(',').map(n=>()=>walk(p,n)));
 const next=async()=>{for(let job;job=jobs.shift();)try{await job()}catch(e){failed=1;console.log('FAIL',String(e.stack).slice(0,900))}};await Promise.all([next(),next(),next()]);process.exitCode=failed;
}finally{await browser.close()}})().catch(e=>{console.error('FAIL',e);process.exit(1)});
