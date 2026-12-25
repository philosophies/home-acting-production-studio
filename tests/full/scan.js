// Runs inside a page (desktop Chrome or the phone's). Returns what is out of line on the screen as it is now.
window.vpScan = function (touch) {
  const only = document.getElementById('devlink'); if (only) only.hidden = false;      // shown on the live https address only: a copy has to show it too, or nobody checks it
  const out = [], W = innerWidth, H = innerHeight, seen = new Set();
  const name = e => (e.id ? '#' + e.id : e.tagName.toLowerCase() + (e.className && typeof e.className === 'string' ? '.' + e.className.trim().split(/\s+/)[0] : '')) + ' "' + (e.getAttribute('aria-label') || e.textContent || e.value || '').trim().replace(/\s+/g, ' ').slice(0, 40) + '"';
  const add = (kind, e, info = '') => { const k = kind + name(e); if (!seen.has(k)) { seen.add(k); out.push({ kind, what: name(e), info: String(info) }) } };
  const shown = e => e.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) && e.getClientRects().length && e.getBoundingClientRect().width > 1;
  if (document.documentElement.scrollWidth > W + 1) out.push({ kind: 'page scrolls sideways', what: location.pathname + location.hash, info: document.documentElement.scrollWidth + ' > ' + W });
  const scrolls = e => { for (let p = e.parentElement; p; p = p.parentElement) { const o = getComputedStyle(p); if (/(auto|scroll)/.test(o.overflowX) && p.scrollWidth > p.clientWidth + 1) return true } return false };
  const controls = [...document.querySelectorAll('button,a[href],input:not([type=hidden]),select,textarea,summary,label.btn')].filter(e => shown(e) && !e.matches('.skip,input.vh'))   /* keyboard-only */;
  const y0 = scrollY;
  for (const e of controls) {
    let r = e.getBoundingClientRect();
    if ((r.left < -1 || r.right > W + 1) && !scrolls(e)) add('off the side of the screen', e, Math.round(r.left) + '..' + Math.round(r.right));
    const cs = getComputedStyle(e);
    const words = [...e.children].some(c => c.matches('img,.ico')) ? [...e.children].filter(c => c.textContent.trim() && !c.matches('.ico')) : null;      // a picture may run under its frame, words may not
    if (e.scrollWidth > e.clientWidth + 2 && (!words || words.some(c => c.getBoundingClientRect().right > r.right || c.scrollWidth > c.clientWidth + 2)) && /BUTTON|A|LABEL/.test(e.tagName) && cs.display !== 'inline' && cs.overflow !== 'visible') add('text cut off', e, e.scrollWidth + ' > ' + e.clientWidth);
    if (e.tagName === 'SELECT') { const c = document.createElement('canvas').getContext('2d'); c.font = cs.font; const t = c.measureText(e.selectedOptions[0]?.text || '').width; if (t > r.width - parseFloat(cs.paddingLeft) - 16 && r.width < W * .6) add('text cut off', e, Math.round(t) + ' in ' + Math.round(r.width)) }
    if (cs.display !== 'inline' && !/checkbox|radio|range/.test(e.type) && (r.height < (touch ? 40 : 24) || r.width < (touch ? 36 : 20))) add('too small to press', e, Math.round(r.width) + 'x' + Math.round(r.height));
    if (e.matches('dialog *') || !document.querySelector('dialog[open]')) {
      e.scrollIntoView({ block: 'center', behavior: 'instant' }); r = e.getBoundingClientRect();
      if (cs.display === 'inline') r = e.getClientRects()[0] || r;      // a link over two lines: its box also holds its neighbour
      const x = Math.min(W - 2, Math.max(1, r.left + r.width / 2)), y = r.top + Math.min(r.height / 2, 60), hit = document.elementFromPoint(x, y);
      const free = h => h === e || e.contains(h) || h.contains(e) || h.closest('label')?.control === e || h.closest('a,button,label') === e;
      if (hit && y > 0 && y < H && !free(hit)) {      // a part of the page may stay put above it: she would scroll a little further, so look there too
        const clear = [.25, .65, .75, .85].some(at => { const b = e.getBoundingClientRect(); scrollBy({ top: b.top + b.height / 2 - H * at, behavior: 'instant' }); const n = e.getBoundingClientRect(), h = document.elementFromPoint(x, n.top + Math.min(n.height / 2, 60)); return h && free(h) });
        if (!clear) add('covered by something', e, name(hit));
      }
    }
  }
  // Things side by side in one row should share a centre line or a bottom edge.
  for (const row of document.querySelectorAll('.row,.tools,.actions,.vp-local,.vp-areas,header,.bar,.toolbar')) {
    if (!shown(row)) continue;
    const kids = [...row.children].filter(shown).map(e => [e, e.getBoundingClientRect()]).filter(([e]) => /BUTTON|A|SELECT|INPUT|LABEL/.test(e.tagName) && !/absolute|fixed/.test(getComputedStyle(e).position) && !e.closest('.vp-areas'));      // the index tabs of the book are their own row, and the open one stands out
    for (let i = 1; i < kids.length; i++) {
      const [a, p] = kids[i - 1], [b, q] = kids[i];
      if (q.left < p.right - 1) continue;                        // wrapped to a new line
      const mid = Math.abs((p.top + p.bottom) / 2 - (q.top + q.bottom) / 2), low = Math.abs(p.bottom - q.bottom), top = Math.abs(p.top - q.top);
      if (Math.min(mid, low, top) > 3) add('not lined up with its neighbour', b, name(a) + ' centre ' + mid.toFixed(0) + ' bottom ' + low.toFixed(0));
      else if (/BUTTON|A/.test(a.tagName) && a.tagName === b.tagName && Math.abs(p.height - q.height) > 3 && a.className === b.className) add('different height from its neighbour', b, Math.round(p.height) + ' and ' + Math.round(q.height));
    }
  }
  // The last control must clear a fixed bar at the bottom.
  if (!document.querySelector('dialog[open]')) {
    scrollTo(0, 1e6); const last = controls.filter(e => !e.closest('nav') && document.contains(e) && getComputedStyle(e).position !== 'fixed').map(e => [e, e.getBoundingClientRect()]).sort((a, b) => b[1].bottom - a[1].bottom)[0];
    document.querySelectorAll('.pg').forEach(p => p.scrollTop = 1e6);      // on a laptop each page of the book scrolls by itself
    const bar = document.querySelector('nav.vp-areas'), beside = last && bar && last[0].getBoundingClientRect().right <= bar.getBoundingClientRect().left + 1;      // tabs at the side cover nothing that ends before them
    if (last && bar && !beside && getComputedStyle(bar).position === 'fixed' && last[1].bottom > bar.getBoundingClientRect().top + 1 && last[1].top < bar.getBoundingClientRect().bottom) add('hidden behind the bottom menu', last[0]);
  }
  for (const img of document.images) if (shown(img) && img.complete && !img.naturalWidth && img.getAttribute('src')) add('broken picture', img, img.getAttribute('src').slice(0, 80));
  for (const e of document.querySelectorAll('h1,h2,h3,p,span,b,td')) if (shown(e) && !e.children.length && /\b(undefined|NaN|null|\[object)\b/.test(e.textContent)) add('raw value on screen', e);
  scrollTo(0, y0); return out;
};
