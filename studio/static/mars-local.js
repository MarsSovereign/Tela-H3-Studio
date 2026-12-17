/* Mars's local Studio additions (classic script, loaded before the ESM app).
 * Upstream modules reach these through globalThis (each call site there is marked "Local:"), and these call
 * upstream's registered globals (state, esc, toast, buildTaskPayload, renderExtraLoras, ...) at run time.
 * Plato Key UI is not carried over (Mars turned it off 2026-12-11); the backend still accepts plato_key.
 */
// Local fix: never write back into the number box being typed in. While typing "0." the box
// reads as "" and writing that back wiped the decimal point.
function _mirrorNumInput(id, val) {
  const el = document.getElementById(id);
  if (el && el !== document.activeElement && String(val).trim() !== '') el.value = val;
}

// Local: a saved recipe is a full snapshot of the Pro video fields and comes back exactly as saved,
// with no rule-based "correction" (upstream only stored a few fields and re-derived the rest by its rules).
const RECIPE_SNAPSHOT_FIELDS = ['pvCkpt', 'pvDitQuant', 'pvLoraMode', 'pvLora', 'pvLoraStr', 'pvLora2', 'pvLora2Str', 'pvLoraOn', 'pvLora2On',
  'pvDwd', 'pvTextEnc', 'pvSampler', 'pvSteps', 'pvCfg', 'pvNeg', 'pvShift', 'pvKnots', 'pvScheduler', 'pvSpark', 'pvTau', 'pvWarm',
  'pvMinRows', 'pvStepCache', 'pvWinMode', 'pvWinF', 'pvWinO', 'pvWinBlend', 'pvWinRope', 'pvAttnQuant', 'pvVaeDec',
  'pvVaeEnc', 'pvCudaGraph', 'pvSpectral', 'pvRefCache', 'pvDenoise', 'pvDiffDiff', 'pvPixFmt', 'pvCrf', 'pvFacefix', 'pvKeepRaw',
  'pvExtra', 'pvUpToggle', 'pvUpscaler', 'pvUpScale', 'pvUpQuant', 'pvUpDetail', 'pvUpInterval', 'pvUpColorFix', 'pvUpTile'];

function snapshotRecipeFields() {
  const out = {};
  for (const id of RECIPE_SNAPSHOT_FIELDS) {
    const el = document.getElementById(id);
    if (el) out[id] = el.type === 'checkbox' ? el.checked : el.value;
  }
  out.__extraLoras = JSON.stringify(state.video.extraLoras || []);
  return out;
}

function _setRecipeField(el, v) {
  if (el.type === 'checkbox') { el.checked = !!v; return; }
  if (el.tagName === 'SELECT' && ![...el.options].some(o => o.value === String(v))) return;  // file no longer installed
  if (el.tagName === 'SELECT') for (const o of el.options) if (o.value === String(v)) o.disabled = false;
  el.value = v;
}

function restoreRecipeFields(fields) {
  const put = () => {
    for (const [id, v] of Object.entries(fields)) {
      const el = document.getElementById(id);
      if (el) _setRecipeField(el, v);
    }
  };
  put();
  // Let the panel's own handlers update their state (upscaler, window rows...), then put every value back
  // in case a handler adjusted anything.
  const fire = (id) => { const el = document.getElementById(id); if (el) el.dispatchEvent(new Event('change')); };
  ['pvUpToggle', 'pvUpscaler', 'pvUpScale', 'pvUpQuant', 'pvUpColorFix', 'pvWinMode'].forEach(fire);
  put();
  if ('pvLora' in fields) syncVidField('lora', fields.pvLora, { skipAlign: true });
  if ('pvLoraStr' in fields) syncVidField('loraStr', fields.pvLoraStr);
  put();
  ['pvLoraOn', 'pvLora2On'].forEach(id => { if (id in fields) telaSetLoraSwitch(id, !!fields[id]); });  // Local: LoRA switches
  if (fields.__extraLoras) {
    try { state.video.extraLoras = JSON.parse(fields.__extraLoras); } catch { state.video.extraLoras = []; }
  }
  renderExtraLoras('video');
  document.getElementById('pvNegWrap')?.classList.toggle('hidden', Number(fields.pvCfg || 1) <= 1);
  document.getElementById('pvWinManualRow')?.classList.toggle('hidden', fields.pvWinMode !== 'manual');
}

// Local: searchable dropdowns. The search box sits inside the opened list; the native <select> stays in
// the DOM (hidden) so every existing piece of code keeps reading and writing it as before.
let _SS_VALUE = null;
let _SS_INDEX = null;
const SEARCH_SELECT_IDS = ['bSwapLora', 'bVidLora', 'bImgLora', 'pvLora', 'pvLora2', 'psLora', 'piLora'];
let _ssOpen = null;

function enhanceSearchSelect(sel) {
  if (!sel || sel._ss) return;
  _SS_VALUE ||= Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
  _SS_INDEX ||= Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'selectedIndex');
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'ss-btn';
  btn.setAttribute('data-i18n-skip', '');
  sel.after(btn);
  sel.classList.add('ss-native');
  const refresh = () => {
    const o = sel.options[_SS_INDEX.get.call(sel)];
    btn.textContent = o ? o.textContent : '';
    btn.title = btn.textContent;
    btn.disabled = sel.disabled;
  };
  sel._ss = { btn, refresh };
  // Code all over the page sets .value / .selectedIndex directly (no change event); keep the button in step.
  Object.defineProperty(sel, 'value', {
    configurable: true,
    get() { return _SS_VALUE.get.call(this); },
    set(v) { _SS_VALUE.set.call(this, v); refresh(); },
  });
  Object.defineProperty(sel, 'selectedIndex', {
    configurable: true,
    get() { return _SS_INDEX.get.call(this); },
    set(v) { _SS_INDEX.set.call(this, v); refresh(); },
  });
  sel.addEventListener('change', refresh);
  new MutationObserver(refresh).observe(sel, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['disabled'] });
  btn.addEventListener('click', e => {
    e.preventDefault();
    if (_ssOpen && _ssOpen.sel === sel) ssClose();
    else ssOpenFor(sel);
  });
  refresh();
}

function ssClose() {
  if (!_ssOpen) return;
  _ssOpen.sel._ss.btn.classList.remove('open');
  _ssOpen.pop.remove();
  _ssOpen = null;
}

function ssOpenFor(sel) {
  ssClose();
  const btn = sel._ss.btn;
  const pop = document.createElement('div');
  pop.className = 'ss-pop';
  pop.innerHTML = `<input type="search" class="ss-q" placeholder="${esc(I18n.text('搜索（空格分隔多个词）'))}" /><div class="ss-list"></div>`;
  document.body.appendChild(pop);
  const r = btn.getBoundingClientRect();
  const width = Math.min(Math.max(r.width, 460), window.innerWidth - 16);
  const below = window.innerHeight - r.bottom - 12;
  const above = r.top - 12;
  const maxH = Math.max(180, Math.min(420, Math.max(below, above)));
  pop.style.width = width + 'px';
  pop.style.left = Math.max(8, Math.min(r.left, window.innerWidth - width - 8)) + 'px';
  pop.style.maxHeight = maxH + 'px';
  if (below >= Math.min(300, above) || below >= 260) pop.style.top = (r.bottom + 4) + 'px';
  else pop.style.bottom = (window.innerHeight - r.top + 4) + 'px';
  btn.classList.add('open');

  const q = pop.querySelector('.ss-q');
  const list = pop.querySelector('.ss-list');
  let items = [];
  let active = -1;
  const setActive = i => {
    items[active]?.d.classList.remove('act');
    active = i;
    const it = items[i];
    if (it) { it.d.classList.add('act'); it.d.scrollIntoView({ block: 'nearest' }); }
  };
  const pick = v => {
    if (v !== sel.value) {
      sel.value = v;
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    }
    ssClose();
  };
  const render = () => {
    const words = q.value.toLowerCase().split(/\s+/).filter(Boolean);
    list.innerHTML = '';
    items = [];
    active = -1;
    let lastGroup = null;
    for (const o of sel.options) {
      if (o.hidden) continue;
      const hay = `${o.textContent} ${o.value}`.toLowerCase();
      if (words.length && !words.every(w => hay.includes(w))) continue;
      const g = o.parentElement?.tagName === 'OPTGROUP' ? o.parentElement.label : '';
      if (g && g !== lastGroup) {
        const h = document.createElement('div');
        h.className = 'ss-grp';
        h.textContent = g;
        list.appendChild(h);
      }
      lastGroup = g;
      const d = document.createElement('div');
      d.className = 'ss-opt' + (o.disabled ? ' dis' : '') + (o.value === sel.value ? ' cur' : '');
      d.setAttribute('data-i18n-skip', '');
      d.textContent = o.textContent;
      d.title = o.textContent;
      if (!o.disabled) {
        const idx = items.length;
        items.push({ o, d });
        d.addEventListener('mousedown', ev => { ev.preventDefault(); pick(o.value); });
        d.addEventListener('mousemove', () => { if (active !== idx) setActive(idx); });
      }
      list.appendChild(d);
    }
    if (!list.children.length) list.innerHTML = `<div class="ss-empty">${esc(I18n.text('没有匹配项'))}</div>`;
    const cur = items.findIndex(it => it.o.value === sel.value);
    setActive(words.length ? 0 : cur);
  };
  q.addEventListener('input', render);
  q.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown') { e.preventDefault(); if (items.length) setActive(Math.min(items.length - 1, active + 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); if (items.length) setActive(Math.max(0, active - 1)); }
    else if (e.key === 'Enter') { e.preventDefault(); if (items[active]) pick(items[active].o.value); }
    else if (e.key === 'Escape') { e.preventDefault(); ssClose(); btn.focus(); }
    else if (e.key === 'Tab') ssClose();
  });
  _ssOpen = { sel, pop };
  render();
  q.focus();
}

// Local: unlimited LoRAs. The main LoRA box keeps all of upstream's logic; any number of extra LoRAs
// stack after it and every one of them goes to tela as its own --lora.
// Local: beginner-mode extra LoRA rows. Upstream v0.4.11 has unlimited extra LoRAs in pro mode only
// (state.<kind>.extraLoras, rendered by renderExtraLoras); these rows edit the same list, so both views
// always agree and the payload sends it in either mode.
function _xloraOptionsHtml(fam) {
  const loras = appStatus?.models?.available_loras || [];
  if (fam === 'video') return buildGroupedLoraHtml(loras, inferVideoTargetRoleJs(), false, false);
  if (fam === 'swap' || state.image.submode === 'inpaint') return buildGroupedLoraHtml(loras, 'ref2va', false, false);
  const imgCkpt = document.getElementById('piCkpt')?.value || 'auto';
  const isNative = imgCkpt === 'auto' ? !!appStatus?.models?.has_h3_image_dit : imgCkpt.toLowerCase().includes('image');
  return buildGroupedLoraHtml(loras, 'image', false, isNative);
}

function _xloraList(fam) {
  if (!Array.isArray(state[fam].extraLoras)) state[fam].extraLoras = [];
  return state[fam].extraLoras;
}

function renderBeginnerLoras(fam, skipBox = null) {
  const list = _xloraList(fam);
  const html = _xloraOptionsHtml(fam);
  document.querySelectorAll(`.xlora[data-fam="${fam}"]`).forEach(box => {
    if (box === skipBox) return;
    box.innerHTML = '';
    list.forEach((it, i) => {
      const row = document.createElement('div');
      row.className = 'xlora-row' + (it.enabled === false ? ' lora-off' : '');
      row.innerHTML = `<label class="lsw" title="${esc(I18n.text('本次生成用不用这个 LoRA'))}"><input type="checkbox"${it.enabled === false ? '' : ' checked'} /><i></i></label>` +
        `<select>${html}</select>` +
        `<input type="number" class="mono" step="0.05" min="0" max="2" title="${esc(I18n.text('LoRA 强度'))}" />` +
        `<button type="button" class="btn btn-sm" title="${esc(I18n.text('移除'))}">×</button>`;
      const [sw, sel, str, del] = row.children;
      sw.querySelector('input').addEventListener('change', e => { it.enabled = e.target.checked; beginnerLorasChanged(fam, null); });
      if (it.file && ![...sel.options].some(o => o.value === it.file)) {
        sel.insertAdjacentHTML('beforeend', `<option value="${esc(it.file)}" data-i18n-skip>${esc(it.file)}</option>`);
      }
      for (const o of sel.options) o.disabled = false;
      sel.value = it.file || 'none';
      str.value = it.strength ?? 0.8;
      sel.addEventListener('change', () => { it.file = sel.value === 'none' ? '' : sel.value; beginnerLorasChanged(fam, box); });
      str.addEventListener('input', () => {
        const v = parseFloat(str.value);
        if (Number.isFinite(v)) { it.strength = Math.max(0, Math.min(2, v)); beginnerLorasChanged(fam, box); }
      });
      del.addEventListener('click', () => { list.splice(i, 1); beginnerLorasChanged(fam, null); });
      box.appendChild(row);
      enhanceSearchSelect(sel);
    });
    const add = document.createElement('button');
    add.type = 'button';
    add.className = 'btn btn-sm xlora-add';
    add.textContent = I18n.text('+ 添加 LoRA');
    add.addEventListener('click', () => {
      list.push({ file: '', strength: 0.8, mode: 'auto' });
      beginnerLorasChanged(fam, null);
      const sels = box.querySelectorAll('.xlora-row select');
      const last = sels[sels.length - 1];
      if (last) ssOpenFor(last);
    });
    box.appendChild(add);
  });
}

let _xloraSkipBox = null;
function beginnerLorasChanged(fam, skipBox) {
  _xloraSkipBox = skipBox;
  try { renderExtraLoras(fam); } finally { _xloraSkipBox = null; }
  if (fam === 'video' && typeof markProCustom === 'function') markProCustom();
  schedulePreview();
}

function audioLockPayload(prefix) {
  if (!prefix) return {};
  const a = document.getElementById(prefix + 'AudioLockA')?.value.trim();
  const b = document.getElementById(prefix + 'AudioLockB')?.value.trim();
  if (!a || !b) return {};
  return { audio_lock_start: Number(a), audio_lock_end: Number(b) };
}

// Local: reopening the page restores the workspace exactly as it was left (like ComfyUI), instead of
// resetting to defaults. Every task's parameters are captured as the same payload the backend receives
// (built in pro mode so pro-only fields are kept too) and restored through the history "reuse" path.
const WORKSPACE_KEY = 'tela.ui.workspace.v1';
let _wsResetting = false;  // Local: set by resetWorkspacePrefs so pagehide doesn't save again
let _wsRestoring = false;
let _wsSessionTimer = null;

function snapshotWorkspace() {
  const saved = { mode, task };
  const params = {};
  const prevMode = mode, prevTask = task;
  try {
    mode = 'pro';
    window.__wsSnapshot = true;   // 多段: a snapshot is not a submit (must not mark segments as sent / clear 再抽)
    for (const k of ['video', 'image', 'swap', 'upscale']) {
      task = k;
      try { params[k] = buildTaskPayload(true); } catch {}
    }
  } finally {
    window.__wsSnapshot = false;
    mode = prevMode;
    task = prevTask;
  }
  // The payload drops some screen-only values (e.g. the scheduler preset once it became --knots); keep the raw fields too.
  return { v: 1, savedAt: Date.now(), ...saved, recipeId: globalThis.activeRecipeId ?? null, params, fields: snapshotRecipeFields(), allFields: snapshotAllWorkspaceFields() };
}

// Local: every workspace box is saved raw too. The payload drops values that don't apply right now
// (custom W/H unless aspect=custom, denoise outside inpaint, SelfLift scale, ControlNet range, audio lock...).
function _wsFieldEls() {
  return [...document.querySelectorAll('input[id],select[id],textarea[id]')].filter(e =>
    !e.closest('.modal,[id*=Modal],[id*=modal],#settingsPanel,dialog') &&
    !/^cfg|^llm|search|Filter|^ss/i.test(e.id) &&
    !['file', 'button', 'submit', 'hidden', 'password', 'range'].includes(e.type));
}

function snapshotAllWorkspaceFields() {
  const out = {};
  for (const e of _wsFieldEls()) out[e.id] = e.type === 'checkbox' ? e.checked : e.value;
  return out;
}

function restoreAllWorkspaceFields(all) {
  if (!all) return;
  const put = () => {
    const missing = [];
    for (const [id, v] of Object.entries(all)) {
      const e = document.getElementById(id);
      if (!e) continue;
      if (e.type === 'checkbox') { e.checked = !!v; continue; }
      if (e.tagName === 'SELECT' && v !== '' && ![...e.options].some(o => o.value === String(v))) { missing.push(id); continue; }
      e.value = v;
    }
    return missing;
  };
  put();
  // Let each panel's handlers rebuild their state (visibility, derived rows), then put the raw values back.
  // Recipe selects are skipped: their change handler re-applies the whole recipe (and clears extra LoRAs).
  for (const id of Object.keys(all)) {
    if (!/recipe/i.test(id)) document.getElementById(id)?.dispatchEvent(new Event('change', { bubbles: true }));
  }
  const missing = put();
  // Some option lists (RefMods, LoRAs...) fill in asynchronously: retry those a few times.
  if (missing.length) {
    let tries = 0;
    const retry = () => {
      const left = missing.filter(id => {
        const e = document.getElementById(id);
        if (!e || ![...e.options].some(o => o.value === String(all[id]))) return true;
        e.value = all[id];
        if (!/recipe/i.test(id)) e.dispatchEvent(new Event('change', { bubbles: true }));
        return false;
      });
      missing.splice(0, missing.length, ...left);
      if (missing.length && ++tries < 8) setTimeout(retry, 750);
    };
    setTimeout(retry, 500);
  }
}

function saveWorkspaceNow() {
  if (_wsRestoring || _wsResetting || !appStatus) return;
  try { localStorage.setItem(WORKSPACE_KEY, JSON.stringify(snapshotWorkspace())); } catch {}
}

function scheduleWorkspaceSave() {
  if (_wsRestoring) return;
  clearTimeout(_wsSessionTimer);
  _wsSessionTimer = setTimeout(saveWorkspaceNow, 600);
}

function restoreWorkspaceSession() {
  let snap = null;
  try { snap = JSON.parse(localStorage.getItem(WORKSPACE_KEY) || 'null'); } catch {}
  if (!snap || snap.v !== 1 || !snap.params) return false;
  _wsRestoring = true;
  try {
    for (const k of ['upscale', 'image', 'swap', 'video']) {
      if (snap.params[k]) {
        try { applyMetaParamsToWorkspace(k, snap.params[k]); } catch (e) { console.warn('workspace restore', k, e); }
      }
    }
    if (snap.fields) {
      try { restoreRecipeFields(snap.fields); } catch (e) { console.warn('workspace restore fields', e); }
    }
    if (snap.recipeId && Array.isArray(globalThis.recipes) && globalThis.recipes.some(r => r.id === snap.recipeId)) {
      activeRecipeId = snap.recipeId;
      renderRecipePills();
    }
    if (['video', 'image', 'swap', 'upscale'].includes(snap.task) && task !== snap.task) setTask(snap.task);
    if ((snap.mode === 'pro' || snap.mode === 'beginner') && mode !== snap.mode) setMode(snap.mode);
    if (snap.allFields) {
      try { restoreAllWorkspaceFields(snap.allFields); } catch (e) { console.warn('workspace restore all fields', e); }
    }
  } finally {
    _wsRestoring = false;
  }
  schedulePreview(true);
  return true;
}

function marsWsRestoring() { return _wsRestoring; }

function marsClearWorkspaceSession() {
  _wsResetting = true;
  clearTimeout(_wsSessionTimer);
  try { localStorage.removeItem(WORKSPACE_KEY); } catch {}
}


// Upstream hook points (called from the ESM modules).
function marsAfterRenderExtraLoras(kind) {
  const boxId = kind === 'video' ? 'pvExtraLorasList' : (kind === 'swap' ? 'psExtraLorasList' : 'piExtraLorasList');
  document.querySelectorAll(`#${boxId} > div > select:first-child`).forEach(sel => enhanceSearchSelect(sel));
  const focusBox = _xloraSkipBox || document.activeElement?.closest?.('.xlora') || null;
  renderBeginnerLoras(kind, focusBox);
}

function marsAfterUpdateExtraLora(kind) { renderBeginnerLoras(kind); }

function marsAfterRefreshCompatibilitySelects() {
  const focusBox = document.activeElement?.closest?.('.xlora') || null;
  ['video', 'swap', 'image'].forEach(f => renderBeginnerLoras(f, focusBox));
}

// Local: Ideogram 4.6 (tela 0.5.21+). Its checkpoints come from /api/ideogram (Studio's scan keeps H3 only)
// and sit in their own group in the image model list; the backend builds a separate command for them.
let IDEOGRAM_SCAN = { dits: [], missing: [] };

function isIdeogramCkpt(v) { return String(v || '').toLowerCase().includes('ideogram'); }

function marsAfterFillImgCkpt(prev) {
  const el = document.getElementById('piCkpt');
  if (!el) return;
  el.querySelector('optgroup[data-ideogram]')?.remove();
  const dits = IDEOGRAM_SCAN.dits || [];
  if (dits.length) {
    const g = document.createElement('optgroup');
    g.dataset.ideogram = '1';
    g.label = I18n.text('Ideogram 4.6（文字海报 / 改图 · 12 步）');
    const miss = (IDEOGRAM_SCAN.missing || []).length ? ' ⚠' : '';
    g.innerHTML = dits.map(d => `<option value="${esc(d.filename)}" data-i18n-skip>${esc(d.filename)} (${d.size_gb}G)${miss}</option>`).join('');
    el.appendChild(g);
  }
  if (prev && [...el.options].some(o => o.value === prev)) el.value = prev;
  marsIdeogramUi();
}

// Picking Ideogram switches the size to its 2MP default once (you can still pick 4/8/16MP after);
// leaving it for an H3 model turns 2MP back into 4MP, since H3-Image has no 2MP size.
let _ideoWasOn = null;
let _ideoQuiet = false;  // set while restoring a saved workspace, so the saved size wins

function marsIdeogramUi() {
  const on = isIdeogramCkpt(document.getElementById('piCkpt')?.value);
  const opt2 = document.querySelector('#pImgMp option[value="2mp"]');
  if (opt2) opt2.hidden = !on;
  if (_ideoWasOn !== null && on !== _ideoWasOn && !_ideoQuiet && !_wsRestoring) {
    if (on && state.image.mp !== '2mp') syncImgField('mp', '2mp');
    else if (!on && state.image.mp === '2mp') syncImgField('mp', '4mp');
  }
  _ideoWasOn = on;
  document.getElementById('piSnapbackWrap')?.classList.toggle('hidden', !on);
  document.getElementById('piImgVae')?.closest('div')?.classList.toggle('hidden', on);
  marsIdeogramTextEnc(on);
}

// Ideogram reads Qwen3-VL-8B, not the H3 32B encoders: while an Ideogram model is picked, the image text-encoder
// list shows the 8B files instead (the H3 list and its pick come back when an H3 model is picked again).
let _h3TeHtml = null, _h3TeVal = '', _ideoTeVal = '';
function marsIdeogramTextEnc(on) {
  const el = document.getElementById('piTextEnc');
  if (!el) return;
  const swapped = el.dataset.ideo === '1';
  if (!el._ideoHooked) {  // remember the 8B pick while it shows
    el._ideoHooked = true;
    el.addEventListener('change', () => { if (el.dataset.ideo === '1') _ideoTeVal = el.value; });
  }
  if (on) {
    if (!swapped) { _h3TeHtml = el.innerHTML; _h3TeVal = el.value; }
    else _ideoTeVal = el.value;
    const tes = IDEOGRAM_SCAN.text_encoders || [];
    el.innerHTML = tes.length
      ? tes.map(t => `<option value="${esc(t.filename)}" data-i18n-skip>${esc(t.label)} (${t.size_gb}G)</option>`).join('')
      : `<option value="">${esc(I18n.text('缺 Qwen3-VL 8B 编码器（Ideogram 要用）'))}</option>`;
    el.dataset.ideo = '1';
    if (_ideoTeVal && tes.some(t => t.filename === _ideoTeVal)) el.value = _ideoTeVal;
  } else if (swapped) {
    _ideoTeVal = el.value;
    if (_h3TeHtml != null) el.innerHTML = _h3TeHtml;
    if ([...el.options].some(o => o.value === _h3TeVal)) el.value = _h3TeVal;
    delete el.dataset.ideo;
  }
}
// shared-panels refills every text-encoder list with the H3 files: put the Ideogram list back if it was showing
function marsAfterFillTextEnc() {
  const el = document.getElementById('piTextEnc');
  if (!el) return;
  if (el.dataset.ideo === '1') {  // the refill replaced our 8B list: keep the H3 pick for when H3 comes back
    delete el.dataset.ideo; _h3TeHtml = null;
    if ([...el.options].some(o => o.value === _h3TeVal)) el.value = _h3TeVal;
  }
  marsIdeogramTextEnc(isIdeogramCkpt(document.getElementById('piCkpt')?.value));
}

function marsIdeogramBadge(ckpt) {
  marsIdeogramUi();
  if (!isIdeogramCkpt(ckpt)) return false;
  ['bImgEngineBadge', 'pImgEngineBadge'].forEach(id => {
    const el = document.getElementById(id);
    if (el) { el.className = 'badge b-green'; el.textContent = I18n.text('Ideogram 4.6 · 12 步'); }
  });
  ['bImgEngineNote', 'pImgEngineNote'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    el.style.color = 'var(--ink-3)';
    const miss = (IDEOGRAM_SCAN.missing || []);
    el.textContent = miss.length
      ? I18n.text('Ideogram 缺文件：') + miss.join('、')
      : I18n.text('Ideogram：写几个词点「AI 扩写」，会按 Ideogram 官方 Magic Prompt 的格式扩写成 JSON 描述（有参考图就写成改图指令）；也可以手写英文自然句，要出现的字用引号括起来，参考图用 the first image 指代。不用 CFG、负面词和采样器设置。');
  });
  return true;
}

// Ideogram's magic prompt, run on the Studio LLM (see local_ext.ideogram_magic_prompt). Returns true when it
// took over the AI 扩写 button (Ideogram selected); the result is the JSON caption Ideogram 4.6 was trained on.
function marsIdeogramMagic(btn) {
  if (!isIdeogramCkpt(document.getElementById('piCkpt')?.value)) return false;
  const raw = (state.image.prompt || '').trim();
  if (!raw) { toast(I18n.text('请先写几个词再扩写')); return true; }
  const orig = I18n.sourceText(btn);
  btn.disabled = true;
  btn.textContent = I18n.text('Magic Prompt 扩写中...');
  apiJson('/api/ideogram/magic-prompt', {
    method: 'POST',
    body: JSON.stringify({
      prompt: raw,
      images: (state.image.refs || []).map(x => x.path),
      aspect: state.image.aspect || '9:16', mp: state.image.mp || '2mp',
      size: state.image.aspect === 'custom' ? (globalThis.getActiveCanvasSize?.('image') || '') : '',
    }),
  }).then(res => {
    syncImgField('prompt', res.prompt);
    toast(I18n.text('已按 Ideogram Magic Prompt 格式扩写'));
  }).catch(err => toast(err.message)).finally(() => { btn.disabled = false; btn.textContent = orig; });
  return true;
}

async function loadIdeogram() {
  try { IDEOGRAM_SCAN = await apiJson('/api/ideogram'); } catch { IDEOGRAM_SCAN = { dits: [], missing: [] }; }
  marsAfterFillImgCkpt(document.getElementById('piCkpt')?.value || '');
}

// The workspace snapshot may hold an Ideogram model that only appears once /api/ideogram answers.
function restoreIdeogramCkpt() {
  let snap = null;
  try { snap = JSON.parse(localStorage.getItem(WORKSPACE_KEY) || 'null'); } catch {}
  const want = snap?.allFields?.piCkpt;
  const el = document.getElementById('piCkpt');
  if (el && isIdeogramCkpt(want) && [...el.options].some(o => o.value === want)) {
    el.value = want;
    _ideoQuiet = true;
    try { el.dispatchEvent(new Event('change', { bubbles: true })); } finally { _ideoQuiet = false; }
    const mp = snap?.allFields?.pImgMp;
    if (mp && mp !== state.image.mp) syncImgField('mp', mp);
    const te = snap?.allFields?.piTextEnc;  // the saved 8B pick only exists once the 8B list is showing
    const teEl = document.getElementById('piTextEnc');
    if (te && teEl && [...teEl.options].some(o => o.value === te)) { teEl.value = te; _ideoTeVal = te; }
  }
}

function marsOnBoot() {
  document.addEventListener('mousedown', e => {
    if (_ssOpen && !_ssOpen.pop.contains(e.target) && !_ssOpen.sel._ss.btn.contains(e.target)) ssClose();
  }, true);
  document.addEventListener('scroll', e => {
    if (_ssOpen && !_ssOpen.pop.contains(e.target)) ssClose();
  }, true);
  window.addEventListener('resize', () => ssClose());
  SEARCH_SELECT_IDS.forEach(id => enhanceSearchSelect(document.getElementById(id)));
  ['video', 'swap', 'image'].forEach(f => renderExtraLoras(f));
  loadIdeogram().then(() => { if (!_wsRestoring) restoreIdeogramCkpt(); });
  restoreWorkspaceSession();  // reopen exactly where the page was left
  window.SeqUI?.init();  // 多段
  if (mode === 'pro' && ['standard', 'multiref', 'fl2va', 'shots'].includes(state.video.submode || 'standard')) setVidSubmode('seq');
  document.addEventListener('input', scheduleWorkspaceSave, true);
  document.addEventListener('change', scheduleWorkspaceSave, true);
  document.addEventListener('click', scheduleWorkspaceSave, true);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') saveWorkspaceNow(); });
  window.addEventListener('pagehide', saveWorkspaceNow);
  // Uploads and other async state changes don't always come from an input event.
  setInterval(() => { if (document.visibilityState === 'visible') saveWorkspaceNow(); }, 5000);
}

// ---------------------------------------------------------------------------
// Live sampling preview floating window (idea from KJNodes "Model Preview Override").
// The backend turns tela's half-block HUD picture into a small JPEG per update
// ({preview_frame, preview_info}); this window shows it live, keeps the latest frame of
// every step so earlier steps can be looked at again, and can cancel the running task.
const _pv = { el: null, closed: false, steps: [], live: true, viewStep: 0, total: 0, armTimer: 0, running: false };
const _PV_BOX_KEY = 'mars.pv.box';
const _pvT = s => (globalThis.I18n?.text ? I18n.text(s) : s);

function _pvBuild() {
  if (_pv.el) return _pv.el;
  const el = document.createElement('div');
  el.id = 'marsPv';
  el.className = 'mars-pv hidden';
  el.innerHTML = `
    <div class="mars-pv-head">
      <span class="mars-pv-title">${_pvT('采样预览')}</span>
      <span class="mars-pv-step"></span>
      <button type="button" class="mars-pv-x" title="${_pvT('关闭（下个任务开始时会再弹出）')}">✕</button>
    </div>
    <div class="mars-pv-stage">
      <img class="mars-pv-img" alt="">
      <div class="mars-pv-empty">${_pvT('等待采样开始…')}</div>
      <button type="button" class="mars-pv-back hidden">${_pvT('正在看旧步骤 · 点这里回到实时')}</button>
    </div>
    <div class="mars-pv-strip"></div>
    <div class="mars-pv-info"></div>
    <button type="button" class="mars-pv-cancel" disabled>${_pvT('取消当前任务')}</button>`;
  document.body.appendChild(el);
  _pv.el = el;
  _pv.box = { land: 360, port: 230 };
  try {
    const b = JSON.parse(localStorage.getItem(_PV_BOX_KEY) || 'null') || {};
    if (b.land) _pv.box.land = b.land;
    if (b.port) _pv.box.port = b.port;
    // Only a dragged window has a saved spot; otherwise keep the bottom-right corner.
    if (b.left && b.top) Object.assign(el.style, { left: b.left, top: b.top, right: 'auto', bottom: 'auto' });
  } catch {}
  _pv.orient = 'land';
  el.style.width = _pv.box.land + 'px';
  const saveBox = () => {
    try { localStorage.setItem(_PV_BOX_KEY, JSON.stringify({ left: el.style.left || '', top: el.style.top || '', land: _pv.box.land, port: _pv.box.port })); } catch {}
  };
  _pv.saveBox = saveBox;
  // The resize grip only changes the width; the height follows the task's aspect ratio.
  new ResizeObserver(() => {
    if (el.classList.contains('hidden') || _pv.sizing) return;
    _pv.box[_pv.orient] = el.offsetWidth;
    saveBox();
  }).observe(el);
  // Match the stage to the picture tela is making (portrait, landscape, square...).
  el.querySelector('.mars-pv-img').addEventListener('load', ev => {
    const { naturalWidth: w, naturalHeight: h } = ev.target;
    if (!w || !h) return;
    const ratio = `${w} / ${h}`;
    const stage = el.querySelector('.mars-pv-stage');
    if (stage.style.aspectRatio === ratio) return;
    _pv.sizing = true;
    stage.style.aspectRatio = ratio;
    _pv.orient = w >= h ? 'land' : 'port';
    el.style.width = _pv.box[_pv.orient] + 'px';
    requestAnimationFrame(() => { _pv.sizing = false; });
  });
  // Drag by the title bar; keep the window on screen.
  const head = el.querySelector('.mars-pv-head');
  head.addEventListener('pointerdown', ev => {
    if (ev.target.closest('button')) return;
    const r = el.getBoundingClientRect();
    const dx = ev.clientX - r.left, dy = ev.clientY - r.top;
    head.setPointerCapture(ev.pointerId);
    const move = e => {
      const x = Math.min(Math.max(0, e.clientX - dx), innerWidth - 80);
      const y = Math.min(Math.max(0, e.clientY - dy), innerHeight - 40);
      Object.assign(el.style, { left: x + 'px', top: y + 'px', right: 'auto', bottom: 'auto' });
    };
    const up = () => { head.removeEventListener('pointermove', move); head.removeEventListener('pointerup', up); saveBox(); };
    head.addEventListener('pointermove', move);
    head.addEventListener('pointerup', up);
  });
  el.querySelector('.mars-pv-x').onclick = () => { _pv.closed = true; el.classList.add('hidden'); };
  el.querySelector('.mars-pv-back').onclick = () => _pvGoLive();
  // Cancel needs a second click within 3 s so a stray click doesn't kill a long render.
  const cancel = el.querySelector('.mars-pv-cancel');
  cancel.onclick = async () => {
    if (!cancel.classList.contains('armed')) {
      cancel.classList.add('armed');
      cancel.textContent = _pvT('再点一次确认取消');
      clearTimeout(_pv.armTimer);
      _pv.armTimer = setTimeout(() => { cancel.classList.remove('armed'); cancel.textContent = _pvT('取消当前任务'); }, 3000);
      return;
    }
    clearTimeout(_pv.armTimer);
    cancel.classList.remove('armed');
    cancel.disabled = true;
    cancel.textContent = _pvT('正在停止…');
    if (globalThis.cancelTask) await globalThis.cancelTask();
    else await fetch('/api/task/cancel', { method: 'POST' }).catch(() => {});
  };
  return el;
}

function _pvShowStep(n) {
  const el = _pv.el, f = _pv.steps[n];
  if (!el || !f) return;
  el.querySelector('.mars-pv-img').src = 'data:image/jpeg;base64,' + f;
  el.querySelectorAll('.mars-pv-thumb').forEach(t => t.classList.toggle('on', +t.dataset.step === n));
}

function _pvGoLive() {
  _pv.live = true;
  _pv.el?.querySelector('.mars-pv-back')?.classList.add('hidden');
  const last = _pv.steps.length - 1;
  if (last >= 0) _pvShowStep(last);
}

function _pvRenderStrip() {
  const strip = _pv.el.querySelector('.mars-pv-strip');
  for (let n = 1; n < _pv.steps.length; n++) {
    if (!_pv.steps[n]) continue;
    let t = strip.querySelector(`[data-step="${n}"]`);
    if (!t) {
      t = document.createElement('img');
      t.className = 'mars-pv-thumb';
      t.dataset.step = n;
      t.title = '#' + n;
      t.onclick = () => {
        if (!_pv.live && _pv.viewStep === n) { _pvGoLive(); return; }
        _pv.live = false; _pv.viewStep = n;
        _pv.el.querySelector('.mars-pv-back').classList.remove('hidden');
        _pvShowStep(n);
      };
      strip.appendChild(t);
    }
    t.src = 'data:image/jpeg;base64,' + _pv.steps[n];
  }
}

function marsPreviewReset() {
  const el = _pvBuild();
  _pv.closed = false; _pv.steps = []; _pv.live = true; _pv.total = 0; _pv.running = true;
  el.querySelector('.mars-pv-strip').innerHTML = '';
  el.querySelector('.mars-pv-img').removeAttribute('src');
  el.querySelector('.mars-pv-empty').classList.remove('hidden');
  el.querySelector('.mars-pv-back').classList.add('hidden');
  el.querySelector('.mars-pv-step').textContent = '';
  el.querySelector('.mars-pv-info').textContent = '';
  const c = el.querySelector('.mars-pv-cancel');
  c.disabled = false; c.classList.remove('armed'); c.textContent = _pvT('取消当前任务');
}

function marsPreviewFrame(msg) {
  const el = _pvBuild();
  if (!_pv.running) marsPreviewReset();
  if (_pv.closed) return;
  el.classList.remove('hidden');
  el.querySelector('.mars-pv-empty').classList.add('hidden');
  const info = msg.preview_info || [];
  let step = 0;
  for (const ln of info) {
    const m = /step\s+(\d+)\s*\/\s*(\d+)/i.exec(ln);
    if (m) { step = +m[1]; _pv.total = +m[2]; break; }
  }
  const idx = step || Math.max(1, _pv.steps.length - 1);
  _pv.steps[idx] = msg.preview_frame;
  el.querySelector('.mars-pv-step').textContent = step ? `${step} / ${_pv.total}` : '';
  // Only the useful status lines; tela's own progress bar glyphs are dropped.
  el.querySelector('.mars-pv-info').textContent = info
    .filter(l => /vram|compute|s\/step|→/i.test(l))
    .map(l => l.replace(/\s{2,}/g, '  '))
    .join('\n');
  if (_pv.live) _pvShowStep(idx);
  _pvRenderStrip();
}

function marsPreviewIdle() {
  if (!_pv.el || !_pv.running) return;
  _pv.running = false;
  const c = _pv.el.querySelector('.mars-pv-cancel');
  c.disabled = true; c.classList.remove('armed'); c.textContent = _pvT('任务已结束');
}

Object.assign(globalThis, {
  _mirrorNumInput, snapshotRecipeFields, restoreRecipeFields, enhanceSearchSelect, ssOpenFor, ssClose,
  marsEnhanceSearchSelect: enhanceSearchSelect,
  renderBeginnerLoras, audioLockPayload, marsAfterRenderExtraLoras, marsAfterUpdateExtraLora,
  marsAfterRefreshCompatibilitySelects, marsOnBoot, marsAfterFillImgCkpt, marsIdeogramBadge, marsIdeogramMagic, saveWorkspaceNow, marsClearWorkspaceSession, marsWsRestoring,
  marsPreviewReset, marsPreviewFrame, marsPreviewIdle,
});

// ------------------------------------------------------------------ Local: dialogue helper
// H3 dialogue format (same as the AI prompt rules): (S1) says: <d>[Chinese] line</d>
// "+ 台词" inserts one line at the caret, alternating speakers; speaker lines get a colour band behind the text.
const DIALOG_HL_SELECTOR = '#bVidPrompt, #pVidPrompt, #promptExpandTextarea, textarea.sq-ta[data-seg]';

function _dialogNextSpeaker(text, caret) {
  const all = [...text.matchAll(/\(S(\d+)\)/g)];
  if (!all.length) return 1;
  const ids = [...new Set(all.map(m => Number(m[1])))].sort((a, b) => a - b);
  const before = all.filter(m => m.index < caret);
  const last = before.length ? Number(before[before.length - 1][1]) : ids[ids.length - 1];
  if (ids.length < 2) return last === 1 ? 2 : 1;
  return ids[(ids.indexOf(last) + 1) % ids.length];
}

function telaInsertDialog(target) {
  const ta = typeof target === 'string' ? document.getElementById(target) : target;
  if (!ta) return;
  const v = ta.value, pos = ta.selectionStart ?? v.length, end = ta.selectionEnd ?? pos;
  const n = _dialogNextSpeaker(v, pos);
  const lang = String(window.I18n?.language || 'zh-CN').startsWith('zh') ? 'Chinese' : 'English';
  const head = `(S${n}) says: <d>[${lang}] `;
  const picked = v.slice(pos, end);
  const lead = pos > 0 && v[pos - 1] !== '\n' ? '\n' : '';
  ta.value = v.slice(0, pos) + lead + head + picked + '</d>' + v.slice(end);
  const caret = pos + lead.length + head.length + picked.length;
  ta.focus();
  ta.setSelectionRange(caret, caret);
  ta.dispatchEvent(new Event('input', { bubbles: true }));
  if (ta.selectionStart !== caret) ta.setSelectionRange(caret, caret);
}

function _dialogEsc(s) { return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }

function _dialogPaint(ta, back) {
  const t = ta.value;
  let html = '', at = 0;
  for (const m of t.matchAll(/\(S(\d+)\)[^\n]*?(?:<\/d>|(?=\n)|$)/g)) {
    if (!m[0]) continue;
    html += _dialogEsc(t.slice(at, m.index)) + `<mark class="dlg-s dlg-s${(Number(m[1]) - 1) % 4 + 1}">${_dialogEsc(m[0])}</mark>`;
    at = m.index + m[0].length;
  }
  html += _dialogEsc(t.slice(at)) + (t.endsWith('\n') ? ' ' : '');
  back.innerHTML = html;
  const cs = getComputedStyle(ta);
  back.style.left = cs.borderLeftWidth; back.style.top = cs.borderTopWidth;
  back.style.width = ta.clientWidth + 'px'; back.style.height = ta.clientHeight + 'px';
  back.scrollTop = ta.scrollTop;
  ta._dlgLast = t;
}

function telaDialogHL(ta) {
  if (!ta || ta._dlgHL || !ta.parentNode) return;
  ta._dlgHL = true;
  const cs = getComputedStyle(ta);
  const wrap = document.createElement('div');
  wrap.className = 'dlg-hl-wrap';
  const back = document.createElement('div');
  back.className = 'dlg-hl-back';
  back.setAttribute('aria-hidden', 'true');
  back.setAttribute('data-i18n-skip', '');
  ['fontFamily', 'fontSize', 'fontWeight', 'lineHeight', 'letterSpacing', 'paddingTop', 'paddingRight', 'paddingBottom',
    'paddingLeft', 'tabSize', 'textIndent', 'borderRadius'].forEach(k => { back.style[k] = cs[k]; });
  const focused = document.activeElement === ta;
  ta.parentNode.insertBefore(wrap, ta);
  wrap.appendChild(back);
  wrap.appendChild(ta);
  if (focused) ta.focus();
  ta.classList.add('dlg-hl-ta');
  const paint = () => _dialogPaint(ta, back);
  ta.addEventListener('input', paint);
  ta.addEventListener('scroll', () => { back.scrollTop = ta.scrollTop; });
  if (window.ResizeObserver) new ResizeObserver(paint).observe(ta);
  ta._dlgPaint = paint;
  paint();
}

function _dialogScan(root) {
  if (!root || !root.querySelectorAll) return;
  if (root.matches?.(DIALOG_HL_SELECTOR)) telaDialogHL(root);
  root.querySelectorAll(DIALOG_HL_SELECTOR).forEach(telaDialogHL);
}

document.addEventListener('DOMContentLoaded', () => {
  _dialogScan(document.body);
  new MutationObserver(list => list.forEach(r => r.addedNodes.forEach(n => n.nodeType === 1 && _dialogScan(n))))
    .observe(document.body, { childList: true, subtree: true });
  // values set from code (state sync, AI 写词, recipes) fire no input event: repaint visible boxes when they change
  setInterval(() => document.querySelectorAll('.dlg-hl-ta').forEach(ta => {
    if (ta.offsetParent && ta._dlgLast !== ta.value) ta._dlgPaint?.();
  }), 600);
});


// ------------------------------------------------------------------ Local: LoRA on/off switches
// Beginner and Pro show the same LoRA, so their switches mirror each other. Off = kept in the params
// (reuse / reload bring it back) but not rendered (backend: local_ext.apply_lora_switches).
const LORA_SWITCH_MIRROR = { pvLoraOn: 'bVidLoraOn', bVidLoraOn: 'pvLoraOn', psLoraOn: 'bSwapLoraOn', bSwapLoraOn: 'psLoraOn',
  piLoraOn: 'bImgLoraOn', bImgLoraOn: 'piLoraOn' };
const LORA_SWITCH_SELECT = { pvLoraOn: 'pvLora', bVidLoraOn: 'bVidLora', pvLora2On: 'pvLora2', psLoraOn: 'psLora',
  bSwapLoraOn: 'bSwapLora', piLoraOn: 'piLora', bImgLoraOn: 'bImgLora' };

function _loraDim(id) {
  const sw = document.getElementById(id), sel = document.getElementById(LORA_SWITCH_SELECT[id]);
  if (sw && sel?.parentElement) sel.parentElement.classList.toggle('lora-off', !sw.checked);
}

function telaLoraToggle(el) {
  const other = document.getElementById(LORA_SWITCH_MIRROR[el.id]);
  if (other && other.checked !== el.checked) other.checked = el.checked;
  _loraDim(el.id);
  if (other) _loraDim(other.id);
  if (/^pv/.test(el.id) && typeof markProCustom === 'function') markProCustom();
  if (typeof schedulePreview === 'function') schedulePreview();
}

function telaLoraOn(id) { const e = document.getElementById(id); return !e || e.checked; }

function telaSetLoraSwitch(id, on) {
  const e = document.getElementById(id);
  if (!e) return;
  e.checked = on !== false;
  telaLoraToggle(e);
}

document.addEventListener('DOMContentLoaded', () => {
  setTimeout(() => Object.keys(LORA_SWITCH_SELECT).forEach(_loraDim), 1500);
});

// Local: a click anywhere else closes an opened reuse-params menu
document.addEventListener('click', e => {
  document.querySelectorAll('.reuse-wrap.open').forEach(w => { if (!w.contains(e.target)) w.classList.remove('open'); });
});

// Local: keep the outpaint editor on the first reference picture while that mode is open
setInterval(() => {
  const sub = globalThis.state?.image?.submode;
  if (sub === 'outpaint' && document.getElementById('opEditor')?.offsetParent) globalThis.TelaOutpaint?.sync();
  if ((sub === 'boxedit' || sub === 'layout') && document.getElementById(sub === 'layout' ? 'lbEditor' : 'beEditor')?.offsetParent) globalThis.TelaBoxes?.sync();
}, 600);
