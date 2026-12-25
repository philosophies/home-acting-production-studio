// Exercise the shipped UI functions without a browser, network or microphone.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(require.resolve('../selftape/index.html'), 'utf8');
const section = (start, end) => html.slice(html.indexOf(start), html.indexOf(end, html.indexOf(start)));
const code = section('const noSound=', '\n') + '\n' + section('async function checkBlob', "$('checkFile').onclick") +
             section('function pickTag', 'function hist(');
function ui(fetch) {
  const links = [];
  const nodes = {resultsWrap:{}, result:{}, status:{}, check:{scrollIntoView(){}}, recovery:{append(row){links.push(row.link)}}};
  const document = {createElement: () => ({append(link){this.link=link}})};
  const ctx = {NO_SOUND:'No sound came in.', fetch, File, URL, document, S:{}, esc:String, setStep(){}, paintScript(){}, $:id=>nodes[id]};
  vm.runInNewContext(code, ctx);
  return {...ctx, links, result:nodes.result};
}

test('inline scripts parse and both feedback views explain uncertainty', () => {
  for (const [,src] of html.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/g)) new vm.Script(src);
  assert.match(html, /\$\{matchNote\}\$\{t\.line_rows/);
  assert.doesNotMatch(html, /word-perfect|Struck-through red|of your words exactly as written/);
  const page = ui();
  for (const phrase of ['Yes','I know','Stay here','No way','Wait for me']) {
    const line = {who:'actor',mine:true,accuracy:0,words:[{w:phrase,s:'missed'}],added:[]};
    page.renderResult({accuracy:0,lines:[line],perfect:0,her_lines:1});
    assert.match(page.result.innerHTML, /Check by ear/);
    assert.match(page.result.innerHTML, /mix up voices/);
    assert.doesNotMatch(page.result.innerHTML, /0%/);
  }
  assert.equal(page.matchLabel(87),'87% matched');
});

test('failed saves keep each original rehearsal available to download', async () => {
  const page = ui(async () => ({ok:false,json:async()=>({error:'Studio storage is full.'})}));
  await page.checkBlob(new Blob(['first'.padEnd(500)]), 'webm');      // long enough to be a recording
  await page.checkBlob(new Blob(['second'.padEnd(500)]), 'webm');
  assert.match(page.result.textContent, /storage is full/);
  assert.equal(page.links.length, 2);
  for (const [i,link] of page.links.entries()) {
    assert.equal(await require('node:buffer').resolveObjectURL(link.href).text().then(t => t.trim()), ['first','second'][i]);
    URL.revokeObjectURL(link.href);
  }
});

test('connection loss before and after save gives distinct advice', async () => {
  for (const saved of [false,true]) {
    const page = ui(async path => {
      if (saved && path === '/api/upload') return {ok:true,json:async()=>({id:'example'})};
      throw Error('technical details');
    });
    await page.checkBlob(new Blob(['test'.padEnd(500)]), 'webm');
    assert.match(page.result.textContent, saved ? /recording is saved/ : /Wi-Fi/);
    assert.equal(page.links.length, saved ? 0 : 1);
    for (const link of page.links) URL.revokeObjectURL(link.href);
  }
});

test('a recording with only the first bytes of a file is never sent or offered', async () => {
  const asked = [], page = ui(async path => {asked.push(path);return {ok:true,json:async()=>({id:'example'})}});
  for (const size of [0,110]) {
    await page.checkBlob(new Blob(['x'.repeat(size)]), 'webm');
    assert.match(page.result.innerHTML, /Nothing was recorded/);
  }
  assert.deepEqual(asked, []);
  assert.equal(page.links.length, 0);
});
