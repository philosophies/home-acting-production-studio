/* Vlo runtime entry adapter. Studio remains the owner of the edit plan. */
(() => {
  const root = document.getElementById('root');
  const store = window.timeline;
  const ticks = window.tps;
  let revision = null;
  let applying = false;
  let mounted = false;
  let lastSelection = '';
  let playhead = 0;
  let loadedModel = null;
  let lastDraft = null;
  const send = (type, payload = {}) => parent.postMessage({type, ...payload}, location.origin);
  const time = seconds => Math.round(seconds * ticks);
  const state = () => store.getState();
  const snapshot = () => {const {clips,tracks,transitions}=state();return {clips,tracks,transitions}};
  const modelKey = () => JSON.stringify(snapshot());
  const track = {id: 'studio-cut', label: 'Video', isVisible: true, isLocked: false, isMuted: false};
  // The Vlo editor has its own persistence system. Studio owns all durable state.
  state().setTimelinePersistenceSuspended(true);
  function load(message) {
    applying = true;
    try {
      revision = message.revision;
      const clips = message.clips.map(clip => {
        const length = time(clip.end) - time(clip.start);
        const sourceDuration = time(clip.sourceDuration);
        const offset = time(clip.start);
        return {id: clip.id, type: 'video', name: clip.title, assetId: clip.id, trackId: clip.track || track.id,
          start: time(clip.at), sourceDuration, timelineDuration: length,
          croppedSourceDuration: length, offset, transformedDuration: sourceDuration,
          transformedOffset: offset, transformations: [{id: `${clip.id}-fit`, type: 'fitMode', isEnabled: true, parameters: {fitMode: 'contain'}}],
          components: clip.markers?.length ? [{id: `${clip.id}-markers`, type: 'markers', parameters: {markers: clip.markers.map((at, i) => ({id: `${clip.id}-marker-${i}`, sourceTimeTicks: time(at)}))}}] : []};
      });
      state().replaceTimelineSnapshot({tracks: message.tracks?message.tracks.map((t,i)=>({id:t.id,label:`Video ${i+1}`,isVisible:t.visible,isMuted:t.mute,isLocked:t.lock})):[track], clips, transitions: []});
      if (message.selected) state().selectClip(message.selected);
      loadedModel = modelKey();lastDraft=loadedModel;
      lastSelection = state().selectedClipIds.join(',');
      playhead = time(message.head);
      window.labSetFrame(playhead);
      if (!mounted) { window.mount(root); mounted = true; }
      if (message.fit) setTimeout(fitView, 60);
    } finally { applying = false; }
  }
  // Zoom out, never in, until a newly added clip or opened edit can be seen from end to end.
  // The timeline may still be hidden behind another tab on a phone, so wait until it has a size.
  function fitView(tries = 40) {
    const zoom = document.querySelector('[data-testid="timeline-zoom-controls"] input[type=range]');
    const clips = [...document.querySelectorAll('[data-testid="timeline-clip"]')];
    if (!zoom || !clips.length || !clips[0].getBoundingClientRect().width) {if (tries) setTimeout(() => fitView(tries - 1), 60);return;}
    const header = document.querySelector('[data-testid="timeline-track-header"]').getBoundingClientRect().right;
    const left = Math.min(...clips.map(clip => clip.getBoundingClientRect().left)), right = Math.max(...clips.map(clip => clip.getBoundingClientRect().right));
    const room = innerWidth - header - 36, first = Math.min(...state().clips.map(clip => clip.start));
    const last = Math.max(...state().clips.map(clip => clip.start + clip.timelineDuration));
    const needed = (right - left) * last / (last - first);
    if (!(needed > room) || room <= 0) return;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(zoom, String(Math.max(Number(zoom.min), Number(zoom.value) + Math.log2(room / needed))));
    zoom.dispatchEvent(new Event('input', {bubbles: true}));
    zoom.dispatchEvent(new Event('change', {bubbles: true}));
    sizeGrips();
  }
  // Fill in source lengths learned after loading, keeping any unapplied changes.
  function lengths(byAsset) {
    const fix = clips => clips.map(clip => {
      const length = time(byAsset[clip.assetId]);
      return length > clip.sourceDuration ? {...clip, sourceDuration: length, transformedDuration: length} : clip;
    });
    const now = snapshot(), clips = fix(now.clips);
    if (clips.every((clip, i) => clip === now.clips[i])) return;
    const clean = modelKey() === loadedModel, selected = [...state().selectedClipIds];
    applying = true;
    try {
      state().replaceTimelineSnapshot({...now, clips});
      if (selected.length && !state().selectedClipIds.length) selected.forEach((id, i) => state().selectClip(id, i > 0));
      lastDraft = modelKey();
      if (clean) loadedModel = lastDraft;
      else {const loaded = JSON.parse(loadedModel);loadedModel = JSON.stringify({...loaded, clips: fix(loaded.clips)});}
    } finally { applying = false; }
  }
  // Finger-sized trim handles that still leave the middle half of a short clip free for moving it.
  function sizeGrips() {
    setTimeout(() => {
      if (pointer.down) return;
      const widths = [...document.querySelectorAll('[data-testid="timeline-clip"][data-selected="true"]')].map(clip => clip.getBoundingClientRect().width);
      if (widths.length) document.documentElement.style.setProperty('--trim-grip', Math.max(8, Math.min(28, Math.min(...widths) / 4)) + 'px');
    }, 60);
  }
  // While dragging, Vlo scrolls 25 px every 5 ms across the outer fifth of the timeline. On a phone that sends a
  // trim to the end of the source at once, so scroll steadily and only when the pointer is close to the edge.
  const EDGE = 28, SPEED = 220, pointer = {down: false, x: 0, y: 0, at: 0, left: 0, top: 0};
  for (const type of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel']) addEventListener(type, event => {
    if (type === 'pointerdown') Object.assign(pointer, {down: true, at: 0, left: 0, top: 0});
    else if (type !== 'pointermove') {pointer.down = false;sizeGrips();}
    pointer.x = event.clientX;pointer.y = event.clientY;
  }, true);
  const scrollBy = Element.prototype.scrollBy;
  Element.prototype.scrollBy = function (x, y) {
    if (!pointer.down || typeof x !== 'number') return scrollBy.apply(this, arguments);
    const box = this.getBoundingClientRect(), now = performance.now();
    const step = SPEED * Math.min(50, pointer.at ? now - pointer.at : 0) / 1000;
    pointer.at = now;
    const near = (amount, at, low, high) => amount > 0 ? at > high - EDGE : amount < 0 && at < low + EDGE;
    pointer.left = near(x, pointer.x, box.left, box.right) ? pointer.left + Math.sign(x) * step : 0;
    pointer.top = near(y, pointer.y, box.top, box.bottom) ? pointer.top + Math.sign(y) * step : 0;
    const left = Math.trunc(pointer.left), top = Math.trunc(pointer.top);
    pointer.left -= left;pointer.top -= top;
    if (left || top) scrollBy.call(this, left, top);
  };
  // Vlo's clip menu offers copy, reverse and audio tools a Studio cut can't keep, and holding a clip before dragging
  // would open it. Studio's Remove clip button covers the rest.
  addEventListener('contextmenu', event => {
    if (event.target.closest?.('[data-testid="timeline-clip"]')) {event.preventDefault();event.stopPropagation();}
  }, true);
  // Vlo's ruler listens for a mouse only; let a finger drag the playhead along it too.
  let scrubbing = false;
  const asMouse = (type, event, target) => target.dispatchEvent(new MouseEvent(type, {bubbles: true, cancelable: true, clientX: event.clientX, clientY: event.clientY}));
  addEventListener('pointerdown', event => {
    if (event.pointerType === 'mouse' || !event.target.closest?.('[data-testid="timeline-ruler"]')) return;
    scrubbing = true;asMouse('mousedown', event, event.target);
  });
  addEventListener('pointermove', event => {if (scrubbing) asMouse('mousemove', event, window);});
  for (const type of ['pointerup', 'pointercancel']) addEventListener(type, event => {if (scrubbing) {scrubbing = false;asMouse('mouseup', event, window);}});
  // Clips on one track, in order. The base track is the lowest; overlays sit above it and keep their place in time.
  const lane = trackId => state().clips.filter(clip => clip.trackId === trackId).sort((a, b) => a.start - b.start);
  function pack(ordered) {
    let start = 0;
    const moves = ordered.map(clip => {
      const move = {clipId: clip.id, start};
      start += clip.timelineDuration;
      return move;
    });
    state().moveClips(moves);
  }
  function command(name) {
    const s = state();
    const clip = s.clips.find(item => s.selectedClipIds.includes(item.id));
    const ordered = clip ? lane(clip.trackId) : [], index = ordered.indexOf(clip);
    if (name === 'pack') pack(lane(s.tracks.filter(item => lane(item.id).length).at(-1)?.id));
    else if (!clip) throw Error('Select a timeline clip first.');
    else if(name==='overlay'){const id=s.insertTrack(0,'visual');state().moveClips([{clipId:clip.id,trackId:id,start:Math.max(0,clip.start-clip.timelineDuration)}]);}
    else if(name==='mute')s.toggleTrackMute(clip.trackId);
    else if (name === 'remove') {s.removeClip(clip.id);state().moveClips(ordered.slice(index + 1).map(item => ({clipId: item.id, start: item.start - clip.timelineDuration})));}
    else if (name === 'earlier' || name === 'later') {
      const destination = index + (name === 'earlier' ? -1 : 1);
      if (destination < 0 || destination >= ordered.length) throw Error(name === 'earlier' ? 'This is already the first clip.' : 'This is already the last clip.');
      const [first, second] = destination > index ? [clip, ordered[destination]] : [ordered[destination], clip];
      const gap = second.start - first.start - first.timelineDuration;
      state().moveClips([{clipId: second.id, start: first.start}, {clipId: first.id, start: first.start + second.timelineDuration + gap}]);
    } else throw Error('Unknown timeline command.');
  }
  addEventListener('message', event => {
    if (event.source !== parent || event.origin !== location.origin) return;
    const data = event.data;
    if (data.type === 'studio-vlo-load') load(data);
    if (data.type === 'studio-vlo-head' && !pointer.down && revision === data.revision && modelKey() === loadedModel) {
      applying = true;
      try { playhead = time(data.head); window.labSetFrame(playhead); } finally { applying = false; }
    }
    if (data.type === 'studio-vlo-command' && revision === data.revision) {
      try {command(data.command);} catch (error) {send('vlo-studio-notice', {revision, message: error.message});}
    }
    if (data.type === 'studio-vlo-lengths' && revision === data.revision) lengths(data.lengths);
    if (data.type === 'studio-vlo-apply' && revision === data.revision) {
      // Applying reloads the timeline, so let a drag that has already begun finish first.
      const reply = () => {
        if (pointer.down) return setTimeout(reply, 80);
        const {clips, tracks, transitions, selectedClipIds} = state();
        send('vlo-studio-apply', {revision: data.revision, clips, tracks, transitions, ticks, selected: selectedClipIds[0]});
      };
      reply();
    }
  });
  store.subscribe(() => {
    sizeGrips();
    if (applying || !revision) return;
    const key=modelKey();if(key!==lastDraft){lastDraft=key;send('vlo-studio-draft',{revision,dirty:key!==loadedModel,snapshot:snapshot()});}
    const selection = state().selectedClipIds.join(',');
    if (selection === lastSelection) return;
    lastSelection = selection;
    const id = state().selectedClipIds[0];
    if (id && modelKey() === loadedModel) send('vlo-studio-select', {revision, id});
  });
  window.labWatch(tick => {
    playhead = tick;
    if (!applying && revision && modelKey() === loadedModel) send('vlo-studio-head', {revision, head: tick / ticks});
  });
  send('vlo-studio-ready');
})();
