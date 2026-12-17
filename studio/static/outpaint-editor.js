/* Tela WebUI — rotate / crop / pad editor for Ideogram outpaint (our own code, Unlicense).
 * Interaction modelled on AusBoss's "Image Crop + Rotate + Pad" node (ausboss-nodes, MIT): drag handles right on the
 * picture — cyan squares crop, orange diamonds add space on one side, orange corners grow two sides, the green knob
 * turns the picture. Coordinates: "world" = the turned picture's bounding box (what PIL's rotate(expand=True) gives),
 * crop is a rect in world px, pad is added around the crop. The backend (local_ext.outpaint_prepare) rebuilds the
 * same canvas from {rotate, crop, pad}.
 */
(function () {
  const S = { img: null, url: '', src: '', rot: 0, crop: null, pad: { l: 0, t: 0, r: 0, b: 0 }, strength: 0.5,
    cv: null, view: null, drag: null, hover: null };
  const HANDLE = 9, KNOB_GAP = 34, MARGIN = 30, PAD_OUT = 14;  // pad handles sit PAD_OUT screen px outside the canvas edge
  const rad = d => d * Math.PI / 180;

  function bounds() {  // turned picture's bounding box size
    const w = S.img.naturalWidth, h = S.img.naturalHeight, c = Math.abs(Math.cos(rad(S.rot))), s = Math.abs(Math.sin(rad(S.rot)));
    return { w: w * c + h * s, h: w * s + h * c };
  }
  function fullCrop() { const b = bounds(); return { x: 0, y: 0, w: b.w, h: b.h }; }
  function canvasRect() { const c = S.crop; return { x: c.x - S.pad.l, y: c.y - S.pad.t, w: c.w + S.pad.l + S.pad.r, h: c.h + S.pad.t + S.pad.b }; }

  function layout() {  // world -> screen transform that fits the turned picture and the padded canvas
    const cv = S.cv, b = bounds(), r = canvasRect();
    const x0 = Math.min(0, r.x), y0 = Math.min(0, r.y), x1 = Math.max(b.w, r.x + r.w), y1 = Math.max(b.h, r.y + r.h);
    const k = Math.min((cv.width - 2 * MARGIN) / (x1 - x0), (cv.height - 2 * MARGIN - KNOB_GAP) / (y1 - y0));
    S.view = { k, ox: (cv.width - (x1 - x0) * k) / 2 - x0 * k, oy: MARGIN + KNOB_GAP + ((cv.height - 2 * MARGIN - KNOB_GAP) - (y1 - y0) * k) / 2 - y0 * k };
  }
  const sx = x => S.view.ox + x * S.view.k, sy = y => S.view.oy + y * S.view.k;
  const wx = x => (x - S.view.ox) / S.view.k, wy = y => (y - S.view.oy) / S.view.k;

  function handles() {
    const c = S.crop, r = canvasRect(), out = [];
    const cx = [c.x, c.x + c.w / 2, c.x + c.w], cy = [c.y, c.y + c.h / 2, c.y + c.h];
    for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) if (i !== 1 || j !== 1) out.push({ kind: 'crop', ix: i, iy: j, x: cx[i], y: cy[j] });
    // offsets in screen px, so the orange handles never sit on top of the cyan crop squares
    out.push({ kind: 'pad', side: 'l', x: r.x, y: r.y + r.h / 2, ox: -PAD_OUT }, { kind: 'pad', side: 'r', x: r.x + r.w, y: r.y + r.h / 2, ox: PAD_OUT },
      { kind: 'pad', side: 't', x: r.x + r.w / 2, y: r.y, oy: -PAD_OUT }, { kind: 'pad', side: 'b', x: r.x + r.w / 2, y: r.y + r.h, oy: PAD_OUT });
    const co = PAD_OUT * 0.75;
    out.push({ kind: 'corner', sides: 'lt', x: r.x, y: r.y, ox: -co, oy: -co }, { kind: 'corner', sides: 'rt', x: r.x + r.w, y: r.y, ox: co, oy: -co },
      { kind: 'corner', sides: 'lb', x: r.x, y: r.y + r.h, ox: -co, oy: co }, { kind: 'corner', sides: 'rb', x: r.x + r.w, y: r.y + r.h, ox: co, oy: co });
    const b = bounds();
    out.push({ kind: 'knob', x: b.w / 2, y: 0, knob: true });
    return out;
  }
  function knobScreen() { const b = bounds(); return { x: sx(b.w / 2), y: sy(0) - KNOB_GAP }; }

  function draw() {
    const cv = S.cv; if (!cv) return;
    const g = cv.getContext('2d');
    g.clearRect(0, 0, cv.width, cv.height);
    if (!S.img) {
      g.fillStyle = '#94a3b8'; g.font = '13px sans-serif'; g.textAlign = 'center';
      g.fillText(I18n?.text?.('先在下面「参考图」里放一张图（第一张就是要外扩的图）') || '', cv.width / 2, cv.height / 2);
      return;
    }
    layout();
    const r = canvasRect(), c = S.crop, b = bounds(), k = S.view.k;
    // padded canvas: the real fill colour with a faint hatch
    g.fillStyle = '#808080'; g.fillRect(sx(r.x), sy(r.y), r.w * k, r.h * k);
    g.save(); g.beginPath(); g.rect(sx(r.x), sy(r.y), r.w * k, r.h * k); g.clip();
    g.strokeStyle = 'rgba(255,255,255,0.10)'; g.lineWidth = 1;
    for (let d = -cv.height; d < cv.width + cv.height; d += 10) { g.beginPath(); g.moveTo(d, 0); g.lineTo(d + cv.height, cv.height); g.stroke(); }
    g.restore();
    // the turned picture: dimmed where the crop cuts it away, full inside the crop
    const drawImg = (alpha, clip) => {
      g.save(); g.globalAlpha = alpha;
      if (clip) { g.beginPath(); g.rect(sx(c.x), sy(c.y), c.w * k, c.h * k); g.clip(); }
      g.translate(sx(b.w / 2), sy(b.h / 2)); g.rotate(rad(S.rot));
      g.drawImage(S.img, -S.img.naturalWidth * k / 2, -S.img.naturalHeight * k / 2, S.img.naturalWidth * k, S.img.naturalHeight * k);
      g.restore();
    };
    drawImg(0.28, false);
    drawImg(1, true);
    // outlines
    g.strokeStyle = '#22d3ee'; g.lineWidth = 1.5; g.strokeRect(sx(c.x), sy(c.y), c.w * k, c.h * k);
    g.setLineDash([5, 4]); g.strokeStyle = '#f97316'; g.strokeRect(sx(r.x), sy(r.y), r.w * k, r.h * k); g.setLineDash([]);
    // rotate knob
    const kn = knobScreen();
    g.strokeStyle = '#22c55e'; g.lineWidth = 1.5; g.beginPath(); g.moveTo(kn.x, kn.y); g.lineTo(sx(b.w / 2), sy(0)); g.stroke();
    // handles
    for (const h of handles()) {
      const hx = h.knob ? kn.x : sx(h.x) + (h.ox || 0), hy = h.knob ? kn.y : sy(h.y) + (h.oy || 0);
      const hk = h.kind + (h.side || h.sides || '') + (h.ix ?? '') + (h.iy ?? ''), hot = S.hover === hk || (S.drag && S.drag.h.key === hk);
      g.lineWidth = 1.5; g.strokeStyle = '#0f172a';
      if (h.kind === 'crop') { g.fillStyle = hot ? '#a5f3fc' : '#22d3ee'; g.fillRect(hx - HANDLE / 2, hy - HANDLE / 2, HANDLE, HANDLE); g.strokeRect(hx - HANDLE / 2, hy - HANDLE / 2, HANDLE, HANDLE); }
      else if (h.kind === 'pad') { g.fillStyle = hot ? '#fdba74' : '#f97316'; g.beginPath(); g.moveTo(hx, hy - 7); g.lineTo(hx + 7, hy); g.lineTo(hx, hy + 7); g.lineTo(hx - 7, hy); g.closePath(); g.fill(); g.stroke(); }
      else if (h.kind === 'corner') { g.strokeStyle = hot ? '#fdba74' : '#f97316'; g.lineWidth = 3; const dx = h.sides[0] === 'l' ? 1 : -1, dy = h.sides[1] === 't' ? 1 : -1;
        g.beginPath(); g.moveTo(hx + dx * 12, hy); g.lineTo(hx, hy); g.lineTo(hx, hy + dy * 12); g.stroke(); }
      else { g.fillStyle = hot ? '#86efac' : '#22c55e'; g.beginPath(); g.arc(hx, hy, 8, 0, Math.PI * 2); g.fill(); g.stroke(); }
    }
    // size readout
    g.fillStyle = 'rgba(15,23,42,0.72)'; const txt = `${Math.round(r.w)} × ${Math.round(r.h)}  ·  ${S.rot.toFixed(1)}°`;
    g.font = '12px ui-monospace,monospace'; const tw = g.measureText(txt).width + 14;
    g.fillRect(cv.width - tw - 8, cv.height - 26, tw, 20); g.fillStyle = '#fff'; g.textAlign = 'left'; g.fillText(txt, cv.width - tw - 1, cv.height - 12);
  }

  function hit(px, py) {
    const kn = knobScreen();
    let best = null, bd = 13;
    for (const h of handles()) {
      const hx = h.knob ? kn.x : sx(h.x) + (h.ox || 0), hy = h.knob ? kn.y : sy(h.y) + (h.oy || 0);
      const d = Math.hypot(px - hx, py - hy);
      if (d < bd) { bd = d; best = h; }
    }
    if (best) best.key = best.kind + (best.side || best.sides || '') + (best.ix ?? '') + (best.iy ?? '');
    return best;
  }

  function onDown(e) {
    if (!S.img) return;
    const p = pt(e), h = hit(p.x, p.y);
    if (!h) return;
    e.preventDefault();
    S.drag = { h, start: p, crop: { ...S.crop }, pad: { ...S.pad }, rot: S.rot };
    S.cv.setPointerCapture?.(e.pointerId);
  }
  function onMove(e) {
    if (!S.img) return;
    const p = pt(e);
    if (!S.drag) { const h = hit(p.x, p.y); const key = h?.key || null; if (key !== S.hover) { S.hover = key; S.cv.style.cursor = h ? (h.kind === 'knob' ? 'grab' : 'pointer') : 'default'; draw(); } return; }
    const d = S.drag, h = d.h, dx = (p.x - d.start.x) / S.view.k, dy = (p.y - d.start.y) / S.view.k, b = bounds();
    if (h.kind === 'crop') {
      const c = { ...d.crop };
      if (h.ix === 0) { const nx = Math.min(Math.max(0, c.x + dx), c.x + c.w - 16); c.w += c.x - nx; c.x = nx; }
      if (h.ix === 2) c.w = Math.min(Math.max(16, c.w + dx), b.w - c.x);
      if (h.iy === 0) { const ny = Math.min(Math.max(0, c.y + dy), c.y + c.h - 16); c.h += c.y - ny; c.y = ny; }
      if (h.iy === 2) c.h = Math.min(Math.max(16, c.h + dy), b.h - c.y);
      S.crop = c;
    } else if (h.kind === 'pad' || h.kind === 'corner') {
      const sides = h.kind === 'pad' ? h.side : h.sides, pad = { ...d.pad };
      if (sides.includes('l')) pad.l = Math.max(0, d.pad.l - dx);
      if (sides.includes('r')) pad.r = Math.max(0, d.pad.r + dx);
      if (sides.includes('t')) pad.t = Math.max(0, d.pad.t - dy);
      if (sides.includes('b')) pad.b = Math.max(0, d.pad.b + dy);
      S.pad = pad;
    } else {
      const cx = sx(b.w / 2), cy = sy(b.h / 2);
      let a = Math.atan2(p.x - cx, -(p.y - cy)) * 180 / Math.PI;
      if (e.shiftKey) a = Math.round(a / 15) * 15;
      setRot(Math.round(a * 10) / 10, true);
    }
    syncInputs(); draw();
  }
  function onUp() { if (S.drag) { S.drag = null; changed(); } }
  function pt(e) { const r = S.cv.getBoundingClientRect(); return { x: (e.clientX - r.left) * (S.cv.width / r.width), y: (e.clientY - r.top) * (S.cv.height / r.height) }; }

  function setRot(a, keepPad) {
    a = Math.max(-180, Math.min(180, Number(a) || 0));
    S.rot = a; S.crop = fullCrop();
    if (!keepPad) S.pad = { l: 0, t: 0, r: 0, b: 0 };
  }

  function changed() { if (typeof schedulePreview === 'function') schedulePreview(); }

  function syncInputs() {
    const set = (id, v) => { const el = document.getElementById(id); if (el && document.activeElement !== el) el.value = v; };
    set('opRot', S.rot); set('opPadL', Math.round(S.pad.l)); set('opPadT', Math.round(S.pad.t)); set('opPadR', Math.round(S.pad.r)); set('opPadB', Math.round(S.pad.b));
    set('opStrength', S.strength);
  }

  function resize() {
    if (!S.cv) return;
    const w = Math.max(280, S.cv.parentElement.clientWidth || 480);
    S.cv.width = w; S.cv.height = Math.round(Math.min(560, Math.max(300, w * 0.72)));
    draw();
  }

  function loadFrom(url, path) {
    if (!url || url === S.url) return;
    S.url = url; S.src = path || '';
    const img = new Image();
    img.onload = () => { const fresh = !S.img; S.img = img; if (fresh || !S.crop) { S.rot = 0; S.pad = { l: 0, t: 0, r: 0, b: 0 }; } S.crop = S.crop && !fresh ? clampCrop(S.crop) : fullCrop(); syncInputs(); draw(); changed(); };
    img.src = url;
  }
  function clampCrop(c) { const b = bounds(); const x = Math.max(0, Math.min(c.x, b.w - 16)), y = Math.max(0, Math.min(c.y, b.h - 16)); return { x, y, w: Math.min(c.w, b.w - x), h: Math.min(c.h, b.h - y) }; }

  const api = {
    mount() {
      const box = document.getElementById('opEditor');
      if (!box || S.cv) return;
      S.cv = document.createElement('canvas');
      S.cv.style.cssText = 'width:100%;display:block;border-radius:10px;background:#0f172a;touch-action:none;';
      box.appendChild(S.cv);
      S.cv.addEventListener('pointerdown', onDown);
      S.cv.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
      new ResizeObserver(resize).observe(box);
      resize();
    },
    /** keep the editor on the first reference picture (upload, paste and gallery drops all land there) */
    sync() {
      api.mount();
      const ref = (globalThis.state?.image?.refs || [])[0];
      if (ref?.url) loadFrom(ref.url, ref.path);
      else if (S.img) { S.img = null; S.url = ''; S.src = ''; draw(); }
    },
    input(field, v) {
      if (!S.img) return;
      if (field === 'rot') setRot(v, true);
      else if (field === 'strength') S.strength = Math.max(0, Math.min(2, Number(v) || 0.5));
      else S.pad = { ...S.pad, [field]: Math.max(0, Number(v) || 0) };
      syncInputs(); draw(); changed();
    },
    ratio(r) {  // pad (centred) up to an aspect ratio; '' = remove padding
      if (!S.img) return;
      if (!r) { S.pad = { l: 0, t: 0, r: 0, b: 0 }; }
      else {
        const [a, b] = r.split(':').map(Number), c = S.crop, target = a / b;
        if (c.w / c.h < target) { const add = c.h * target - c.w; S.pad = { l: add / 2, r: add / 2, t: 0, b: 0 }; }
        else { const add = c.w / target - c.h; S.pad = { t: add / 2, b: add / 2, l: 0, r: 0 }; }
      }
      syncInputs(); draw(); changed();
    },
    reset() { if (!S.img) return; S.rot = 0; S.crop = fullCrop(); S.pad = { l: 0, t: 0, r: 0, b: 0 }; syncInputs(); draw(); changed(); },
    spec() {
      if (!S.img || !S.src) return null;
      const c = S.crop;
      return { src: S.src, rotate: S.rot, crop: { x: c.x, y: c.y, w: c.w, h: c.h }, pad: { ...S.pad }, megapixels: 1.4, strength: S.strength };
    },
    restore(spec) {  // from saved params; applied once the picture has loaded
      if (!spec) return;
      const apply = () => {
        if (!S.img) { setTimeout(apply, 300); return; }
        S.rot = Number(spec.rotate) || 0; S.crop = spec.crop ? clampCrop(spec.crop) : fullCrop();
        S.pad = { l: 0, t: 0, r: 0, b: 0, ...(spec.pad || {}) }; S.strength = Number(spec.strength) || 0.5;
        syncInputs(); draw();
      };
      apply();
    },
  };
  globalThis.TelaOutpaint = api;
})();
