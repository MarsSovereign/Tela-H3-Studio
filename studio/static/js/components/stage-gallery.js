/* ============================================================================
 * Tela Studio Shared 4-Stage Media Viewer, X-Ray/PiP Swap Stage,
 * Paginated Output Gallery & Workspace Parameter Replay
 * ========================================================================== */

import {
  state,
  GAL_PAGE_SIZE,
  SchemaMigrator,
} from '../core/store-schema.js';
import {
  esc,
  toast,
  registerActions,
  invokeAction,
  _parseSizePairJs,
} from '../core/binding-actions.js';
import { callApiJson } from '../core/api-stream.js';
import {
  inferVideoTargetRoleJs,
  refreshCompatibilitySelects,
  renderDialList,
  renderExtraLoras,
  setTask,
  syncBatchField,
  syncChainedUpscale,
  syncControlField,
  syncLatentUpscale,
  syncSparkReblockReuse,
  updateImgEngineBadge,
} from './shared-panels.js';
import {
  _classifyRatioJs,
  _normalizeRefmodItems,
  applySuggestedMediaAspect,
  renderRefmodLists,
} from './media-prompt.js';
import {
  renderImgRefList,
  renderInpaintDrops,
  renderUpscaleDrops,
  setImgSubmode,
  syncImgField,
  syncInpaintField,
  syncUpscaleField,
} from '../workspaces/image-upscale.js';
import {
  _findSameFamilyLoraForRole,
  _shotBaseName,
  drawSig,
  onVidDurPreset,
  renderSwapDrops,
  renderSwapExtraList,
  renderVidDrops,
  renderVidMultiList,
  setShotsMode,
  setSwapCharType,
  setSwapEngine,
  setVidSubmode,
  syncExtendField,
  syncShotsFollowFirst,
  syncShotsSplitExport,
  syncSwapField,
  syncVidField,
  updateBeginnerSyncBanner,
} from '../workspaces/video-swap.js';

function _sgGetI18n() {
  return typeof I18n !== 'undefined' ? I18n : globalThis.I18n;
}

function _sgSetIfOpt(id, val, fb) {
  const el = document.getElementById(id);
  if (!el || val == null) return;
  el.value = [...el.options].some(o => o.value === val) ? val : (fb ?? el.value);
}

function _sgApplyChainedUpscaleParams(kind, p, withInterval = true) {
  syncChainedUpscale(kind, 'upscaler', p.upscaler || 'off');
  if (p.upscaler_scale != null) syncChainedUpscale(kind, 'scale', p.upscaler_scale);
  if (p.upscaler_quant != null) syncChainedUpscale(kind, 'quant', p.upscaler_quant);
  if (p.upscaler_detail != null) syncChainedUpscale(kind, 'detail', p.upscaler_detail);
  if (withInterval && p.upscaler_interval != null) syncChainedUpscale(kind, 'interval', p.upscaler_interval);
  if (p.upscaler_color_fix != null) syncChainedUpscale(kind, 'colorFix', p.upscaler_color_fix);
  if (p.upscaler_tile != null) syncChainedUpscale(kind, 'tile', p.upscaler_tile);
}

function _sgApplyLatentUpscaleParams(kind, px, p) {
  syncLatentUpscale(kind, 'latentUpscaler', p.latent_upscaler || 'off');
  _sgSetIfOpt(px + 'LuMode', p.latent_upscaler_mode || 'split', 'split');
  syncLatentUpscale(kind, 'mode', p.latent_upscaler_mode || 'split');
  const s1El = document.getElementById(px + 'LuS1');
  if (s1El) s1El.value = (p.latent_upscaler_s1 && Number(p.latent_upscaler_s1) > 0) ? p.latent_upscaler_s1 : '';
  syncLatentUpscale(kind, 's1', p.latent_upscaler_s1 || 0);
  const s2El = document.getElementById(px + 'LuS2');
  if (s2El) s2El.value = (p.latent_upscaler_s2 && Number(p.latent_upscaler_s2) > 0) ? p.latent_upscaler_s2 : '';
  syncLatentUpscale(kind, 's2', p.latent_upscaler_s2 || 0);
  syncLatentUpscale(kind, 'denoise', p.latent_upscaler_denoise ?? 0.45);
}

function _sgApplyV0521Fields(px, p) {
  const gEl = document.getElementById(px + 'Guidance');
  if (gEl) {
    const g = String(p.guidance ?? '').trim();
    gEl.value = (g.toLowerCase() === 'off' || g.toLowerCase() === 'none') ? '' : g;
  }
  const sEl = document.getElementById(px + 'Slg');
  if (sEl) {
    const s = String(p.slg ?? '').trim();
    sEl.value = (s.toLowerCase() === 'off' || s.toLowerCase() === 'none') ? '' : s;
  }
  const resVal = String(p.refiner_residency || 'auto');
  const resEl = document.getElementById(px + 'RefinerRes');
  if (resEl) {
    if (resEl.options?.length) _sgSetIfOpt(px + 'RefinerRes', resVal, 'auto');
    else resEl.value = resVal;
  }
  const metaVal = String(p.metadata_mode || 'embed');
  const metaEl = document.getElementById(px + 'MetaMode');
  if (metaEl) {
    if (metaEl.options?.length) _sgSetIfOpt(px + 'MetaMode', metaVal, 'embed');
    else metaEl.value = metaVal;
  }
}

/* ================= GALLERY LOAD & COMPLETION SYNC ================= */

export async function loadGallery() {
  try {
    const data = await callApiJson('/api/gallery');
    galleryItems = data.items || [];
    renderGallery();
  } catch {}
}

export async function refreshGallerySafe() {
  if (_galleryReloadPromise) return _galleryReloadPromise;
  _galleryReloadPromise = loadGallery().finally(() => { _galleryReloadPromise = null; });
  return _galleryReloadPromise;
}

export async function syncGalleryForCompletedTask(snap) {
  const rawSeq = snap?.completion_seq;
  if (rawSeq === undefined || rawSeq === null) return;
  const seq = Number(rawSeq) || 0;
  if (seq <= lastSeenCompletionSeq) return;
  lastSeenCompletionSeq = seq;

  const comp = snap?.last_completed || null;
  if (comp && comp.status === 'failed' && snap?.active) {
    toast(_sgGetI18n().text('❌ ' + (comp.error || '队列中有一项任务失败，请查看日志')));
  }
  await refreshGallerySafe();
  if (document.getElementById('taskDrawerModal')?.classList.contains('open')) {
    invokeAction('loadHistoryList');
  }
  if (comp && comp.status === 'done' && ['swap', 'video', 'image', 'upscale'].includes(comp.kind)) {
    const resObj = comp.result || {
      kind: comp.kind,
      name: comp.output_name,
      rel: comp.output_rel || comp.output_name,
      url: comp.result_url,
      orig_url: comp.orig_url || '',
    };
    const found = galleryItems.find(x => (x.rel || x.name) === (resObj.rel || resObj.name)) || resObj;
    if (comp.kind === task && found) {
      activeStageItem = found;
      renderActiveStage();
      renderGallery();
    }
  }
}

/* ================= 4-STAGE VIEWER & PAGINATED GALLERY ================= */

export function selectGalleryItem(item) {
  activeStageItem = item;
  if (item.kind && item.kind !== task) setTask(item.kind);
  else renderActiveStage();
  renderGallery();
}

export function pauseAllStageVideos() {
  ['vidSwapOrig', 'vidSwapOut', 'vidCurtOrig', 'vidCurtOut', 'vidXrayOrig', 'vidXrayOut', 'vidMainOut', 'vidUpOut'].forEach(id => {
    const v = document.getElementById(id);
    if (v) { try { v.pause(); } catch {} }
  });
}

export function clearActiveStage() {
  pauseAllStageVideos();
  activeStageItem = null;
  ['vidSwapOrig', 'vidSwapOut', 'vidCurtOrig', 'vidCurtOut', 'vidXrayOrig', 'vidXrayOut', 'vidMainOut', 'vidUpOut', 'imgUpOut', 'imgMainOut'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    try { el.removeAttribute?.('src'); if ('src' in el) el.src = ''; } catch {}
  });
  ['stSwapMeta', 'stVidMeta', 'stImgMeta', 'stUpMeta'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.textContent = '';
  });
  renderActiveStage();
  renderGallery();
}

export function renderActiveStage() {
  pauseAllStageVideos();
  const it = activeStageItem;
  if (task === 'swap') {
    const has = !!(it && it.kind === 'swap');
    ['stSwapMedia', 'stSwapDl', 'stSwapLastFrame', 'stSwapToUp', 'stSwapClear'].forEach(id => document.getElementById(id)?.classList.toggle('hidden', !has));
    document.getElementById('stSwapEmpty')?.classList.toggle('hidden', has);
    document.getElementById('stSwapReuse')?.classList.toggle('hidden', !(has && it.meta?.params));
    if (has) {
      const seedTag = (it.meta?.seed != null && Number(it.meta.seed) >= 0) ? `seed=${it.meta.seed}` : '';
      const durTag = it.meta?.duration ? `${it.meta.duration}s` : '';
      document.getElementById('stSwapMeta').textContent = [it.meta?.size || '', durTag, seedTag, it.time_str || ''].filter(Boolean).join(' · ');
      document.getElementById('stSwapDl').href = it.url;
      ['vidSwapOut', 'vidCurtOut', 'vidXrayOut'].forEach(id => { const el = document.getElementById(id); if (el) el.src = it.url; });
      ['vidSwapOrig', 'vidCurtOrig', 'vidXrayOrig'].forEach(id => { const el = document.getElementById(id); if (el) el.src = it.orig_url || it.url; });
      pauseAllStageVideos();
    }
  } else if (task === 'video') {
    const has = !!(it && it.kind === 'video');
    ['stVidMedia', 'stVidDl', 'stVidLastFrame', 'stVidToUp', 'stVidClear'].forEach(id => document.getElementById(id)?.classList.toggle('hidden', !has));
    document.getElementById('stVidEmpty')?.classList.toggle('hidden', has);
    document.getElementById('stVidReuse')?.classList.toggle('hidden', !(has && it.meta?.params));
    if (has) {
      const seedTag = (it.meta?.seed != null && Number(it.meta.seed) >= 0) ? `seed=${it.meta.seed}` : '';
      document.getElementById('stVidMeta').textContent = [it.meta?.size || '', it.meta?.seconds ? `${it.meta.seconds}s` : '', seedTag, it.size_mb ? `${it.size_mb}MB` : ''].filter(Boolean).join(' · ');
      document.getElementById('stVidDl').href = it.url;
      const mv = document.getElementById('vidMainOut');
      mv.src = it.url;
      try { mv.pause(); } catch {}
    }
  } else if (task === 'upscale') {
    const has = !!(it && it.kind === 'upscale');
    ['stUpMedia', 'stUpDl', 'stUpAgain', 'stUpClear'].forEach(id => document.getElementById(id)?.classList.toggle('hidden', !has));
    document.getElementById('stUpEmpty')?.classList.toggle('hidden', has);
    document.getElementById('stUpReuse')?.classList.toggle('hidden', !(has && it.meta?.params));
    const imgUp = document.getElementById('imgUpOut');
    const vidUp = document.getElementById('vidUpOut');
    if (has) {
      const isVid = !/\.(png|jpe?g|webp)$/i.test(it.name || it.url || '');
      const seedTag = (it.meta?.seed != null && Number(it.meta.seed) >= 0) ? `seed=${it.meta.seed}` : '';
      document.getElementById('stUpMeta').textContent = [it.meta?.upscaler_family || '超分', `${it.meta?.scale || 2}×`, it.meta?.size || '', seedTag, it.size_mb ? `${it.size_mb}MB` : ''].filter(Boolean).join(' · ');
      document.getElementById('stUpDl').href = it.url;
      imgUp?.classList.toggle('hidden', isVid);
      vidUp?.classList.toggle('hidden', !isVid);
      if (isVid && vidUp) { vidUp.src = it.url; try { vidUp.pause(); } catch {} }
      else if (imgUp) imgUp.src = it.url;
    } else {
      imgUp?.classList.add('hidden');
      vidUp?.classList.add('hidden');
    }
  } else {
    const has = !!(it && it.kind === 'image');
    document.getElementById('stImgEmpty')?.classList.toggle('hidden', has);
    document.getElementById('stImgMedia')?.classList.toggle('hidden', !has);
    ['stImgToSwap', 'stImgToVid', 'stImgToUp', 'stImgClear', 'stImgDl'].forEach(id => document.getElementById(id)?.classList.toggle('hidden', !has));
    document.getElementById('stImgReuse')?.classList.toggle('hidden', !(has && it.meta?.params));
    if (has) {
      const seedTag = (it.meta?.seed != null && Number(it.meta.seed) >= 0) ? `seed=${it.meta.seed}` : '';
      document.getElementById('stImgMeta').textContent = [it.meta?.size || '', it.meta?.used_h3_image_dit ? 'H3-Image' : '单帧', seedTag, it.size_mb ? `${it.size_mb}MB` : ''].filter(Boolean).join(' · ');
      document.getElementById('stImgDl').href = it.url;
      document.getElementById('imgMainOut').src = it.url;
    }
  }
}

export function handoffActiveToUpscale() {
  if (!activeStageItem || !activeStageItem.path) return toast('请先选择一个已生成的成片');
  state.upscale.inputPath = activeStageItem.path;
  state.upscale.inputUrl = activeStageItem.url;
  state.upscale.inputName = activeStageItem.name || _shotBaseName(activeStageItem.path);
  state.upscale.inputMediaType = /\.(png|jpe?g|webp)$/i.test(state.upscale.inputName) ? 'image' : 'video';
  state.upscale.inputMeta = (activeStageItem.width && activeStageItem.height) ? { width: activeStageItem.width, height: activeStageItem.height } : null;
  renderUpscaleDrops();
  setTask('upscale');
  toast('已载入至「高清超分」，可立即开始 2×/4× 超分');
}

export function selectGalleryByName(rel) {
  const g = (galleryItems || []).find(x => (x.rel || x.name) === rel || x.name === rel);
  if (g) selectGalleryItem(g);
}

export function setGalPage(val, isDelta = false) {
  const cur = galPageByTask[task] || 1;
  galPageByTask[task] = isDelta ? (cur + Number(val || 0)) : Number(val || 1);
  renderGallery();
}

export function renderGallery() {
  const row = document.getElementById('galRow');
  if (!row) return;
  const i18n = _sgGetI18n();
  const pager = document.getElementById('galPager');
  const pInfo = document.getElementById('galPageInfo');
  const pPrev = document.getElementById('galPrevBtn');
  const pNext = document.getElementById('galNextBtn');
  const titles = { swap: '最近换人', video: '最近视频', image: '最近生图', upscale: '最近超分' };
  const empties = {
    swap: '暂无换人作品，生成后会自动展示在这里',
    video: '暂无视频作品，生成后会自动展示在这里',
    image: '暂无生图作品，生成后会自动展示在这里',
    upscale: '暂无超分作品，超分完成后会自动展示在这里'
  };
  const titleEl = document.getElementById('galTitle');
  if (titleEl) titleEl.textContent = `${titles[task] || '最近作品'}（点击回看 / 复用参数）`;
  const list = (galleryItems || []).filter(g => g.kind === task);
  if (!list.length) {
    row.innerHTML = `<div class="sub" style="grid-column:1/-1;text-align:center;padding:14px;">${empties[task] || '暂无历史作品，生成后会自动展示在这里'}</div>`;
    pager?.classList?.add('hidden');
    return;
  }
  const total = list.length;
  const totalPages = Math.max(1, Math.ceil(total / GAL_PAGE_SIZE));
  const curPage = Math.max(1, Math.min(totalPages, Number(galPageByTask[task]) || 1));
  galPageByTask[task] = curPage;
  const slice = list.slice((curPage - 1) * GAL_PAGE_SIZE, curPage * GAL_PAGE_SIZE);
  if (pager) pager.classList?.toggle('hidden', totalPages <= 1);
  if (pInfo) pInfo.textContent = i18n.text(`${curPage} / ${totalPages} · 共 ${total} 项`);
  if (pPrev) pPrev.disabled = curPage <= 1;
  if (pNext) pNext.disabled = curPage >= totalPages;

  const tagMap = { swap: '换人', video: '视频', image: '图片', upscale: '超分' };
  row.innerHTML = slice.map(g => {
    const key = g.rel || g.name;
    const isAct = activeStageItem && ((activeStageItem.rel || activeStageItem.name) === key);
    const orientCls = g.orientation === 'portrait' ? 'gal-portrait' : (g.orientation === 'square' ? 'gal-square' : 'gal-landscape');
    const isImgCard = g.kind === 'image' || (g.kind === 'upscale' && /\.(png|jpe?g|webp)$/i.test(g.name || g.url || ''));
    return `
    <div class="gal-card ${isAct ? 'active' : ''}" data-rel="${esc(key)}" onclick="selectGalleryByName(this.dataset.rel)">
      <div class="gal-th ${orientCls}">
        ${isImgCard ? `<img src="${esc(g.url)}" loading="lazy" />` : `<video src="${esc(g.url)}" muted preload="metadata"></video>`}
        <span class="gal-t">${tagMap[g.kind] || g.kind}</span>
        <button class="gal-x" title="删除作品" data-kind="${esc(g.kind)}" data-name="${esc(g.name)}" data-rel="${esc(key)}" onclick="event.stopPropagation();deleteGallery(this.dataset.kind,this.dataset.name,this.dataset.rel)">×</button>
      </div>
      <div data-i18n-skip class="gal-n mono" title="${esc(key)}">${esc(key)}</div>
    </div>`;
  }).join('');
}

export async function deleteGallery(kind, name, rel = '') {
  const disp = rel || name;
  const i18n = _sgGetI18n();
  if (!confirm(i18n.text('确定删除作品 ' + i18n.protect(disp) + '？'))) return;
  try {
    await callApiJson('/api/gallery/delete', { method: 'POST', body: JSON.stringify({ kind, name, rel: rel || name }) });
    if (activeStageItem && ((activeStageItem.rel || activeStageItem.name) === disp)) activeStageItem = null;
    await loadGallery();
    renderActiveStage();
    toast('已删除');
  } catch (err) { toast(err.message); }
}

export async function extractLastFrameToVideo(kindArg = '', relArg = '') {
  const kind = kindArg || activeStageItem?.kind || '';
  const rel = relArg || activeStageItem?.rel || activeStageItem?.name || '';
  if (!['video', 'swap'].includes(kind) || !rel) {
    return toast('请先选择一个已生成的视频作品');
  }
  try {
    toast('正在提取视频最后一帧...');
    const res = await callApiJson('/api/extract-last-frame', {
      method: 'POST',
      body: JSON.stringify({ kind, rel, name: rel })
    });
    invokeAction('closeTaskDrawer');
    const prevVidLora = state.video.lora;
    if (state.video.submode === 'fl2va') {
      state.video.firstPath = res.path;
      state.video.firstUrl = res.url;
      state.video.firstName = res.name;
      state.video.firstMeta = null;
    } else {
      state.video.singlePath = res.path;
      state.video.singleUrl = res.url;
      state.video.singleName = res.name;
      state.video.singleMeta = null;
      setVidSubmode('standard');
      if (prevVidLora && prevVidLora !== 'auto' && prevVidLora !== 'none') {
        const mapped = _findSameFamilyLoraForRole(prevVidLora, inferVideoTargetRoleJs());
        if (mapped) syncVidField('lora', mapped, { silent: true });
      }
    }
    setTask('video');
    renderVidDrops();
    const frameMeta = (res.width && res.height)
      ? { probed: true, width: res.width, height: res.height, suggested_aspect: _classifyRatioJs(res.width, res.height) }
      : null;
    applySuggestedMediaAspect('video', frameMeta, res.url);
    invokeAction('schedulePreview', true);
    toast('已提取视频尾帧并设为下一段视频首帧');
  } catch (err) {
    toast(err.message);
  }
}

export function handoffImage(dest) {
  if (!activeStageItem || activeStageItem.kind !== 'image' || !activeStageItem.path) return;
  if (dest === 'swap') {
    state.swap.rolePath = activeStageItem.path;
    state.swap.roleUrl = activeStageItem.url;
    state.swap.roleName = activeStageItem.name;
    renderSwapDrops();
    setTask('swap');
    toast('已将此图直接设为「视频换人」角色图');
  } else {
    state.video.singlePath = activeStageItem.path;
    state.video.singleUrl = activeStageItem.url;
    state.video.singleName = activeStageItem.name;
    state.video.singleMeta = (activeStageItem.width && activeStageItem.height)
      ? { probed: true, width: activeStageItem.width, height: activeStageItem.height, suggested_aspect: activeStageItem.aspect }
      : null;
    setVidSubmode('standard');
    renderVidDrops();
    setTask('video');
    applySuggestedMediaAspect('video', state.video.singleMeta, activeStageItem.url);
    toast('已将此图直接设为「视频生成」首帧图');
  }
}

export function reuseActiveStageMeta() {
  const p = activeStageItem?.meta?.params;
  if (!p) return toast('该作品无保存的参数元数据');
  applyMetaParamsToWorkspace(activeStageItem.kind, p);
  toast('已从 .meta.json 完整恢复该作品参数');
}

/* ================= WORKSPACE PARAMETER REPLAY (WITH SCHEMA MIGRATION) ================= */

export function applyMetaParamsToWorkspace(kind, rawParams) {
  const p = SchemaMigrator.migrateWorkspaceObject(rawParams);
  if (!p || !['video', 'image', 'swap', 'upscale'].includes(kind)) return;
  if (task !== kind) setTask(kind);
  const _restoreUploadUrl = (pathStr) => {
    const s = String(pathStr || '').trim();
    const bn = _shotBaseName(s);
    if (!bn) return '';
    if (/[\\/]uploads[\\/]/i.test(s)) return '/outputs/uploads/' + encodeURIComponent(bn);
    const outM = s.match(/[\\/]outputs[\\/](videos|swaps|images|upscales)[\\/](.+)$/i);
    if (outM) return '/outputs/' + outM[1].toLowerCase() + '/' + outM[2].replace(/\\/g, '/').split('/').map(encodeURIComponent).join('/');
    return '';
  };
  const _guessMediaType = (pathStr) => {
    const low = String(pathStr || '').toLowerCase();
    if (/\.(mp4|mov|mkv|webm|avi)$/.test(low)) return 'video';
    if (/\.(wav|mp3|m4a|flac|ogg|aac)$/.test(low)) return 'audio';
    return 'image';
  };
  if (p.out_name != null) syncBatchField('outName', p.out_name);

  if (kind === 'upscale') {
    const prevUpPath = state.upscale.inputPath;
    state.upscale.inputPath = p.input_path || '';
    state.upscale.inputName = _shotBaseName(p.input_path);
    state.upscale.inputUrl = _restoreUploadUrl(p.input_path);
    state.upscale.inputMediaType = p.input_path ? _guessMediaType(p.input_path) : '';
    if (p.input_path !== prevUpPath) state.upscale.inputMeta = null;
    renderUpscaleDrops();
    if (p.upscaler) syncUpscaleField('upscaler', p.upscaler);
    if (p.scale != null) syncUpscaleField('scale', p.scale);
    if (p.quant) syncUpscaleField('quant', p.quant);
    if (p.detail != null) syncUpscaleField('detail', p.detail);
    if (p.interval != null) syncUpscaleField('interval', p.interval);
    if (p.color_fix) syncUpscaleField('colorFix', p.color_fix);
    if (p.batch_size != null) syncUpscaleField('batchSize', p.batch_size);
    if (p.overlap != null) syncUpscaleField('overlap', p.overlap);
    if (p.tile != null) syncUpscaleField('tile', p.tile);
    if (p.tile_overlap != null) syncUpscaleField('tileOverlap', p.tile_overlap);
    if (p.noise != null) syncUpscaleField('noise', p.noise);
    if (p.crf != null && document.getElementById('puCrf')) document.getElementById('puCrf').value = p.crf;
    _sgSetIfOpt('puPixFmt', p.pix_fmt || 'yuv420p', 'yuv420p');
    if (p.seed != null && document.getElementById('puSeed')) document.getElementById('puSeed').value = p.seed;
    if (p.extra_args != null && document.getElementById('puExtra')) document.getElementById('puExtra').value = p.extra_args;
    invokeAction('schedulePreview', true);
    return;
  }

  if (kind === 'video') {
    const prevS = state.video.singlePath;
    state.video.singlePath = p.ref_image || '';
    state.video.singleName = _shotBaseName(p.ref_image);
    state.video.singleUrl = p.ref_image ? ((p.ref_image === prevS && state.video.singleUrl) ? state.video.singleUrl : _restoreUploadUrl(p.ref_image)) : '';
    state.video.multiItems = Array.isArray(p.ref_items)
      ? p.ref_items.filter(Boolean).map(rp => ({ path: rp, url: _restoreUploadUrl(rp), name: _shotBaseName(rp), media_type: _guessMediaType(rp) }))
      : [];
    renderVidMultiList();
    const prevC = state.video.canvasPath;
    state.video.canvasPath = p.canvas_path || '';
    state.video.canvasName = _shotBaseName(p.canvas_path);
    state.video.canvasUrl = p.canvas_path ? ((p.canvas_path === prevC && state.video.canvasUrl) ? state.video.canvasUrl : _restoreUploadUrl(p.canvas_path)) : '';
    const prevM = state.video.maskPath;
    state.video.maskPath = p.mask_path || '';
    state.video.maskName = _shotBaseName(p.mask_path);
    state.video.maskUrl = p.mask_path ? ((p.mask_path === prevM && state.video.maskUrl) ? state.video.maskUrl : _restoreUploadUrl(p.mask_path)) : '';
    const prevDub = state.video.dubPath;
    state.video.dubPath = p.dub_video || '';
    state.video.dubName = _shotBaseName(p.dub_video);
    state.video.dubUrl = p.dub_video ? ((p.dub_video === prevDub && state.video.dubUrl) ? state.video.dubUrl : _restoreUploadUrl(p.dub_video)) : '';
    if (p.dub_video !== prevDub) state.video.dubMeta = null;
    const prevExt = state.video.extendPath;
    state.video.extendPath = p.extend_clip || '';
    state.video.extendName = _shotBaseName(p.extend_clip);
    state.video.extendUrl = p.extend_clip ? ((p.extend_clip === prevExt && state.video.extendUrl) ? state.video.extendUrl : _restoreUploadUrl(p.extend_clip)) : '';
    if (p.extend_clip !== prevExt) state.video.extendMeta = null;
    state.video.audioPath = p.audio_file || '';
    state.video.audioName = _shotBaseName(p.audio_file);
    const pvAudBtn = document.getElementById('pvAudioBtn');
    if (pvAudBtn) pvAudBtn.textContent = state.video.audioName || '选择外部音频文件';
    if (p.first_frame != null) {
      const prevF = state.video.firstPath;
      state.video.firstPath = p.first_frame || '';
      state.video.firstName = _shotBaseName(p.first_frame);
      state.video.firstUrl = p.first_frame ? ((p.first_frame === prevF && state.video.firstUrl) ? state.video.firstUrl : _restoreUploadUrl(p.first_frame)) : '';
    }
    if (p.last_frame != null) {
      const prevL = state.video.lastPath;
      state.video.lastPath = p.last_frame || '';
      state.video.lastName = _shotBaseName(p.last_frame);
      state.video.lastUrl = p.last_frame ? ((p.last_frame === prevL && state.video.lastUrl) ? state.video.lastUrl : _restoreUploadUrl(p.last_frame)) : '';
    }
    if (p.video_submode != null || p.ref_image != null || p.canvas_path != null || p.dub_video != null || p.extend_clip != null) {
      const allowedSubs = ['standard', 'multiref', 'fl2va', 'inpaint', 'shots', 'extend', 'dub', 'seq'];
      const sub = allowedSubs.includes(p.video_submode) ? p.video_submode : (p.dub_video ? 'dub' : (p.extend_clip ? 'extend' : 'standard'));
      // Local: 多段 replaces standard/multiref/fl2va/shots in pro mode; old entries convert into segments.
      const toSeq = mode === 'pro' && window.SeqUI && !['inpaint', 'extend', 'dub'].includes(sub);
      if (toSeq && !globalThis.marsWsRestoring?.()) window.SeqUI.fromParams(p);
      setVidSubmode(toSeq ? 'seq' : sub);
    }
    syncExtendField('frames', p.extend_frames ?? p.extendFrames ?? 0);
    syncExtendField('at', p.extend_at ?? p.extendAt ?? '');
    syncExtendField('noAudio', !!(p.extend_no_audio ?? p.extendNoAudio));
    syncExtendField('soft', !!(p.extend_soft ?? p.extendSoft));
    if (Array.isArray(p.shots) && p.shots.length) {
      state.video.shots = p.shots.map(s => ({
        ...s,
        first_name: s.first_name || _shotBaseName(s.first_frame),
        last_name: s.last_name || _shotBaseName(s.last_frame),
        first_url: s.first_url || _restoreUploadUrl(s.first_frame),
        last_url: s.last_url || _restoreUploadUrl(s.last_frame),
      }));
      const hasRm = state.video.shots.some(s => (Array.isArray(s.refmod) && s.refmod.length) || (typeof s.refmod === 'string' && s.refmod.trim()));
      setShotsMode(hasRm ? 'refmod' : 'frames', { silent: true });
    }
    if (typeof p.shots_follow_first === 'boolean') syncShotsFollowFirst(p.shots_follow_first);
    if (typeof p.shots_split_export === 'boolean') syncShotsSplitExport(p.shots_split_export);
    renderVidDrops();
    renderInpaintDrops('video');
    if (p.denoise != null) syncInpaintField('video', 'denoise', p.denoise);
    if (p.mask_grow != null) syncInpaintField('video', 'maskGrow', p.mask_grow);
    if (p.mask_feather != null) syncInpaintField('video', 'maskFeather', p.mask_feather);
    if (p.mask_invert != null) syncInpaintField('video', 'maskInvert', !!p.mask_invert);
    if (p.diff_diffusion != null) syncInpaintField('video', 'diffDiffusion', p.diff_diffusion);
    if (p.facefix != null) syncInpaintField('video', 'facefix', !!p.facefix);
    state.video.refmods = _normalizeRefmodItems(p.refmods || []);
    renderRefmodLists('video');
    if (p.prompt != null) syncVidField('prompt', p.prompt);
    if (p.size) {
      const pair = _parseSizePairJs(p.size, 2560);
      if (pair) { state.video.customW = pair[0]; state.video.customH = pair[1]; }
    }
    if (p.aspect) syncVidField('aspect', p.aspect);
    if (p.mp) syncVidField('mp', p.mp);
    if (p.seconds) {
      const s = String(p.seconds);
      if (['2.5', '3', '5', '10', '15', '20', '30', '45', '60', '90', '120'].includes(s)) onVidDurPreset('p', s);
      else { onVidDurPreset('p', 'custom'); syncVidField('seconds', p.seconds, { keepCustom: true }); }
    }
    if (p.audio_mode) syncVidField('audio', p.audio_mode);
    if (p.keep_raw_prompt != null) document.getElementById('pvKeepRaw').checked = !!p.keep_raw_prompt;
    if (p.prompt_neg != null) document.getElementById('pvNeg').value = p.prompt_neg;
    _sgSetIfOpt('pvCkpt', p.checkpoint || 'auto', 'auto');
    _sgSetIfOpt('pvTextEnc', p.text_encoder || '', '');
    _sgSetIfOpt('pvDitQuant', p.dit_quant || 'auto', 'auto');
    _sgSetIfOpt('pvAttnQuant', p.attn_quant || 'auto', 'auto');
    _sgSetIfOpt('pvVaeEnc', p.vae_enc_quant || 'auto', 'auto');
    _sgSetIfOpt('pvVaeDec', p.vae_dec_quant || 'int8', 'int8');
    _sgSetIfOpt('pvRefCache', p.ref_cache || 'off', 'off');
    _sgSetIfOpt('pvLoraMode', p.lora_mode || 'auto', 'auto');
    _sgSetIfOpt('pvLora2', p.lora2 || '', '');
    if (p.lora2_strength != null) document.getElementById('pvLora2Str').value = p.lora2_strength;
    state.video.extraLoras = Array.isArray(p.extra_loras) ? p.extra_loras.map(x => ({ ...x })) : [];
    renderExtraLoras('video');
    _sgSetIfOpt('pvDwd', p.dwd_adapter || '', '');
    refreshCompatibilitySelects();
    if (p.lora != null) {
      const lEl = document.getElementById('pvLora');
      const okL = !lEl || [...lEl.options].some(o => o.value === p.lora);
      syncVidField('lora', okL ? p.lora : 'auto', { skipAlign: true });
    }
    if (p.lora_strength != null) syncVidField('loraStr', p.lora_strength);
    _sgSetIfOpt('pvSampler', p.sampler || 'auto', 'auto');
    document.getElementById('pvSteps').value = p.knots ? 0 : (p.steps ?? 0);
    document.getElementById('pvKnots').value = p.knots || '';
    document.getElementById('pvShift').value = p.shift || '';
    document.getElementById('pvCfg').value = p.cfg ?? 1.0;
    document.getElementById('pvNegWrap').classList.toggle('hidden', Number(p.cfg || 1) <= 1);
    document.getElementById('pvSpark').value = p.spark_mode || 'auto';
    document.getElementById('pvTau').value = p.spark_tau ?? '';
    document.getElementById('pvWarm').value = p.spark_warmup ?? '';
    document.getElementById('pvMinRows').value = p.spark_min_rows ?? '';
    document.getElementById('pvStepCache').value = p.step_cache || 'off';
    const wm = p.window_mode || 'auto';
    document.getElementById('pvWinMode').value = wm;
    document.getElementById('pvWinManualRow').classList.toggle('hidden', wm !== 'manual');
    if (p.window_frames) document.getElementById('pvWinF').value = p.window_frames;
    if (p.window_overlap) document.getElementById('pvWinO').value = p.window_overlap;
    _sgSetIfOpt('pvWinBlend', p.window_blend || 'auto', 'auto');
    _sgSetIfOpt('pvWinRope', p.window_rope || 'local', 'local');
    if (p.crf != null) document.getElementById('pvCrf').value = p.crf;
    _sgSetIfOpt('pvPixFmt', p.pix_fmt || 'yuv420p', 'yuv420p');
    _sgSetIfOpt('pvCudaGraph', p.cuda_graph || 'auto', 'auto');
    _sgSetIfOpt('pvRefVlmDrop', p.ref_vlm_drop || 'auto', 'auto');
    if (p.seed != null) document.getElementById('pvSeed').value = p.seed;
    _sgApplyChainedUpscaleParams('video', p, true);
    _sgApplyLatentUpscaleParams('video', 'pv', p);
    syncSparkReblockReuse('video', p.spark_reblock_reuse || 'on');
    state.video.dials = Array.isArray(p.dials) ? p.dials.map(x => ({ ...x })) : [];
    renderDialList('video');
    syncControlField('video', 'controlnet', p.controlnet || 'off');
    _sgApplyV0521Fields('pv', p);
    if (p.extra_args != null) document.getElementById('pvExtra').value = p.extra_args;
    activeRecipeId = '';
    state.video.proCustomized = true;
    invokeAction('renderRecipePills');
    updateBeginnerSyncBanner();
    drawSig();
    invokeAction('schedulePreview', true);
    return;
  }

  if (kind === 'image') {
    const imgRefs = Array.isArray(p.ref_images) ? p.ref_images.filter(Boolean) : (p.ref_image ? [p.ref_image] : []);
    state.image.refs = imgRefs.map(rp => ({ path: rp, url: _restoreUploadUrl(rp), name: _shotBaseName(rp) }));
    renderImgRefList();
    state.image.canvasPath = p.canvas_path || '';
    state.image.canvasName = _shotBaseName(p.canvas_path);
    state.image.canvasUrl = _restoreUploadUrl(p.canvas_path);
    state.image.maskPath = p.mask_path || '';
    state.image.maskName = _shotBaseName(p.mask_path);
    state.image.maskUrl = _restoreUploadUrl(p.mask_path);
    renderInpaintDrops('image');
    if (p.image_submode != null || p.canvas_path != null) {
      setImgSubmode(['standard', 'inpaint'].includes(p.image_submode) ? p.image_submode : 'standard');
    }
    if (p.denoise != null) syncInpaintField('image', 'denoise', p.denoise);
    if (p.mask_grow != null) syncInpaintField('image', 'maskGrow', p.mask_grow);
    if (p.mask_feather != null) syncInpaintField('image', 'maskFeather', p.mask_feather);
    if (p.mask_invert != null) syncInpaintField('image', 'maskInvert', !!p.mask_invert);
    if (p.diff_diffusion != null) syncInpaintField('image', 'diffDiffusion', p.diff_diffusion);
    if (p.facefix != null) syncInpaintField('image', 'facefix', !!p.facefix);
    state.image.refmods = _normalizeRefmodItems(p.refmods || []);
    renderRefmodLists('image');
    if (p.prompt != null) syncImgField('prompt', p.prompt);
    if (p.size) {
      const pair = _parseSizePairJs(p.size, 6144);
      if (pair) { state.image.customW = pair[0]; state.image.customH = pair[1]; }
    }
    if (p.aspect) syncImgField('aspect', p.aspect);
    if (p.megapixels) syncImgField('mp', p.megapixels);
    if (p.keep_raw_prompt != null) document.getElementById('piKeepRaw').checked = !!p.keep_raw_prompt;
    _sgSetIfOpt('piCkpt', p.checkpoint || 'auto', 'auto');
    _sgSetIfOpt('piImgVae', p.image_vae || 'auto', 'auto');
    _sgSetIfOpt('piTextEnc', p.text_encoder || '', '');
    updateImgEngineBadge();
    refreshCompatibilitySelects();
    if (p.lora != null) {
      const lEl = document.getElementById('piLora');
      const okL = !lEl || [...lEl.options].some(o => o.value === p.lora);
      syncImgField('lora', okL ? p.lora : 'none');
    }
    if (p.lora_strength != null) syncImgField('loraStr', p.lora_strength);
    state.image.extraLoras = Array.isArray(p.extra_loras) ? p.extra_loras.map(x => ({ ...x })) : [];
    renderExtraLoras('image');
    if (p.steps != null) document.getElementById('piSteps').value = p.steps;
    if (p.cfg != null) document.getElementById('piCfg').value = p.cfg;
    if (p.seed != null) document.getElementById('piSeed').value = p.seed;
    _sgApplyChainedUpscaleParams('image', p, false);
    syncImgField('colorMatch', p.color_match || 'off');
    _sgApplyV0521Fields('pi', p);
    if (p.extra_args != null) document.getElementById('piExtra').value = p.extra_args;
    invokeAction('schedulePreview', true);
    return;
  }

  // swap
  const prevGuide = state.swap.vidPath;
  state.swap.rolePath = p.role_image || '';
  state.swap.roleName = _shotBaseName(p.role_image);
  state.swap.roleUrl = _restoreUploadUrl(p.role_image);
  state.swap.vidPath = p.guide_video || '';
  state.swap.vidName = _shotBaseName(p.guide_video);
  state.swap.vidUrl = _restoreUploadUrl(p.guide_video);
  if (p.guide_video !== prevGuide) state.swap.vidMeta = null;
  state.swap.extraRefs = Array.isArray(p.extra_ref_images)
    ? p.extra_ref_images.filter(Boolean).map(rp => ({ path: rp, url: _restoreUploadUrl(rp), name: _shotBaseName(rp) }))
    : [];
  state.swap.maskPath = p.ref_mask || '';
  const psMaskBtn = document.getElementById('psMaskBtn');
  if (psMaskBtn) psMaskBtn.textContent = _shotBaseName(p.ref_mask) || '上传黑白遮罩 (可选)';
  document.getElementById('psMaskClr')?.classList.toggle('hidden', !state.swap.maskPath);
  renderSwapDrops();
  renderSwapExtraList();
  if (p.swap_engine != null || p.guide_video != null) {
    const eng = ['ref2va', 'viggle_swap', 'viggle_edit'].includes(p.swap_engine) ? p.swap_engine : 'ref2va';
    setSwapEngine(eng, { preserveCkpt: true, preserveMp: true, silent: true });
  }
  if (p.role_desc != null) syncSwapField('role', p.role_desc);
  if (p.target_desc != null) syncSwapField('target', p.target_desc);
  if (p.custom_prompt != null) syncSwapField('customPrompt', p.custom_prompt);
  if (p.pins != null) syncSwapField('pins', p.pins);
  if (p.keyframe_until != null) syncSwapField('keyframeUntil', p.keyframe_until);
  if (p.size) {
    const pair = _parseSizePairJs(p.size, 2560);
    if (pair) { state.swap.customW = pair[0]; state.swap.customH = pair[1]; }
  }
  if (p.aspect) syncSwapField('aspect', p.aspect);
  if (p.mp) syncSwapField('mp', p.mp);
  if (p.duration_mode) syncSwapField('dur', p.duration_mode);
  if (p.start_sec != null) syncSwapField('start', p.start_sec);
  if (p.is_turnaround != null) syncSwapField('turn', !!p.is_turnaround);
  if (p.char_type) setSwapCharType(p.char_type);
  _sgSetIfOpt('pSwapStyle', p.prompt_style || 'concise', 'concise');
  if (p.keep_bg != null) document.getElementById('psKeepBg').checked = !!p.keep_bg;
  syncSwapField('blur', p.blur_mode || 'none');
  _sgSetIfOpt('psAudio', p.audio_mode || 'auto', 'auto');
  _sgSetIfOpt('psSpark', p.spark_mode || 'auto', 'auto');
  _sgSetIfOpt('psCkpt', p.checkpoint || 'auto', 'auto');
  _sgSetIfOpt('psTextEnc', p.text_encoder || '', '');
  _sgSetIfOpt('psDitQuant', p.dit_quant || 'auto', 'auto');
  _sgSetIfOpt('psAttnQuant', p.attn_quant || 'auto', 'auto');
  _sgSetIfOpt('psVaeDec', p.vae_dec_quant || 'int8', 'int8');
  _sgSetIfOpt('psRefCache', p.ref_cache || 'off', 'off');
  _sgSetIfOpt('psGuideMp', p.guide_mp || 'auto', 'auto');
  refreshCompatibilitySelects();
  if (p.lora != null) {
    const swLEl = document.getElementById('psLora');
    const swOkL = !swLEl || [...swLEl.options].some(o => o.value === p.lora);
    syncSwapField('lora', swOkL ? p.lora : 'auto');
  }
  if (p.lora_strength != null) syncSwapField('loraStr', p.lora_strength);
  state.swap.extraLoras = Array.isArray(p.extra_loras) ? p.extra_loras.map(x => ({ ...x })) : [];
  renderExtraLoras('swap');
  if (p.ref_tokens) document.getElementById('psRefTokens').value = p.ref_tokens;
  state.swap.refmods = _normalizeRefmodItems(p.refmods || []);
  renderRefmodLists('swap');
  if (p.window_mode) {
    document.getElementById('psWinMode').value = p.window_mode;
    document.getElementById('psWinManualRow').classList.toggle('hidden', p.window_mode !== 'manual');
  }
  if (p.window_frames) document.getElementById('psWinF').value = p.window_frames;
  if (p.window_overlap) document.getElementById('psWinO').value = p.window_overlap;
  _sgSetIfOpt('psWinBlend', p.window_blend || 'auto', 'auto');
  if (p.steps != null) document.getElementById('psSteps').value = p.steps;
  if (p.seed != null) document.getElementById('psSeed').value = p.seed;
  if (p.crf != null) document.getElementById('psCrf').value = p.crf;
  _sgSetIfOpt('psPixFmt', p.pix_fmt || 'yuv420p', 'yuv420p');
  _sgSetIfOpt('psCudaGraph', p.cuda_graph || 'auto', 'auto');
  _sgApplyChainedUpscaleParams('swap', p, true);
  _sgApplyLatentUpscaleParams('swap', 'ps', p);
  syncSparkReblockReuse('swap', p.spark_reblock_reuse || 'on');
  state.swap.dials = Array.isArray(p.dials) ? p.dials.map(x => ({ ...x })) : [];
  renderDialList('swap');
  syncControlField('swap', 'controlnet', p.controlnet || 'off');
  _sgApplyV0521Fields('ps', p);
  if (p.extra_args != null) document.getElementById('psExtra').value = p.extra_args;
  invokeAction('schedulePreview', true);
}

/* ================= SWAP X-RAY / CURTAIN / PIP / FULLSCREEN STAGE ================= */

export async function toggleSwapPip() {
  if (document.pictureInPictureElement) {
    await document.exitPictureInPicture().catch(() => {});
    return;
  }
  const isXray = !document.getElementById('sw-xray-box')?.classList.contains('hidden');
  const vOrig = document.getElementById(isXray ? 'vidXrayOrig' : 'vidCurtOrig');
  const vOut = document.getElementById(isXray ? 'vidXrayOut' : 'vidCurtOut');
  if (!vOrig || !vOut || !vOut.src) return toast('请先加载对比视频');

  const probeCvs = document.createElement('canvas');
  const probeVid = document.createElement('video');
  if (typeof probeCvs.captureStream !== 'function' || typeof probeVid.requestPictureInPicture !== 'function') {
    return toast('当前浏览器不支持画中画小窗');
  }
  if (!_swapPipState) {
    probeVid.muted = true;
    probeVid.playsInline = true;
    probeVid.addEventListener('leavepictureinpicture', () => {
      if (_swapPipState) _swapPipState.active = false;
    });
    _swapPipState = { cvs: probeCvs, ctx: probeCvs.getContext('2d'), pipVid: probeVid, active: false };
  }
  const { cvs, ctx, pipVid } = _swapPipState;
  cvs.width = vOut.videoWidth || vOrig.videoWidth || 720;
  cvs.height = vOut.videoHeight || vOrig.videoHeight || 1280;
  _swapPipState.active = true;

  const drawLoop = () => {
    if (!_swapPipState || !_swapPipState.active) return;
    const modeXray = !document.getElementById('sw-xray-box')?.classList.contains('hidden');
    const vo = document.getElementById(modeXray ? 'vidXrayOrig' : 'vidCurtOrig');
    const vn = document.getElementById(modeXray ? 'vidXrayOut' : 'vidCurtOut');
    ctx.fillStyle = '#0F172A';
    ctx.fillRect(0, 0, cvs.width, cvs.height);
    if (modeXray) {
      const aOrig = Number(document.getElementById('xrayOrigRange')?.value ?? 100) / 100;
      const aOut = Number(document.getElementById('xrayOutRange')?.value ?? 50) / 100;
      if (vo && vo.readyState >= 2) { ctx.globalAlpha = aOrig; ctx.drawImage(vo, 0, 0, cvs.width, cvs.height); }
      if (vn && vn.readyState >= 2) { ctx.globalAlpha = aOut; ctx.drawImage(vn, 0, 0, cvs.width, cvs.height); }
      ctx.globalAlpha = 1;
    } else {
      if (vo && vo.readyState >= 2) ctx.drawImage(vo, 0, 0, cvs.width, cvs.height);
      const pct = parseFloat(document.getElementById('curtLine')?.style.left || '50') / 100;
      const sx = Math.round(cvs.width * pct);
      if (vn && vn.readyState >= 2 && sx < cvs.width) {
        ctx.save();
        ctx.beginPath();
        ctx.rect(sx, 0, cvs.width - sx, cvs.height);
        ctx.clip();
        ctx.drawImage(vn, 0, 0, cvs.width, cvs.height);
        ctx.restore();
      }
      ctx.fillStyle = '#FFFFFF';
      ctx.fillRect(sx - 1, 0, 2, cvs.height);
    }
    requestAnimationFrame(drawLoop);
  };
  drawLoop();
  if (!pipVid.srcObject) pipVid.srcObject = cvs.captureStream(30);
  await pipVid.play().catch(() => {});
  if (vOut.paused) vOut.play().catch(() => {});
  await pipVid.requestPictureInPicture().catch(err => {
    _swapPipState.active = false;
    toast('小窗打开失败：' + err.message);
  });
}

export function toggleSwapFullscreen() {
  const isXray = !document.getElementById('sw-xray-box')?.classList.contains('hidden');
  const target = isXray
    ? document.querySelector('#sw-xray-box .xray-box')
    : document.getElementById('sw-curt-box');
  if (!target) return;
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  else if (target.requestFullscreen) target.requestFullscreen().catch(() => {});
}

export function initSwapSeekSync() {
  [['vidCurtOrig', 'vidCurtOut'], ['vidXrayOrig', 'vidXrayOut']].forEach(([origId, outId]) => {
    const vOrig = document.getElementById(origId);
    const vOut = document.getElementById(outId);
    if (!vOrig || !vOut || vOut._fullSyncBound) return;
    vOut._fullSyncBound = true;
    const syncTime = () => {
      if (Math.abs(vOrig.currentTime - vOut.currentTime) > 0.04) {
        try { vOrig.currentTime = vOut.currentTime; } catch {}
      }
    };
    vOut.addEventListener('play', () => { syncTime(); vOrig.play().catch(() => {}); });
    vOut.addEventListener('pause', () => { vOrig.pause(); syncTime(); });
    vOut.addEventListener('seeking', syncTime);
    vOut.addEventListener('seeked', syncTime);
    vOut.addEventListener('ratechange', () => { vOrig.playbackRate = vOut.playbackRate; });
  });
}

export function setSwapStage(m) {
  const prevIds = !document.getElementById('sw-xray-box')?.classList.contains('hidden')
    ? ['vidXrayOut', 'vidXrayOrig']
    : (!document.getElementById('sw-curt-box')?.classList.contains('hidden')
        ? ['vidCurtOut', 'vidCurtOrig']
        : ['vidSwapOut', 'vidSwapOrig']);
  let curTime = 0, wasPlaying = false;
  for (const id of prevIds) {
    const v = document.getElementById(id);
    if (v && v.src) {
      if (v.currentTime > 0) curTime = v.currentTime;
      if (!v.paused && !v.ended) wasPlaying = true;
      break;
    }
  }
  pauseAllStageVideos();
  document.getElementById('swm-side')?.classList.toggle('active', m === 'side');
  document.getElementById('swm-curt')?.classList.toggle('active', m === 'curtain');
  document.getElementById('swm-xray')?.classList.toggle('active', m === 'xray');
  document.getElementById('sw-side-box')?.classList.toggle('hidden', m !== 'side');
  document.getElementById('sw-curt-box')?.classList.toggle('hidden', m !== 'curtain');
  document.getElementById('sw-xray-box')?.classList.toggle('hidden', m !== 'xray');
  if (m === 'xray') updateXrayOpacity();
  initSwapSeekSync();
  const nextIds = m === 'xray'
    ? ['vidXrayOrig', 'vidXrayOut']
    : (m === 'curtain' ? ['vidCurtOrig', 'vidCurtOut'] : ['vidSwapOrig', 'vidSwapOut']);
  nextIds.forEach(id => {
    const v = document.getElementById(id);
    if (v && v.src) {
      try { if (Number.isFinite(curTime)) v.currentTime = curTime; } catch {}
      if (wasPlaying) v.play().catch(() => {});
    }
  });
}

export function updateXrayOpacity(triggerEl) {
  const root = (triggerEl && triggerEl.closest) ? triggerEl.closest('#sw-xray-box') : document.getElementById('sw-xray-box');
  if (!root) return;
  const origPct = Number(root.querySelector('#xrayOrigRange')?.value ?? 100);
  const outPct = Number(root.querySelector('#xrayOutRange')?.value ?? 50);
  const vOrig = root.querySelector('#vidXrayOrig');
  const vOut = root.querySelector('#vidXrayOut');
  if (vOrig) vOrig.style.opacity = String(origPct / 100);
  if (vOut) vOut.style.opacity = String(outPct / 100);
  ['#xrayOrigVal', '#xrayOrigCap'].forEach(sel => { const el = root.querySelector(sel); if (el) el.textContent = origPct + '%'; });
  ['#xrayOutVal', '#xrayOutCap'].forEach(sel => { const el = root.querySelector(sel); if (el) el.textContent = outPct + '%'; });
}

export function resetXrayOpacity(which, triggerEl) {
  const root = (triggerEl && triggerEl.closest) ? triggerEl.closest('#sw-xray-box') : document.getElementById('sw-xray-box');
  if (!root) return;
  const target = root.querySelector(which === 'orig' ? '#xrayOrigRange' : '#xrayOutRange');
  if (target) target.value = which === 'orig' ? '100' : '50';
  updateXrayOpacity(root);
}

export function dragCurt(e) {
  const boxEl = document.getElementById('sw-curt-box');
  if (!boxEl) return;
  const box = boxEl.getBoundingClientRect();
  if (!box || box.width <= 0) return;
  const cy = e.touches ? e.touches[0].clientY : e.clientY;
  // Ignore pointer/touch events on the native bottom video control bar
  if (Number.isFinite(cy) && (box.bottom - cy) < 54) return;
  const cx = e.touches ? e.touches[0].clientX : e.clientX;
  const p = Math.max(4, Math.min(96, ((cx - box.left) / box.width) * 100));
  document.getElementById('curtTop').style.clipPath = `inset(0 0 0 ${p}%)`;
  document.getElementById('curtLine').style.left = p + '%';
}

export function syncPlaySwap(play) {
  const isCurtain = !document.getElementById('sw-curt-box')?.classList.contains('hidden');
  const isXray = !document.getElementById('sw-xray-box')?.classList.contains('hidden');
  const activeIds = isXray ? ['vidXrayOrig', 'vidXrayOut'] : (isCurtain ? ['vidCurtOrig', 'vidCurtOut'] : ['vidSwapOrig', 'vidSwapOut']);
  ['vidSwapOrig', 'vidSwapOut', 'vidCurtOrig', 'vidCurtOut', 'vidXrayOrig', 'vidXrayOut']
    .filter(id => !activeIds.includes(id))
    .forEach(id => { const v = document.getElementById(id); if (v) { try { v.pause(); } catch {} } });
  activeIds.forEach(id => {
    const v = document.getElementById(id);
    if (v && v.src) { if (play) v.play().catch(() => {}); else v.pause(); }
  });
}

export function syncResetSwap() {
  ['vidSwapOrig', 'vidSwapOut', 'vidCurtOrig', 'vidCurtOut', 'vidXrayOrig', 'vidXrayOut'].forEach(id => {
    const v = document.getElementById(id);
    if (v) { try { v.pause(); v.currentTime = 0; } catch {} }
  });
}

export async function openOutputFolder() {
  await callApiJson('/api/open-folder', { method: 'POST' }).catch(() => {});
}

registerActions({
  loadGallery, refreshGallerySafe, syncGalleryForCompletedTask, selectGalleryItem,
  pauseAllStageVideos, clearActiveStage, renderActiveStage, handoffActiveToUpscale,
  selectGalleryByName, setGalPage, renderGallery, deleteGallery, extractLastFrameToVideo,
  handoffImage, reuseActiveStageMeta, applyMetaParamsToWorkspace, toggleSwapPip,
  toggleSwapFullscreen, initSwapSeekSync, setSwapStage, updateXrayOpacity,
  resetXrayOpacity, dragCurt, syncPlaySwap, syncResetSwap, openOutputFolder,
});
