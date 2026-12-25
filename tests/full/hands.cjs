// Playwright, with hands. The same tests run in three ways:
//   VP_HANDS not set    as before: a text is put into its box in one go, and a menu gets its value directly
//   VP_HANDS=mouse      the mouse is moved and pressed, every letter is a key, and menus are opened and chosen from with the keys
//   VP_HANDS=touch      the same on a touch screen: every press is a finger
// A page can tell the difference: it hears each key, sees the menu's own change, and saves in the middle of a word.
const pw = require('playwright'), how = process.env.VP_HANDS || '';
const TYPED = ['text', 'search', 'number', 'password', 'email', 'url', 'tel', ''];
let ready = false;

function learn(page) {
  if (ready || !how) return; ready = true;
  const L = Object.getPrototypeOf(page.locator('body')), was = { fill: L.fill, click: L.click, selectOption: L.selectOption };
  if (how === 'touch') L.click = function (o = {}) { return o.button || o.clickCount || o.modifiers ? was.click.call(this, o) : this.evaluate(e => e.scrollIntoView({ block: 'center', behavior: 'instant' }), null, o).catch(() => { }).then(() => this.tap(o)) };      // a person brings it to the middle, away from the bars at the top and bottom
  L.fill = async function (text, o = {}) {
    await this.waitFor({ state: 'visible', ...(o.timeout ? { timeout: o.timeout } : {}) });
    const kind = await this.evaluate(e => e.tagName === 'INPUT' ? e.type : '');
    if (!TYPED.includes(kind)) return was.fill.call(this, text, o);                         // a slider or a color has no letters
    const keys = this.page().keyboard; await this.scrollIntoViewIfNeeded(); await this.click(o);
    await keys.press('Control+A'); await keys.press('Delete');
    // Letters the keyboard hasn't got (an emoji, another alphabet) come in the way an on-screen keyboard sends them.
    for (const c of String(text)) c === '\n' ? await keys.press('Enter') : /[\x20-\x7e]/.test(c) ? await keys.press(c === ' ' ? 'Space' : c === '+' ? 'Shift+Equal' : c) : await keys.insertText(c);
  };
  L.selectOption = async function (want, o = {}) {
    const keys = this.page().keyboard; await this.waitFor({ state: 'visible', ...(o.timeout ? { timeout: o.timeout } : {}) });
    const plan = await this.evaluate((s, w) => {
      const all = [...s.options], open = all.filter(x => !x.disabled && !x.parentElement.disabled), x = all.find(x => typeof w === 'string' ? x.value === w || x.label.trim() === w : w.label != null ? x.label.trim() === w.label : w.value != null ? x.value === w.value : x.index === w.index);
      return { off: s.disabled, at: open.indexOf(s.selectedOptions[0]), to: open.indexOf(x), n: open.length };
    }, want);
    if (plan.off || plan.to < 0) throw Error('this choice is not on offer: ' + JSON.stringify(want));
    if (plan.to === plan.at) return;
    await this.scrollIntoViewIfNeeded(); await this.click(o); await this.page().waitForTimeout(180);
    for (let k = plan.at; k !== plan.to; k += Math.sign(plan.to - plan.at)) await keys.press(plan.to > plan.at ? 'ArrowDown' : 'ArrowUp');
    await keys.press('Enter'); await this.page().waitForTimeout(120);
  };
}
const wrap = c => { const make = c.newPage.bind(c); c.newPage = async (...a) => { const p = await make(...a); learn(p); return p }; return c };
const launch = async o => {
  const b = await pw.chromium.launch(o); if (!how) return b;
  const ctx = b.newContext.bind(b); b.newContext = async (x = {}) => wrap(await ctx({ ...x, ...(how === 'touch' ? { hasTouch: true } : {}) }));
  b.newPage = async x => { const c = await b.newContext(x), p = await c.newPage(); p.once('close', () => c.close().catch(() => { })); return p };
  return b;
};
// Opens a folded part of the page: with hands by pressing its heading, otherwise directly.
const unfold = async d => {
  const tab = d.page().locator('#scene [data-go=script]'); if (!await d.isVisible() && await tab.isVisible()) await tab.click();      // on a phone the script is a page of its own
  if (await d.evaluate(e => e.open)) return; how ? await d.locator('summary').first().click() : await d.evaluate(e => { e.open = true }) };
module.exports = { chromium: { ...pw.chromium, launch, launchPersistentContext: (...a) => pw.chromium.launchPersistentContext(...a) }, unfold, hands: how };
