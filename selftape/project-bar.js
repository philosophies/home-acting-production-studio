// Shared project context bar (Phase 6.3). Optional: with no project chosen it shows nothing and does nothing.
// A project is chosen by following a Projects page link that carries ?project=<id>; it is remembered for this
// browser tab only (sessionStorage) and can be left at any time. The bar never creates, uploads or renders
// anything: "Add" links the item on screen to the project, by ID, only when pressed.
// Pages describe their current item with window.vpItem = () => ({kind, ref}) | null and announce changes with
// document.dispatchEvent(new Event('vp-item')); hash changes are picked up automatically.
(() => {
  const KEY = 'vpProject', PID = /^[a-f0-9]{32}$/;
  const NOUN = {scene: 'scene', take: 'take', make: 'cartoon', edit: 'edit', export: 'export'};
  const store = {
    get: () => { try { return sessionStorage.getItem(KEY) } catch { return null } },
    set: v => { try { v ? sessionStorage.setItem(KEY, v) : sessionStorage.removeItem(KEY) } catch {} },
  };
  let notice = '', project = null, message = '', busy = false;

  // Take ?project= from the address, then remove it so refresh, back and bookmarks stay clean.
  const params = new URLSearchParams(location.search);
  if (params.has('project')) {
    const id = params.get('project');
    if (PID.test(id)) store.set(id); else { store.set(null); notice = 'That project link isn’t valid, so no project was chosen.'; }
    params.delete('project');
    const q = params.toString();
    history.replaceState(history.state, '', location.pathname + (q ? '?' + q : '') + location.hash);
  }

  const css = document.createElement('style');
  css.textContent = '.vp-pbar{position:relative;display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;' +
    'padding:6px 12px;background:var(--c-panel-2,#2a2238);color:var(--c-ink,#f6f1ff);border-bottom:2px solid var(--c-accent,#f0c98a);font:15px/1.4 system-ui,sans-serif}' +
    '.vp-pbar[hidden]{display:none}' +
    '.vp-pbar a,.vp-pbar button{display:inline-flex;align-items:center;min-height:44px;font:inherit;color:var(--c-link,#f0c98a)}' +
    '.vp-pbar button{background:transparent;border:1px solid var(--c-line,#6d5d86);border-radius:8px;padding:0 12px;cursor:pointer}' +
    '.vp-pbar button.vp-add{background:var(--c-accent,#f0c98a);color:var(--c-accent-ink,#211709);border-color:var(--c-accent,#f0c98a);font-weight:700}' +
    '.vp-pbar button:disabled{opacity:.6;cursor:default}.vp-pbar .vp-msg{flex-basis:100%;margin:0}' +
    '.vp-pbar a:focus-visible,.vp-pbar button:focus-visible{outline:3px solid var(--c-accent-2,#f0c98a);outline-offset:2px}';
  const bar = document.createElement('div');
  bar.className = 'vp-pbar';
  bar.setAttribute('role', 'region');
  bar.setAttribute('aria-label', 'Project');
  bar.hidden = true;
  const el = (tag, text, cls) => { const n = document.createElement(tag); if (text != null) n.textContent = text; if (cls) n.className = cls; return n };

  function item() {
    try { const it = window.vpItem?.(); return it && NOUN[it.kind] && typeof it.ref === 'string' ? it : null } catch { return null }
  }
  const linked = it => project && project.links.some(l => !l.missing && l.kind === it.kind && l.ref === it.ref);

  function render() {
    if(document.body.dataset){
      const scope=project?.record.workspace;
      document.body.dataset.workspace=scope||'';
      document.querySelectorAll?.('#projectCards [data-project]').forEach(card=>{
        card.hidden=['friends','casting'].includes(scope)&&card.dataset.project!==project.id
      })
    }
    bar.replaceChildren();
    if (!project && !notice) { bar.hidden = true; return }
    bar.hidden = false;
    if (project) {
      const name = el('span'); name.append('Project: ', el('b', project.record.title));
      const back = el('a', '← Back to project'); back.href = '/projects#' + project.id;
      const change=el('a','Switch project'); change.href='/projects';
      bar.append(name, back, change);
      const it = item();
      if (it && (project.record.workspace!=='casting'||['scene','take'].includes(it.kind))) {
        if (linked(it)) bar.append(el('span', `✓ This ${NOUN[it.kind]} is in the project`));
        else {
          const add = el('button', `Add this ${NOUN[it.kind]} to the project`, 'vp-add');
          add.type = 'button'; add.disabled = busy; add.onclick = () => addItem(it); bar.append(add);
        }
      }
      const leave = el('button', 'Leave project'); leave.type = 'button';
      leave.setAttribute('aria-label', 'Stop working on ' + project.record.title);
      leave.onclick = () => { store.set(null); project = null; message = ''; notice = ''; render(); scopeChanged() };
      bar.append(leave);
    }
    const text = message || notice;
    if (text) { const p = el('p', text, 'vp-msg'); p.setAttribute('role', 'status'); bar.append(p) }
  }

  async function load(id) {
    let r;
    try { r = await fetch('/api/productions/' + id) } catch { return {error: 'The Studio isn’t answering, so the project couldn’t be checked.'} }
    if (r.status === 404) return {gone: true};
    if (!r.ok) return {error: 'The project couldn’t be loaded right now.'};
    return {project: await r.json()};
  }

  async function addItem(it) {
    if (busy || !project) return;
    if (project.record?.workspace === 'casting') {
      // A casting link is permanent, so it is asked in the Studio's own dialog. Busy while it is open: no second dialog.
      busy = true; render();
      let choice;
      try {
        choice = await ask({title: 'Reserve it for casting?', save: 'Reserve and link', stay: 'Not now', careful: true,
          body: `Linking this ${NOUN[it.kind] || 'item'} to “${project.record.title}” reserves it for casting, together with its scene and every take of that scene. ` +
            'Unlinking it later won’t free them for creative projects. A grown-up can undo the reservation from the Projects page.'});
      } finally { busy = false; render() }
      if (choice !== 'save') return 'declined';
      if (!project) return;
    }
    busy = true; message = ''; render();
    try {
      for (let attempt = 0; attempt < 2; attempt++) {
        const got = await load(project.id);
        if (got.gone) { store.set(null); project = null; notice = 'That project isn’t here any more.'; return }
        if (got.error) { message = got.error; return }
        project = got.project;
        if (linked(it)) { message = 'Already in the project.'; return }
        const record = {...project.record, links: [...project.links.map(({kind, ref, note}) => ({kind, ref, note})), {kind: it.kind, ref: it.ref, note: ''}]};
        let r;
        try {
          r = await fetch('/api/productions/save', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Studio-Productions': '1'},
            body: JSON.stringify({id: project.id, revision: project.revision, record})});
        } catch { message = 'The Studio isn’t answering. Nothing was added.'; return }
        if (r.status === 409) continue;   // someone else saved first: reload and add again
        const data = await r.json().catch(() => ({}));
        if (!r.ok) { message = data.error || 'Not added.'; return }
        const fresh = await load(project.id);
        if (fresh.project) { project = fresh.project; remember(); scopeChanged() }
        message = `Added to “${project.record.title}”.`;
        return;
      }
      message = 'The project kept changing in another tab. Try again.';
    } finally { busy = false; render() }
  }

  // The Studio's looks (studio.css). The choice is kept on this device in the vp_look and vp_fx cookies, which each
  // page's <head> reads before it draws; a localStorage note tells other open tabs to follow. Only the appearance
  // changes, never the work.
  const LOOKS = [   // name in the cookie, name on screen, three colours, groups
    ['prompt_book', 'Prompt Book', '#1b2d5a', '#fafbf8', '#ffe56b', 'Light'],
    ['studio', 'Studio', '#1b1820', '#24202b', '#ffd58a', 'Dark'],
    ['unicorn', 'Unicorn', '#fcebf4', '#cdb6ff', '#8a2b72', 'Light'],
    ['magick', 'Magick', '#0d0a17', '#a77bff', '#e5c158', 'Dark'],
    ['punk', 'Punk zine', '#111114', '#f4efe6', '#ff1e42', 'Dark Bold'],
    ['whimsy', 'Whimsy', '#fff4dc', '#1a6d8f', '#c2410c', 'Light'],
    ['plush_unicorn', 'Plush Unicorn Coquette', '#FCEEF5', '#FFFDF9', '#7A2865', 'Light'],
    ['spider_punk_cinema', 'Spider-Punk Cinema Zine', '#111114', '#F4EFE6', '#FF1E42', 'Dark Bold'],
    ['spider_punk', 'Spider-Punk Zine', '#121215', '#1A1A20', '#FF1E42', 'Dark Bold'],
    ['dark_magick', 'Celestial Dark Magick', '#0E0B16', '#1B1429', '#E5C158', 'Dark'],
    ['solstice_celestial', 'Solstice Sun & Moon', '#071326', '#0E203D', '#F0C46C', 'Dark'],
    ['rosewater_curtain', 'Rosewater Curtain', '#F7E9EE', '#FFFCFD', '#8C3B62', 'Light'],
    ['sacred_reel_flame', 'Sacred Reel Flame', '#0B1C24', '#132B36', '#E5CA8F', 'Dark'],
    ['storybook_ticket', 'Storybook Ticket', '#F4EAD5', '#FFFDF7', '#1A3A5C', 'Light'],
    ['deco_aperture', 'Deco Aperture', '#080D1C', '#101830', '#DFC077', 'Dark'],
    ['lantern_rainbow', 'Lantern Rainbow', '#FFF5E0', '#FFFFFF', '#C4660E', 'Light Bold'],
    ['clapper_laurel', 'Clapperboard Laurel', '#101D2B', '#192B3D', '#E09887', 'Dark'],
    ['spotlight_gem', 'Spotlight Gem', '#0B0D29', '#151845', '#F3CB63', 'Dark'],
    ['pastel_reel_plush', 'Pastel Reel Plush', '#EFE9FA', '#FCFAFF', '#6D39A8', 'Light'],
    ['varsity_megaphone', 'Varsity Megaphone', '#EEF1F8', '#FFFFFF', '#582B73', 'Light'],
    ['velvet_curtain_punk', 'Velvet Curtain Punk', '#1A0E17', '#F7EDF2', '#D91E63', 'Dark Bold'],
    ['solstice_halftone', 'Solstice Halftone', '#081224', '#0F1F3B', '#FFE600', 'Dark Bold'],
    ['lantern_holo_plush', 'Lantern Holo Plush', '#FFDFF0', '#FFFDFB', '#B8297A', 'Light'],
    ['aperture_acid_zine', 'Aperture Acid Zine', '#06070B', '#10121C', '#FFE600', 'Dark Bold'],
    ['varsity_plush_crest', 'Varsity Plush Crest', '#F1E8FF', '#FFFFFF', '#582B73', 'Light'],
    ['spotlight_crimson_zine', 'Spotlight Crimson Zine', '#0B0D24', '#F4EFE6', '#FF1E42', 'Dark Bold'],
    ['vibranium_pulse', 'Vibranium Pulse', '#090811', '#171425', '#c598ff', 'Dark Bold'],
    ['dora_milaje', 'Dora Milaje', '#24090c', '#57131b', '#ffcd68', 'Dark Bold'],
    ['mangrove_matinee', 'Mangrove Matinee', '#d4e9da', '#f9fff4', '#075545', 'Light'],
    ['analog_sunset', 'Analog Sunset', '#31182e', '#47223b', '#ffaa76', 'Dark Bold'],
    ['blueprint_stage', 'Blueprint Stage', '#092d60', '#103e77', '#91edff', 'Dark Bold'],
    ['cherry_soda', 'Cherry Soda', '#ffe0d7', '#fff9ec', '#a40836', 'Light Bold'],
    ['silver_screen', 'Silver Screen', '#181818', '#262626', '#eeeeee', 'Dark'],
    ['desert_drive_in', 'Desert Drive-In', '#f4d6af', '#fff6dc', '#8b331b', 'Light'],
    ['laser_tag', 'Laser Tag', '#081710', '#10241e', '#c0ff46', 'Dark Bold'],
    ['porcelain_tide', 'Porcelain Tide', '#daeaf7', '#fdfdff', '#234597', 'Light']];
  const prefs = {
    get: k => { try { return (new RegExp('(?:^|; )' + k + '=(\\w+)').exec(document.cookie) || [])[1] || null } catch { return null } },
    set: (k, v) => {
      try { document.cookie = `${k}=${v};path=/;max-age=31536000;SameSite=Lax` } catch {}
      try { localStorage.setItem('vp.lookChanged', `${Date.now()} ${k}=${v}`) } catch {}
    },
  };
  const root = document.documentElement || {dataset: {}};   // the tests' stand-in document has none
  const applyLook = (look, fx) => {
    if (look) root.dataset.look = LOOKS.some(l => l[0] === look) ? look : 'prompt_book';
    if (fx) root.dataset.fx = fx === 'off' ? 'off' : 'on';
  };
  applyLook(root.dataset.look || 'prompt_book', root.dataset.fx || 'on');
  // The note says what was chosen: the cookie can still be the old one here when the note arrives.
  window.addEventListener('storage', e => { if (e.key !== 'vp.lookChanged') return; const [, k, v] = / (vp_look|vp_fx)=(\w+)$/.exec(e.newValue || '') || []; if (k) applyLook(k === 'vp_look' ? v : null, k === 'vp_fx' ? v : null) });
  // Favorites and recent looks, kept on this device.
  function lookList(name, next) {
    const key = 'vp.look' + name;
    if (next) { try { localStorage.setItem(key, JSON.stringify(next)) } catch {} return next }
    try { return JSON.parse(localStorage.getItem(key) || '[]').filter(id => LOOKS.some(l => l[0] === id)) } catch { return [] }
  }
  function lookPicker() {
    const d = el('dialog', null, 'vp-look-pop');
    d.setAttribute('aria-labelledby', 'vp-look-title');
    const h = el('h2', 'Choose your look'); h.id = 'vp-look-title';
    const find = el('input'); find.type = 'search'; find.placeholder = 'Search looks'; find.setAttribute('aria-label', 'Search looks');
    const group = el('select'); group.setAttribute('aria-label', 'Show');
    for (const g of ['All', 'Favorites', 'Recent', 'Light', 'Dark', 'Bold']) group.append(el('option', g));
    const bar = el('div', null, 'vp-look-find'); bar.append(find, group);
    const grid = el('div', null, 'vp-look-grid'), count = el('span'); count.setAttribute('role', 'status');
    let stars = lookList('Stars'), recent = lookList('Recent');
    const draw = () => {
      const q = find.value.trim().toLowerCase(), g = group.value;
      const shown = (g === 'Recent' ? recent.map(id => LOOKS.find(l => l[0] === id)) : LOOKS)
        .filter(l => (g === 'All' || g === 'Recent' || (g === 'Favorites' ? stars.includes(l[0]) : l[5].split(' ').includes(g))) && l[1].toLowerCase().includes(q));
      count.textContent = `${shown.length} of ${LOOKS.length}`;
      grid.replaceChildren(...shown.map(([id, name, a, b2, c]) => {
        const b = el('button', name); b.type = 'button'; b.dataset.look = id;
        b.setAttribute('aria-pressed', String(root.dataset.look === id));
        const swatch = el('i'); swatch.setAttribute('aria-hidden', 'true');
        swatch.style.background = `linear-gradient(115deg,${a} 33%,${b2} 33% 66%,${c} 66%)`; b.prepend(swatch);
        b.onclick = () => {
          applyLook(id); prefs.set('vp_look', id); recent = lookList('Recent', [id, ...recent.filter(x => x !== id)].slice(0, 6));
          for (const x of grid.querySelectorAll('[data-look]')) x.setAttribute('aria-pressed', String(x.dataset.look === id));
        };
        const star = el('button', null, 'vp-star'); star.type = 'button'; star.setAttribute('aria-label', 'Favorite ' + name);
        const mark = () => { const on = stars.includes(id); star.textContent = on ? '★' : '☆'; star.setAttribute('aria-pressed', String(on)) };
        star.onclick = () => { stars = lookList('Stars', stars.includes(id) ? stars.filter(x => x !== id) : [...stars, id]); mark() };
        mark();
        const item = el('div', null, 'vp-look-item'); item.append(b, star);
        return item;
      }));
      if (!shown.length) grid.append(el('p', q ? 'No matches. Try another name.' : g === 'Favorites' ? 'Tap a star to keep a favorite here.' : 'The looks you choose will appear here.'));
    };
    find.oninput = group.onchange = () => { draw(); grid.scrollTop = 0 };
    const fx = el('button'); fx.type = 'button'; fx.className = 'vp-fx';
    const fxLabel = () => { const on = root.dataset.fx !== 'off'; fx.textContent = 'Motion: ' + (on ? 'on' : 'off'); fx.setAttribute('aria-pressed', String(on)) };
    fx.onclick = () => { const v = root.dataset.fx === 'off' ? 'on' : 'off'; applyLook(null, v); prefs.set('vp_fx', v); fxLabel() };
    const done = el('button', 'Done', 'go primary'); done.type = 'button'; done.onclick = () => { d.close?.(); d.remove() };
    const row = el('div', null, 'vp-look-row'); row.append(fx, count, done);
    d.append(h, el('p', 'Changes every Studio page on this device. Your work stays the same.'), bar, grid, row);
    d.addEventListener('close', () => d.remove());
    document.body.append(d); draw(); fxLabel();
    if (d.showModal) d.showModal(); else d.setAttribute('open', '');
    grid.querySelector('[data-look][aria-pressed="true"]')?.focus();
  }

  // What the studio computers are working on, on every page: how far along, about how long, and a notice when it is ready.
  // The main page already asks for the job list and shares it (vp-jobs); other pages ask here.
  const clock = s => { s = Math.max(0, Math.round(s)); if (s >= 60) s = Math.round(s / 10) * 10; return s < 60 ? `${s} s` : s < 600 && s % 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${Math.round(s / 360) / 10} hours` };
  let jobsNow = null, jobsAt = 0;
  const goneBy = r => (r.gone_s || 0) + (Date.now() - jobsAt) / 1000;
  window.vpTime = (r, state) => {
    if (!r.usual_s) return state === 'running' ? `${clock(goneBy(r))} so far` : '';
    if (state !== 'running') { const w = startsIn(r); return (w > 20 ? `starts in about ${clock(w)}, then ` : '') + `takes about ${clock(r.usual_s)}${w > 20 ? '' : ' once it starts'}` }
    const gone = goneBy(r), left = howFar(r).left;
    return `${clock(gone)} so far, ` + (left > 5 ? `about ${clock(left)} left` : gone < r.usual_s * 1.5 + 20 ? 'almost done' : 'taking longer than usual, still working');
  };
  const rowsOf = (j, st) => [...(j?.here?.[st] || []).map(r => ({...r, on: 'here'})), ...(j?.rog?.[st] || []).map(r => ({...r, on: 'rog'}))];
  // How far a job is, from 0 to 1. A job that says "2 of 5" is somewhere in its second fifth; its speed so far corrects the usual time.
  function howFar(r) {
    const gone = goneBy(r), usual = r.usual_s || 60, [done, step, at] = r.part || [0, 1, 0];
    const total = done && at ? at + (1 - done) * (at + (1 - done) * usual) : usual;
    const p = Math.max(done, Math.min(done + step * .97, gone / Math.max(1, total), .97));
    return {p, left: r.part ? Math.max(0, Math.max(total - gone, (1 - done - step) * total)) : total - gone};
  }
  // Each computer does its own line, one job at a time. Null: nobody can say (Dad's Laptop isn't free yet).
  function startsIn(r) {
    const run = rowsOf(jobsNow, 'running'), wait = rowsOf(jobsNow, 'waiting'), q = jobsNow?.rog || {}, on = r.on || (wait.find(x => x.id === r.id) || {}).on;
    if (on === 'rog' && !q.run_now && !(q.running || []).length) return null;
    const busy = o => run.filter(x => x.on === o).reduce((n, x) => n + Math.max(5, howFar(x).left), 0);
    let t = busy(on);
    for (const x of wait) {
      if (x.id === r.id) break;
      if (x.on === on && !x.held) t += x.usual_s || 60;
    }
    if (r.held) {                                                  // it follows a job on Dad's Laptop
      const first = rowsOf(jobsNow, 'running').find(x => x.id === r.held), line = wait.find(x => x.id === r.held);
      const until = first ? howFar(first).left : line ? startsIn(line) === null ? null : startsIn(line) + (line.usual_s || 60) : 0;
      return until === null ? null : Math.max(t, until);
    }
    return t;
  }
  window.vpFar = r => howFar(r).p;
  window.vpJobTime = (kind, open) => { const r = rowsOf(jobsNow, 'running').find(r => r.kind === kind && r.open === open); return r ? window.vpTime(r, 'running') : '' };
  function jobBar(after) {
    const KEEP = 'vp.jobs', box = el('div', null, 'vp-jobs'), now = el('div', null, 'vp-job-now'), news = el('div', null, 'vp-job-news');
    news.setAttribute('role', 'status'); box.append(news, now); const askBox = el('div', null, 'vp-laptop'); askBox.setAttribute('role', 'status'); document.body.append(askBox); (after.closest('.vp-academy-top,header') || after).after(box);
    if (window.ResizeObserver) new ResizeObserver(() => dispatchEvent(new Event('resize'))).observe(box);      // Studio Edit fits its picture into what is left
    document.head.append(el('style', `.vp-jobs{max-width:1100px;margin:0 auto;font:15px/1.4 system-ui,sans-serif}.vp-jobs>div>div{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center;margin:4px 10px;padding:6px 12px;border:1px solid var(--c-line,#6d5d86);border-radius:10px;background:var(--c-panel,#2a2238);color:var(--c-ink,#f6f1ff);overflow-wrap:anywhere}
      .vp-job-news>div{border-left:5px solid var(--c-accent,#f0c98a)!important}.vp-jobs a,.vp-jobs button{display:inline-flex;align-items:center;min-height:44px;color:var(--c-link,#f0c98a);font:inherit}body.laptop .vp-jobs{display:flex;max-width:none;margin:0 6px}body.laptop .vp-jobs>div{flex:1 1 0;min-width:0}body.laptop .vp-jobs>div:empty,body.laptop .vp-job-news>div:nth-child(n+2){display:none}body.laptop .vp-jobs>div>div{flex-wrap:nowrap;white-space:nowrap;padding:0 12px;margin:3px 10px;gap:0 12px}body.laptop .vp-jobs :is(b,span){overflow:hidden;text-overflow:ellipsis;min-width:0}body.laptop .vp-jobs :is(a,button,progress){flex:none}body.laptop .vp-jobs :is(a,button){min-height:32px}.vp-jobs button{background:none;border:0;box-shadow:none;cursor:pointer;padding:0 8px}
      .vp-laptop{position:fixed;z-index:70;right:14px;bottom:calc(14px + env(safe-area-inset-bottom));width:min(400px,calc(100vw - 28px))}.vp-laptop:empty{display:none}
      .vp-laptop>div{box-sizing:border-box;padding:12px 14px;border:2px solid var(--c-accent,#f0c98a);border-radius:12px;background:var(--c-panel,#2a2238);color:var(--c-ink,#f6f1ff);box-shadow:0 8px 30px #0008;font:15px/1.4 system-ui,sans-serif;overflow-wrap:anywhere}
      .vp-laptop p{margin:4px 0 8px}.vp-laptop .vp-row{display:flex;flex-wrap:wrap;gap:8px}.vp-laptop button{min-height:44px;padding:0 14px;border:1px solid var(--c-line,#6d5d86);border-radius:10px;background:var(--c-panel,transparent);color:var(--c-ink,#f6f1ff);font:600 15px system-ui,sans-serif;cursor:pointer}
      .vp-laptop .vp-start{background:var(--c-accent,#f0c98a);color:var(--c-accent-ink,#211709)}.vp-laptop button:focus-visible{outline:3px solid var(--c-accent-2,#f0c98a);outline-offset:2px}
      @media(max-width:710px){.vp-laptop{bottom:calc(72px + env(safe-area-inset-bottom))}}
      .vp-jobs>div>.vp-foot{padding:0 12px;border:0;background:none;color:var(--c-page-ink,inherit)}.vp-jobs .vp-wait{opacity:.85}
      .vp-jobs progress{width:110px;height:8px;accent-color:var(--c-accent,#f0c98a)}`));
    let mem = {active: {}, news: [], asks: []}; try { mem = {...mem, ...JSON.parse(localStorage.getItem(KEEP) || '{}')} } catch {}
    const save = () => { try { localStorage.setItem(KEEP, JSON.stringify(mem)) } catch {} };
    const quiet = () => ['friends', 'casting', 'loading'].includes(document.body.dataset.workspace || '');   // others may be watching: no names
    const home = () => location.pathname === '/' && /^(#home|#activity|)$/.test(location.hash);
    let openAll = false;
    function why(r) {
      const q = jobsNow.rog || {};
      if (r.on === 'here') return r.held ? 'after Dad’s Laptop has done its part' : 'next on the Family Desktop';
      return q.run_now ? 'Dad’s Laptop is starting it' : !q.rog_seen ? 'needs Dad’s Laptop to be on, at home and plugged in' : q.rog_ac === false ? 'needs Dad’s Laptop to be plugged in' : 'starts when nobody has used Dad’s Laptop for 10 minutes';
    }
    function lamps() {
      const at = new Set(quiet() ? [] : rowsOf(jobsNow, 'running').map(r => /#(project|make|library)/.test(r.open || '') ? 2 : /#(take|scene)/.test(r.open || '') ? 1 : /^\/edit/.test(r.open || '') ? 3 : -1));
      document.querySelectorAll('nav.vp-areas a').forEach((a, i) => { if (at.has(i)) { a.dataset.lamp = ''; a.title = 'The Studio is working on something here' } else if ('lamp' in a.dataset) { delete a.dataset.lamp; a.removeAttribute('title') } });
    }
    // Nothing is redrawn under her finger: a button that is replaced between down and up never hears the press.
    let held = false, letGo = 0; const queued = new Set();
    addEventListener('pointerdown', () => { clearTimeout(letGo); held = true }, true);
    for (const e of ['pointerup', 'pointercancel']) addEventListener(e, () => { clearTimeout(letGo); letGo = setTimeout(() => { held = false }, 60) }, true);      // the click comes just after
    addEventListener('click', () => { clearTimeout(letGo); held = false }, true);      // heard: what it changes shows at once
    addEventListener('pointermove', e => { if (held && !e.buttons) held = false }, true);      // let go outside the window
    const afterPress = paint => { if (queued.has(paint)) return; queued.add(paint); const go = () => { if (held) return setTimeout(go, 60); queued.delete(paint); paint() }; setTimeout(go, 60) };
    function paintNow() {
      if (held) return afterPress(paintNow);
      lamps();
      const run = rowsOf(jobsNow, 'running'), wait = rowsOf(jobsNow, 'waiting');
      if (home() || !run.length && !wait.length) return void (now.childNodes.length && now.replaceChildren());
      // One line and one bar for each job: everything being worked on, then the line in order. The first four, unless she opens the rest.
      const all = [...run.map(r => [r, true]), ...wait.map(r => [r, false])], hide = quiet(), shown = all.slice(0, openAll ? 99 : document.body.classList.contains('laptop') ? 1 : Math.max(run.length, all.length > 4 ? 3 : 4));      // Studio Edit on a laptop needs the height for the picture
      const nth = r => { const same = wait.filter(x => x.on === r.on && !x.held); return same.indexOf(r) + 1 };
      const rows = shown.map(([r, on]) => {
        const line = el('div', null, on ? 'vp-on' : 'vp-wait'); line.dataset.job = r.id;
        line.append(el('b', hide ? (on ? 'The Studio is working' : 'Waiting') : (on ? 'Working on ' : 'Waiting: ') + (r.show || r.label)));
        const p = el('progress'); p.max = 100; p.value = on ? Math.round(howFar(r).p * 1000) / 10 : 0; p.setAttribute('aria-label', on ? 'Progress' : 'Not started'); line.append(p); line.title = line.firstChild.textContent;
        const where = r.on === 'rog' ? 'Dad’s Laptop' : 'the Family Desktop', at = nth(r);
        line.append(el('span', on ? (r.part && r.part[1] < 1 ? `part ${Math.round(r.part[0] / r.part[1]) + 1} of ${Math.round(1 / r.part[1])} · ` : '') + window.vpTime(r, 'running') + (hide ? '' : ' · on ' + where)
          : window.vpTime(r, 'waiting') + ' · ' + (at > 1 ? `number ${at} in line on ${where}` : why(r))));
        return line });
      const foot = el('div', null, 'vp-foot');
      if (all.length > shown.length || openAll && all.length > (document.body.classList.contains('laptop') ? 1 : 4)) { const b = el('button', openAll ? 'Show fewer' : `Show ${all.length - shown.length} more`); b.type = 'button'; b.dataset.more = ''; b.onclick = () => { openAll = !openAll; paintNow() }; foot.append(b) }
      if (!hide) { const a = el('a', 'See all'); a.href = '/#activity'; foot.append(a) }
      if (foot.childNodes.length) (rows.length === 1 ? rows[0] : foot).append(...(rows.length === 1 ? [...foot.childNodes] : []));
      const next = rows.length === 1 ? rows : [...rows, ...(foot.childNodes.length ? [foot] : [])];
      const had = now.contains(document.activeElement) ? document.activeElement.tagName : ''; now.replaceChildren(...next); if (had) now.querySelector(had)?.focus();
    }
    function paintNews() {
      if (held) return afterPress(paintNews);
      const card = n => !n.bad && /^\/#take\//.test(n.open || '');      // three at a time: a finished film comes before the check cards of its clips
      news.replaceChildren(...[...mem.news.filter(card), ...mem.news.filter(n => !card(n))].slice(-3).reverse().map(n => {
        const d = el('div'), hide = quiet(), x = el('button', 'Dismiss'); x.type = 'button';
        const drop = () => { mem.news = mem.news.filter(m => m.id !== n.id); save(); paintNews() };
        x.onclick = drop;
        d.append(el('b', hide ? (n.bad ? 'Something needs a look' : 'Something is ready') : (n.bad ? 'Needs a look: ' : 'Ready: ') + n.label));
        if (!hide) { const a = el('a', n.bad ? 'See why' : 'Open it'); a.href = n.bad ? '/#activity' : n.open || '/#activity'; a.addEventListener('click', drop); d.append(a) }
        d.append(x); return d }));
    }
    // Something was just sent to Dad's Laptop: said on whatever page she is on, with a button to start it now instead of when nobody is using it.
    let asked = '', told = '';
    function paintAsk() {
      if (held) return afterPress(paintAsk);
      const q = jobsNow?.rog || {}, line = q.waiting || [], mine = line.filter(r => mem.asks.includes(r.id)), rn = q.run_now;
      const upto = Math.max(-1, ...mine.map(r => line.indexOf(r))) + 1, going = rn && (rn.left == null || rn.left >= upto + (q.running || []).length);
      if (!mine.length) { told = ''; document.body.style.marginBottom = ''; return void askBox.replaceChildren() }
      const key = JSON.stringify([mine.map(r => r.id), upto, going, q.rog_seen, q.rog_ac, asked, quiet()]);
      if (key === told) return; told = key;                       // drawn again only when it says something else: a button must not move away under her
      const d = el('div'), row = el('div', null, 'vp-row'), ready = q.rog_seen && q.rog_ac !== false;
      d.append(el('b', quiet() ? 'Sent to Dad’s Laptop' : mine.length > 1 ? `${mine.length} jobs are waiting for Dad’s Laptop` : `Sent to Dad’s Laptop: ${mine[0].show || mine[0].label}`));
      d.append(el('p', asked && !going ? asked : (going ? (ready ? 'Dad’s Laptop is starting it.' : 'It starts by itself') : ready ? 'It starts when nobody has used that computer for 10 minutes. You can start it now, but it will be slow for anyone using it.' : 'It starts by itself') +
        (ready ? '' : !q.rog_seen ? ' once Dad’s Laptop is on, at home and plugged in.' : ' once Dad’s Laptop is plugged in.') + (!going && upto > mine.length ? ` ${upto - mine.length} other${upto - mine.length > 1 ? 's' : ''} in line go${upto - mine.length > 1 ? '' : 'es'} first.` : '')));
      if (!going) {
        const b = el('button', 'Start it now', 'vp-start'); b.type = 'button'; row.append(b);
        b.onclick = async () => {
          b.disabled = true; b.textContent = 'Starting…';
          let r, x = {}; try { r = await fetch('/api/jobs/run-now', {method: 'POST', body: JSON.stringify({jobs: upto > 20 ? 'all' : upto + (q.running || []).length})}); x = await r.json() } catch {}
          asked = r?.ok ? '' : x.error || 'The Studio didn’t answer. Try again.'; told = ''; await refresh(); paintAsk();
        };
      }
      const no = el('button', going ? 'OK' : 'It can wait'); no.type = 'button';
      no.onclick = () => { mem.asks = []; asked = ''; save(); paintAsk() }; row.append(no); d.append(row); askBox.replaceChildren(d);
      document.body.style.marginBottom = d.offsetHeight + 24 + 'px';     // the page can be scrolled until its last button is clear of this
    }
    const refresh = async () => { try { const r = await fetch('/api/jobs'); if (r.ok) got(await r.json()) } catch {} };
    // The sign-in ran out while this page was open. Reloading would lose what was just typed, so the PIN gets a tab of its own.
    let signBox = null;
    const signedOut = yes => {
      if (!yes) { signBox?.remove(); signBox = null; return }
      if (signBox) return;
      signBox = el('div', '', 'vp-signin'); signBox.setAttribute('role', 'alert');
      signBox.style.cssText = 'position:sticky;top:0;z-index:60;background:#ffd58a;color:#1b1820;padding:10px 14px;text-align:center;font:600 16px/1.4 system-ui';
      const a = el('a', 'Enter the PIN in a new tab'); a.href = '/login'; a.target = '_blank'; a.style.cssText = 'color:inherit;display:inline-block;padding:10px 4px';
      signBox.append('This device has to sign in again. Keep this page open: your words stay here. ', a); document.body.prepend(signBox);
    };
    addEventListener('focus', () => { if (signBox) refresh() });       // back from the other tab
    const send = window.fetch;
    window.fetch = async (...a) => {                              // the answer to a request says when it went to Dad's Laptop
      const r = await send(...a);
      if (String(a[0]).startsWith('/api/')) signedOut(r.status === 401);
      if (r.ok && a[1]?.method && a[1].method !== 'GET') r.clone().json().then(d => {
        if (d?.where === 'rog' && d.id) { asked = ''; mem.asks = [...mem.asks.filter(i => i !== d.id), d.id].slice(-30); save(); refresh() }
        else if (d?.where && d.where !== 'sandbox' && d.id) { mem.active[d.id] = {label: d.show || d.label || ''}; save(); refresh() }      // done before anybody looked? It is still said
        else if (d?.cleared != null) { mem.news = mem.news.filter(n => n.bad); save(); paintNews() }
      }).catch(() => {});
      return r;
    };
    function got(j) {
      jobsNow = j; jobsAt = Date.now();
      const live = [...rowsOf(j, 'running'), ...rowsOf(j, 'waiting')], ids = new Set(live.map(r => r.id)), over = new Map();
      for (const r of [...(j.here?.done || []), ...(j.rog?.finished || [])]) over.set(r.id, {...r, bad: false});
      for (const r of [...(j.here?.failed || []), ...(j.rog?.failed || [])]) over.set(r.id, {...r, bad: true});
      let fresh = false;
      const lined = j.rog?.waiting || [];                         // sent from somewhere that doesn't answer with it, a moment ago
      for (const r of lined) if (!mem.active[r.id] && !mem.asks.includes(r.id) && r.age_s != null && r.age_s < 90) mem.asks.push(r.id);
      if (j.rog?.available) mem.asks = mem.asks.filter(id => lined.some(r => r.id === id));
      for (const [id, a] of Object.entries(mem.active)) {
        if (ids.has(id)) continue;
        const r = over.get(id);
        if (r) { mem.news = [...mem.news.filter(n => n.id !== id && !(n.label === (r.show || r.label) && n.open === r.open)), {id, label: r.show || r.label || a.label, open: r.open, bad: r.bad}].slice(-6); delete mem.active[id]; fresh = true }
        else if ((a.missing = a.missing || Date.now()) < Date.now() - 6e5) delete mem.active[id];      // cancelled
      }
      for (const r of live) mem.active[r.id] = {label: r.show || r.label};
      save(); if (fresh) paintNews(); paintNow(); paintAsk();
    }
    document.addEventListener('vp-jobs', e => got(e.detail));
    document.addEventListener('vp-route', paintNow); document.addEventListener('vp-scope', () => { paintNews(); paintNow(); paintAsk() });
    paintNews(); setInterval(() => jobsNow && !document.hidden && paintNow(), 1000);
    if (location.pathname !== '/') (async function ask() {
      if (!document.hidden) try { const r = await fetch('/api/jobs'); if (r.ok) got(await r.json()) } catch {}
      setTimeout(ask, rowsOf(jobsNow, 'running').length || rowsOf(jobsNow, 'waiting').length ? 8000 : 30000);
    })();
  }

  function activityShell(){
    const nav=document.querySelector?.('nav[aria-label="Studio"]');
    if(!nav)return;
    const style=el('style',`
    nav.vp-areas{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));width:100%;gap:3px;background:var(--c-menu,#26263d);border:var(--c-bw,0) solid var(--c-line,transparent);box-shadow:var(--c-shadow,none);padding:5px;border-radius:min(var(--c-rb,10px) + 4px,26px);box-sizing:border-box}
    nav.vp-areas a,.vp-local a{display:flex;align-items:center;justify-content:center;min-height:44px;box-sizing:border-box;min-width:0;font:600 15px/1.2 system-ui;text-decoration:none;color:var(--c-ink,#f9f6ef);padding:4px;border:none;background:transparent;border-radius:10px}
    nav.vp-areas a[aria-current=page]{background:var(--c-accent-2,#a5e5cd);color:var(--c-accent-2-ink,#162434);border-radius:var(--c-rb,10px)}
    .vp-local{display:flex;gap:10px;flex-wrap:wrap;align-items:center;justify-content:center;padding:0 10px;margin:6px auto;max-width:1100px}
    .vp-local a,.vp-local .vp-look{color:var(--c-page-mute,var(--c-mute,#b7ead9));font-size:14px}.vp-local .vp-look{display:inline-flex;align-items:center;gap:6px;min-height:44px;background:none;border:0;box-shadow:none;padding:4px;font:600 14px/1.2 system-ui;cursor:pointer}.vp-local a[aria-current]{text-decoration:underline;text-underline-offset:4px}
    .vp-local a:focus-visible,.vp-areas a:focus-visible,.vp-local .vp-look:focus-visible{outline:3px solid var(--c-accent-2,#ffc987)}
    .vp-pbar{overflow-wrap:anywhere}
    body:is([data-workspace=friends],[data-workspace=casting],[data-workspace=loading]) .vp-local a[href="/#activity"],
    #projectCards [hidden],body:is([data-workspace=friends],[data-workspace=casting],[data-workspace=loading]) :is(#continue,#homeLeft,#jobList,#recent,#home h3,#learnStatus),
    body[data-workspace=loading] #projectCards{display:none!important}
    @media(max-width:710px){nav.vp-areas{position:fixed!important;inset:auto 0 0!important;margin:0!important;padding:5px 2px calc(6px + env(safe-area-inset-bottom));z-index:20;border-radius:12px 12px 0 0;gap:1px}
    nav.vp-areas a{font-size:clamp(12px,3.5vw,16px);padding:3px 0}body:not(.b-book) :is(main,footer){padding-bottom:calc(82px + env(safe-area-inset-bottom))!important}html{scroll-padding-bottom:90px}}
    `);
    document.head.append(style);
    const local=el('div',null,'vp-local');
    nav.classList.add('vp-areas');
    const desk=nav.closest?.('.vp-academy-top,header');
    if(desk&&!desk.querySelector('h1')){const name=el('a','Home Acting & Production Studio','brand');name.href='/#home';desk.prepend(name)}
    nav.after(local);
    jobBar(local);
    const lookButton=el('button','✦ Look','vp-look');lookButton.type='button';lookButton.setAttribute('aria-haspopup','dialog');lookButton.onclick=lookPicker;
    const routes=[['Studio','/#home'],['Act','/#scenes'],['Cartoons','/#make'],['Edit','/edit'],['Learn','/academy']];
    const link=([label,url],selected)=>{
      const a=el('a',label);a.href=url;
      if(selected)a.setAttribute('aria-current','page');
      return a
    };
    function update(){
      const hash=location.hash.split('/')[0];
      const area=location.pathname==='/edit'?3:location.pathname==='/academy'?4:
        /^#(scene|take)s?$/.test(hash)?1:/^#(make|project|library)$/.test(hash)?2:0;
      nav.replaceChildren(...routes.map((r,i)=>link(r,i===area)));
      const context=area===1?[['Scenes','/#scenes'],['Takes','/#takes']]:
        area===2?[['Stories','/#make'],['Library','/#library']]:[];
      local.replaceChildren(...[...context,['Projects','/projects'],['Activity','/#activity']].map(r=>link(r,r[1]===location.pathname+location.hash)),lookButton);
    }
    update();window.addEventListener('hashchange',update);
    document.addEventListener('vp-route',update);
  }
  function remember(){
    const it=item();
    if(!project||!it||!linked(it)||!['scene','take','make','edit'].includes(it.kind))return;
    try{localStorage.setItem('vp.resume.'+project.id,JSON.stringify({kind:it.kind,ref:it.ref}))}catch{}
    document.dispatchEvent?.(new Event('vp-context'));
  }
  async function start() {
    activityShell();
    if(location.pathname==='/projects')return;
    document.head.append(css);
    document.body.prepend(bar);
    const id = store.get();
    if (id && PID.test(id)) {
      if(document.body.dataset)document.body.dataset.workspace='loading';
      const got = await load(id);
      if (got.project) project = got.project;
      else if (got.gone) { store.set(null); notice = 'That project isn’t here any more, so it was left.' }
      else notice = got.error;
    } else if (id) store.set(null);
    render();remember();scopeChanged();
  }
  // Display scope. In a With friends or Casting project, lists and pickers show only that project's items, plus
  // anything made in this tab while the project was active, so unrelated or private work stays off screen while
  // others are watching. It is a display filter for supervised use, not access control: Leave project shows
  // everything again. Names match without regard to case, like the server's casting checks.
  //   window.vpScope() -> null (show everything) | {loading, message} (not known yet: show nothing) |
  //                       {id, title, workspace, has(kind, ref), take(t)}
  //   window.vpMade(kind, ref) records something made in this tab for the active project.
  const madeKey = id => 'vpMade.' + id, key = (kind, ref) => kind + ':' + String(ref).toLowerCase();
  const madeSet = id => { try { return new Set(JSON.parse(sessionStorage.getItem(madeKey(id))) || []) } catch { return new Set() } };
  window.vpMade = (kind, ref) => {
    const id = store.get();
    if (!id || !PID.test(id) || !NOUN[kind] || typeof ref !== 'string' || !ref) return;
    const s = madeSet(id); s.add(key(kind, ref));
    try { sessionStorage.setItem(madeKey(id), JSON.stringify([...s].slice(-200))) } catch {}
  };
  window.vpMadeIn = id => madeSet(id);
  // For a page's own "Link to this project" offer: whether an item is linked, and the bar's usual add (with the
  // Casting confirmation). vpAdd resolves to 'linked', 'declined' (the confirmation was cancelled) or 'failed'.
  window.vpLinked = (kind, ref) => !!project && linked({kind, ref});
  window.vpAdd = async (kind, ref) => {
    if (!project || !NOUN[kind]) return 'failed';
    if (await addItem({kind, ref}) === 'declined') return 'declined';
    return project && linked({kind, ref}) ? 'linked' : 'failed';
  };
  window.vpScope = () => {
    const id = store.get();
    if (!id || !PID.test(id)) return null;
    if (!project || project.id !== id) return {loading: true, message: notice || 'Checking the project…'};
    const workspace = project.record.workspace;
    if (workspace !== 'friends' && workspace !== 'casting') return null;
    const own = new Set(project.links.filter(l => !l.missing).map(l => key(l.kind, l.ref))), made = madeSet(id);
    const has = (kind, ref) => typeof ref === 'string' && !!ref && (own.has(key(kind, ref)) || made.has(key(kind, ref)));
    return {id, title: project.record.title, workspace, has, take: t => !!t && (has('take', t.id) || has('scene', t.scene))};
  };
  const scopeChanged = () => document.dispatchEvent?.(new Event('vp-scope'));

  // Unsaved work: one Save and continue / Stay here / Discard choice for every page.
  // A page describes its unsaved work with window.vpLeaveGuard = {
  //   pending(): bool        unsaved changes exist
  //   blocked?(): string     a reason leaving must wait (recording, saving in progress); '' when free
  //   autosave?(): bool      try the page's own automatic save first; true if it saved
  //   save(): bool           save everything; true if it saved
  //   discard()              drop the unsaved changes
  //   failed?(): string      why the last save failed
  //   what?(): string        what is unsaved, in plain words
  //   draft?: function|null  downloads a private copy of the draft when a save failed
  // }. window.vpCanLeave() resolves true when it is safe to leave. Nothing leaves while a save is
  // failing unless the person chooses Discard. Links to other pages are checked here; pages check their
  // own hash routes and in-page switches with vpCanLeave().
  const leaveCss = 'dialog.vp-leave{box-sizing:border-box;width:min(460px,calc(100vw - 24px));border:var(--c-bw,0) solid var(--c-line,transparent);border-radius:var(--c-rc,14px);padding:18px;' +
    'background:var(--c-panel,#1e2032);color:var(--c-ink,#f9f6ef);box-shadow:var(--c-shadow,none);font:16px/1.45 system-ui,sans-serif}dialog.vp-leave::backdrop{background:rgba(0,0,0,.6)}' +
    '.vp-leave h2{margin:0 0 6px;font-size:19px}.vp-leave p{margin:0 0 10px}.vp-leave .vp-why{color:var(--c-bad,#ffb4a8)}' +
    '.vp-leave .vp-acts{display:flex;flex-direction:column;gap:8px;margin-top:12px}' +
    '.vp-leave button{min-height:44px;border-radius:10px;padding:0 14px;font:600 16px system-ui,sans-serif;cursor:pointer;border:var(--c-bw,1px) solid var(--c-line,#6d5d86);border-radius:var(--c-rb,10px);box-shadow:var(--c-btn-shadow,none);background:var(--c-panel,transparent);color:var(--c-ink,#f9f6ef)}' +
    '.vp-leave .vp-save{background:var(--c-accent,#a5e5cd);color:var(--c-accent-ink,#162434)}.vp-leave .vp-discard{color:var(--c-bad,#ffb4a8)}' +
    '.vp-leave button:focus-visible{outline:3px solid var(--c-accent-2,#ffc987);outline-offset:2px}' +
    '.vp-leave label{display:block;font-weight:600;margin:0 0 6px}.vp-leave input{box-sizing:border-box;width:100%;min-height:44px;' +
    'border-radius:10px;border:var(--c-bw,1px) solid var(--c-line,#6d5d86);background:var(--c-field,#14151f);color:var(--c-ink,#f9f6ef);font:16px system-ui,sans-serif;padding:0 12px}' +
    '.vp-leave input:focus-visible{outline:3px solid var(--c-accent-2,#ffc987);outline-offset:2px}';
  let leaveStyled = false, leaving = null;
  const sentence = t => /[.!?…]$/.test(t.trim()) ? t.trim() : t.trim() + '.';
  const guard = () => window.vpLeaveGuard || null;
  function ask({title, body, why = '', save = null, discard = null, alt = null, draft = null, stay: stayLabel = 'Stay here', careful = false, field = null}) {
    if (!leaveStyled) { const s = el('style', leaveCss); document.head.append(s); leaveStyled = true }
    return new Promise(resolve => {
      const d = el('dialog', null, 'vp-leave');
      d.setAttribute('aria-labelledby', 'vp-leave-title');
      if (title) { const h = el('h2', title); h.id = 'vp-leave-title'; d.append(h) }
      if (body) { const p = el('p', body); if (!title) p.id = 'vp-leave-title'; d.append(p) }
      let input = null;
      if (field) {   // one line of text; Enter answers with the first button
        const lab = el('label', field.label); lab.htmlFor = 'vp-leave-field';
        input = el('input'); input.id = 'vp-leave-field'; input.type = 'text'; input.value = field.value || '';
        if (field.max) input.maxLength = field.max;
        input.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); done('save') } });
        field.input = input; d.append(lab, input);
      }
      if (why) { const w = el('p', why, 'vp-why'); w.setAttribute('role', 'alert'); d.append(w) }
      const acts = el('div', null, 'vp-acts');
      const done = choice => { if (d.open && d.close) d.close(); d.remove?.(); resolve(choice) };
      const button = (label, cls, onclick) => { const b = el('button', label, cls); b.type = 'button'; b.onclick = onclick; acts.append(b); return b };
      const first = save ? button(save, 'vp-save', () => done('save')) : null;
      if (alt) button(alt, 'vp-alt', () => done('alt'));
      const stay = stayLabel ? button(stayLabel, 'vp-stay', () => done('stay')) : null;
      if (draft) button('Download my draft', 'vp-draft', () => draft());
      if (discard) button(discard, 'vp-discard', () => done('discard'));
      d.append(acts);
      d.addEventListener('cancel', e => { e.preventDefault(); done('stay') });   // Escape keeps the work
      document.body.append(d);
      if (d.showModal) d.showModal(); else d.setAttribute('open', '');
      (input || (careful ? stay : first || stay)).focus?.();   // careful: a permanent choice, so Enter doesn't make it
    });
  }
  async function decide() {
    const g = guard();
    if (!g) return true;
    let problem = '';
    if (g.autosave && g.pending()) {
      let ok = false; try { ok = await g.autosave() } catch {}
      if (!g.pending()) return true;
      if (!ok) problem = sentence(g.failed?.() || 'It didn’t save') + ' Your changes are still here.';
    }
    const why = g.blocked?.();
    if (why) { await ask({title: 'Finish this first', body: why}); return false }
    if (!g.pending()) return true;
    for (;;) {
      const choice = await ask({title: 'You have unsaved changes', body: g.what?.() || 'Some changes on this page aren’t saved yet.',
        why: problem, save: problem ? 'Try saving again' : 'Save and continue', discard: 'Discard changes',
        draft: problem && typeof g.draft === 'function' ? g.draft : null});
      if (choice === 'stay') return false;
      if (choice === 'discard') { try { await g.discard() } catch {} return !g.pending() }
      let ok = false; try { ok = await g.save() } catch {}
      if (ok && !g.pending()) return true;
      problem = sentence(g.failed?.() || 'It didn’t save') + ' Your changes are still here.';
    }
  }
  window.vpCanLeave = () => leaving || (leaving = decide().finally(() => { leaving = null }));
  // Every yes/no question in the Studio, in the Studio's own dialog instead of the browser's pop-up (owner decision).
  // tone 'danger': the button is red and Cancel has focus (deleting, discarding, removing). tone 'careful': Cancel has
  // focus (a permanent choice). Escape cancels. Resolves true only for the ok button.
  window.vpConfirm = async ({title, body = '', ok = 'OK', cancel = 'Cancel', tone = ''}) => {
    const danger = tone === 'danger';
    const choice = await ask({title, body, save: danger ? null : ok, discard: danger ? ok : null, stay: cancel, careful: !!tone});
    return choice === (danger ? 'discard' : 'save');
  };
  // A question with more than two answers. Resolves to 'save' (ok), 'alt', 'discard' (the red one) or 'stay' (Cancel, Escape).
  window.vpChoose = ({title, body = '', ok = null, alt = null, danger = null, cancel = 'Cancel'}) => ask({title, body, save: ok, alt, discard: danger, stay: cancel, careful: true});
  // A notice with one OK button, in place of the browser's alert(). Resolves when it is closed (OK or Escape).
  window.vpNotice = async ({title = '', body = '', ok = 'OK'}) => { await ask({title, body, save: ok, stay: null}) };
  // One line of text, in place of the browser's prompt(). Resolves to the text, or null when cancelled.
  window.vpAskText = async ({title, body = '', label, value = '', max = 0, ok = 'OK', cancel = 'Cancel'}) => {
    const field = {label, value, max};
    return await ask({title, body, save: ok, stay: cancel, field}) === 'save' ? field.input.value : null;
  };
  document.addEventListener('click', async e => {
    const a = e.target?.closest?.('a[href]'), g = guard();
    if (!a || !g || a.target || a.hasAttribute('download') || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    let url; try { url = new URL(a.href, location.href) } catch { return }
    if (url.origin !== location.origin) return;
    if (url.pathname === location.pathname && url.search === location.search) return;   // hash route: the page checks it
    if (!g.pending() && !g.blocked?.()) return;
    e.preventDefault();
    if (await window.vpCanLeave()) location.assign(url.href);
  }, true);

  window.addEventListener('hashchange', () => { message = ''; render() });
  document.addEventListener('vp-item', () => { message = ''; render(); remember() });
  document.addEventListener('vp-opened',()=>{render();remember()});
  window.vpLinkedBoard = ref => project && linked({kind:'make',ref}) ? project.id : null;
  window.vpProjectId = () => project?.id || null;
  window.vpScopedProject = () => ['friends','casting'].includes(project?.record.workspace)?project.id:null;
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
