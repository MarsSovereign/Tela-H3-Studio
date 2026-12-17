/* Tela WebUI — box editor for Ideogram "edit in a box" and "layout boxes" (our own code, Unlicense).
 * Idea from AusBoss's Layout Boxes node (ausboss-nodes, MIT): drag on the picture to draw a box, drag inside a box to
 * move it, drag its squares to resize. Edit mode = one box over your picture; layout mode = several boxes on an empty
 * frame of the image size, each with words to write or a thing to put there. Boxes are kept as 0..1 of the frame.
 */
(function () {
  const COLORS = ['#22d3ee', '#f97316', '#a78bfa', '#22c55e', '#f43f5e', '#eab308', '#38bdf8', '#fb7185'];
  const HS = 9, MIN = 0.02;
  const S = { mode: 'edit', cv: null, img: null, url: '', src: '', boxes: { edit: [], layout: [] }, sel: -1, drag: null, view: null };

  const boxes = () => S.boxes[S.mode];
  function frameSize() {
    if (S.mode === 'edit') return S.img ? { w: S.img.naturalWidth, h: S.img.naturalHeight } : { w: 1, h: 1 };
    const sz = (typeof getActiveCanvasSize === 'function' ? getActiveCanvasSize('image') : '1024x1024').split('x').map(Number);
    return { w: sz[0] || 1024, h: sz[1] || 1024 };
  }
  function layout() {
    const f = frameSize(), cv = S.cv, pad = 14;
    const k = Math.min((cv.width - 2 * pad) / f.w, (cv.height - 2 * pad) / f.h);
    S.view = { k, w: f.w * k, h: f.h * k, ox: (cv.width - f.w * k) / 2, oy: (cv.height - f.h * k) / 2 };
  }
  const toS = (fx, fy) => ({ x: S.view.ox + fx * S.view.w, y: S.view.oy + fy * S.view.h });
  const toF = (x, y) => ({ x: (x - S.view.ox) / S.view.w, y: (y - S.view.oy) / S.view.h });
  const clamp01 = v => Math.max(0, Math.min(1, v));

  function handlesOf(b) {
    const xs = [b.x, b.x + b.w / 2, b.x + b.w], ys = [b.y, b.y + b.h / 2, b.y + b.h], out = [];
    for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) if (i !== 1 || j !== 1) out.push({ ix: i, iy: j, ...toS(xs[i], ys[j]) });
    return out;
  }

  function draw() {
    const cv = S.cv; if (!cv) return;
    const g = cv.getContext('2d');
    g.clearRect(0, 0, cv.width, cv.height);
    if (S.mode === 'edit' && !S.img) {
      g.fillStyle = '#94a3b8'; g.font = '13px sans-serif'; g.textAlign = 'center';
      g.fillText(globalThis.I18n?.text?.('先在下面「参考图」里放一张图（第一张就是要改的图）') || '先在下面「参考图」里放一张图（第一张就是要改的图）', cv.width / 2, cv.height / 2);
      return;
    }
    layout();
    const v = S.view;
    if (S.mode === 'edit') g.drawImage(S.img, v.ox, v.oy, v.w, v.h);
    else {
      g.fillStyle = '#1e293b'; g.fillRect(v.ox, v.oy, v.w, v.h);
      g.strokeStyle = 'rgba(148,163,184,0.15)'; g.lineWidth = 1;
      for (let i = 1; i < 4; i++) {
        g.beginPath(); g.moveTo(v.ox + v.w * i / 4, v.oy); g.lineTo(v.ox + v.w * i / 4, v.oy + v.h); g.stroke();
        g.beginPath(); g.moveTo(v.ox, v.oy + v.h * i / 4); g.lineTo(v.ox + v.w, v.oy + v.h * i / 4); g.stroke();
      }
    }
    const list = boxes();
    if (S.mode === 'edit' && list.length) {  // dim what stays the same
      const b = list[0], p = toS(b.x, b.y);
      g.save(); g.fillStyle = 'rgba(15,23,42,0.45)'; g.beginPath(); g.rect(v.ox, v.oy, v.w, v.h);
      g.rect(p.x, p.y, b.w * v.w, b.h * v.h); g.fill('evenodd'); g.restore();
    }
    list.forEach((b, i) => {
      const p = toS(b.x, b.y), col = COLORS[i % COLORS.length], on = i === S.sel;
      if (S.mode === 'layout') { g.fillStyle = col + '22'; g.fillRect(p.x, p.y, b.w * v.w, b.h * v.h); }
      g.strokeStyle = col; g.lineWidth = on ? 2.5 : 1.5; g.strokeRect(p.x, p.y, b.w * v.w, b.h * v.h);
      if (S.mode === 'layout') {
        g.fillStyle = col; g.fillRect(p.x, p.y, 20, 18); g.fillStyle = '#0f172a'; g.font = 'bold 12px sans-serif'; g.textAlign = 'center';
        g.fillText(String(i + 1), p.x + 10, p.y + 13);
        const label = (b.text ? `"${b.text}"` : b.desc || '').slice(0, 40);
        if (label) { g.fillStyle = '#e2e8f0'; g.font = '12px sans-serif'; g.textAlign = 'left'; g.fillText(label, p.x + 25, p.y + 13); }
      }
      if (on) for (const h of handlesOf(b)) {
        g.fillStyle = col; g.fillRect(h.x - HS / 2, h.y - HS / 2, HS, HS); g.strokeStyle = '#0f172a'; g.lineWidth = 1.5; g.strokeRect(h.x - HS / 2, h.y - HS / 2, HS, HS);
      }
    });
    if (S.mode === 'edit' && list.length) {
      const b = list[0], f = frameSize(), txt = `${Math.round(b.w * f.w)} × ${Math.round(b.h * f.h)}`;
      g.font = '12px ui-monospace,monospace'; const tw = g.measureText(txt).width + 14;
      g.fillStyle = 'rgba(15,23,42,0.72)'; g.fillRect(cv.width - tw - 8, cv.height - 26, tw, 20); g.fillStyle = '#fff'; g.textAlign = 'left'; g.fillText(txt, cv.width - tw - 1, cv.height - 12);
    }
  }

  function pt(e) { const r = S.cv.getBoundingClientRect(); return { x: (e.clientX - r.left) * (S.cv.width / r.width), y: (e.clientY - r.top) * (S.cv.height / r.height) }; }
  function hitHandle(p) {
    const b = boxes()[S.sel]; if (!b) return null;
    return handlesOf(b).find(h => Math.abs(p.x - h.x) <= 8 && Math.abs(p.y - h.y) <= 8) || null;
  }
  function hitBox(p) {
    const f = toF(p.x, p.y), list = boxes();
    for (let i = list.length - 1; i >= 0; i--) { const b = list[i]; if (f.x >= b.x && f.x <= b.x + b.w && f.y >= b.y && f.y <= b.y + b.h) return i; }
    return -1;
  }

  function onDown(e) {
    if (S.mode === 'edit' && !S.img) return;
    e.preventDefault();
    const p = pt(e), f = toF(p.x, p.y), h = hitHandle(p);
    if (h) { S.drag = { kind: 'resize', h, start: f, b0: { ...boxes()[S.sel] } }; }
    else {
      const i = hitBox(p);
      if (i >= 0) { api.select(i); S.drag = { kind: 'move', start: f, b0: { ...boxes()[i] } }; }
      else if (f.x >= 0 && f.x <= 1 && f.y >= 0 && f.y <= 1) {
        const nb = { x: f.x, y: f.y, w: 0, h: 0, text: '', desc: '' };
        if (S.mode === 'edit') S.boxes.edit = [nb]; else S.boxes.layout.push(nb);
        S.sel = boxes().length - 1;
        S.drag = { kind: 'draw', start: f };
      }
    }
    S.cv.setPointerCapture?.(e.pointerId);
    draw();
  }
  function onMove(e) {
    if (!S.cv || !S.view) return;
    const p = pt(e);
    if (!S.drag) { S.cv.style.cursor = hitHandle(p) ? 'nwse-resize' : hitBox(p) >= 0 ? 'move' : 'crosshair'; return; }
    const f = toF(p.x, p.y), d = S.drag, b = boxes()[S.sel]; if (!b) return;
    const dx = f.x - d.start.x, dy = f.y - d.start.y;
    if (d.kind === 'draw') {
      b.x = clamp01(Math.min(d.start.x, f.x)); b.y = clamp01(Math.min(d.start.y, f.y));
      b.w = clamp01(Math.max(d.start.x, f.x)) - b.x; b.h = clamp01(Math.max(d.start.y, f.y)) - b.y;
    } else if (d.kind === 'move') {
      b.x = Math.max(0, Math.min(1 - b.w, d.b0.x + dx)); b.y = Math.max(0, Math.min(1 - b.h, d.b0.y + dy));
    } else {
      const o = d.b0; let x0 = o.x, y0 = o.y, x1 = o.x + o.w, y1 = o.y + o.h;
      if (d.h.ix === 0) x0 = Math.min(clamp01(o.x + dx), x1 - MIN);
      if (d.h.ix === 2) x1 = Math.max(clamp01(x1 + dx), x0 + MIN);
      if (d.h.iy === 0) y0 = Math.min(clamp01(o.y + dy), y1 - MIN);
      if (d.h.iy === 2) y1 = Math.max(clamp01(y1 + dy), y0 + MIN);
      Object.assign(b, { x: x0, y: y0, w: x1 - x0, h: y1 - y0 });
    }
    draw();
  }
  function onUp() {
    if (!S.drag) return;
    const b = boxes()[S.sel];
    if (S.drag.kind === 'draw' && b && (b.w < MIN || b.h < MIN)) { boxes().splice(S.sel, 1); S.sel = boxes().length - 1; }
    const drew = S.drag.kind === 'draw';
    S.drag = null; draw(); if (drew) renderList(); changed();
  }
  function onKey(e) {
    if (!S.cv?.offsetParent || S.sel < 0 || !['Delete', 'Backspace'].includes(e.key)) return;
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '')) return;
    api.remove(S.sel);
  }
  function applyPending() {
    const spec = S.pending;
    if (!spec || !S.img || S.src !== spec.src) return;
    const W = S.img.naturalWidth, H = S.img.naturalHeight, b = spec.box;
    S.boxes.edit = [{ x: b.x / W, y: b.y / H, w: b.w / W, h: b.h / H, text: '', desc: '' }]; S.sel = 0; S.pending = null;
  }
  function changed() { if (typeof schedulePreview === 'function') schedulePreview(); }

  function renderList() {  // layout mode: one row per box with what goes in it
    const el = document.getElementById('lbList'); if (!el) return;
    const T = s => globalThis.I18n?.text?.(s) || s, esc = s => String(s || '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
    const list = S.boxes.layout;
    el.innerHTML = list.length ? list.map((b, i) => `
      <div class="lb-row${i === S.sel ? ' on' : ''}" onclick="TelaBoxes.select(${i})">
        <span class="lb-no" style="background:${COLORS[i % COLORS.length]}">${i + 1}</span>
        <input type="text" placeholder="${esc(T('要写的字（可空）'))}" value="${esc(b.text)}" oninput="TelaBoxes.set(${i},'text',this.value)" />
        <input type="text" placeholder="${esc(T('这里放什么 / 字的样子'))}" value="${esc(b.desc)}" oninput="TelaBoxes.set(${i},'desc',this.value)" />
        <button type="button" class="btn btn-sm" onclick="event.stopPropagation();TelaBoxes.remove(${i})" title="${esc(T('删掉这个框'))}">✕</button>
      </div>`).join('') : `<div class="sub">${esc(T('在上面的空白画面上拖出一个框，再写这里放什么。'))}</div>`;
  }

  function resize() {
    if (!S.cv) return;
    const w = Math.max(280, S.cv.parentElement.clientWidth || 480);
    S.cv.width = w; S.cv.height = Math.round(Math.min(520, Math.max(280, w * 0.7)));
    draw();
  }

  const api = {
    mount(mode) {
      S.mode = mode === 'layout' ? 'layout' : 'edit';
      const host = document.getElementById(S.mode === 'layout' ? 'lbEditor' : 'beEditor');
      if (!host) return;
      if (!S.cv) {
        S.cv = document.createElement('canvas');
        S.cv.style.cssText = 'width:100%;display:block;border-radius:10px;background:#0f172a;touch-action:none;';
        S.cv.addEventListener('pointerdown', onDown);
        S.cv.addEventListener('pointermove', onMove);
        window.addEventListener('pointerup', onUp);
        window.addEventListener('keydown', onKey);
        new ResizeObserver(resize).observe(host);
      }
      if (S.cv.parentElement !== host) { host.appendChild(S.cv); S.sel = boxes().length - 1; }
      resize(); renderList();
    },
    sync() {  // edit mode follows the first reference picture; layout mode follows the image size
      if (!S.cv) return;
      if (S.mode === 'edit') {
        const ref = (globalThis.state?.image?.refs || [])[0];
        if (ref?.url && ref.url !== S.url) {
          S.url = ref.url; S.src = ref.path || '';
          const img = new Image();
          img.onload = () => { S.img = img; S.boxes.edit = []; S.sel = -1; applyPending(); draw(); changed(); };
          img.src = ref.url;
        } else if (!ref?.url && S.img) { S.img = null; S.url = ''; S.src = ''; S.boxes.edit = []; draw(); }
      } else {
        const sz = frameSize(), key = `${sz.w}x${sz.h}`;
        if (key !== S.lastSize) { S.lastSize = key; draw(); }
      }
    },
    select(i) {  // highlight only: re-rendering the rows would drop the input being typed in
      if (S.sel === i) return;
      S.sel = i; draw();
      document.querySelectorAll('#lbList .lb-row').forEach((r, k) => r.classList.toggle('on', k === i));
    },
    set(i, field, v) { const b = S.boxes.layout[i]; if (b) { b[field] = v; draw(); changed(); } },
    remove(i) { boxes().splice(i, 1); S.sel = boxes().length - 1; draw(); renderList(); changed(); },
    clear() { S.boxes[S.mode] = []; S.sel = -1; draw(); renderList(); changed(); },
    editSpec() {
      const b = S.boxes.edit[0];
      if (!S.img || !S.src || !b) return null;
      const W = S.img.naturalWidth, H = S.img.naturalHeight;
      const ctx = Number(document.getElementById('beContext')?.value) || 1.3;
      return { src: S.src, box: { x: b.x * W, y: b.y * H, w: b.w * W, h: b.h * H }, context: ctx, megapixels: 2.0 };
    },
    layoutSpec() {
      const list = S.boxes.layout.filter(b => (b.text || '').trim() || (b.desc || '').trim())
        .map(b => ({ x: +b.x.toFixed(4), y: +b.y.toFixed(4), w: +b.w.toFixed(4), h: +b.h.toFixed(4), text: (b.text || '').trim(), desc: (b.desc || '').trim() }));
      return list.length ? list : null;
    },
    restore(kind, spec) {
      if (kind === 'layout' && Array.isArray(spec)) { S.boxes.layout = spec.map(b => ({ ...b })); S.sel = -1; draw(); renderList(); return; }
      if (kind === 'edit' && spec?.box) {
        const ctxEl = document.getElementById('beContext'); if (ctxEl && spec.context) ctxEl.value = spec.context;
        S.pending = spec;  // put back once that picture is the one loaded
        if (S.img && S.src === spec.src) { applyPending(); draw(); }
      }
    },
  };
  globalThis.TelaBoxes = api;
})();
