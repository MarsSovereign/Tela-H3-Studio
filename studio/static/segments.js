/* Local: 多段 (mixed) video editor — Director-style per-segment t2v/i2v/fl2v/r2v with tail continuation.
 * Backend: studio/segments.py (video_submode = "seq"). Kept in its own file so upstream merges stay small.
 * Globals used from index.html: state, esc, toast, apiJson, appStatus, previewBySrc, submitGeneration, schedulePreview.
 */
(function () {
  'use strict';
  const FPS = 24;
  const CTX = [5, 22, 39, 56];
  const TYPES = [
    { v: 't2v', label: '文生', tip: '只用文字（可加参考素材）' },
    { v: 'i2v', label: '首帧', tip: '指定开场画面' },
    { v: 'fl2v', label: '首尾帧', tip: '指定开场和收尾画面' },
    { v: 'r2v', label: '多参考', tip: '图片/视频/音频参考，提示词里用 <Picture 1> 等引用' },
  ];
  const KIND = {
    image: { tag: 'Picture', short: '图', accept: 'image/*' },
    video: { tag: 'Video', short: '视', accept: 'video/*' },
    audio: { tag: 'Audio', short: '音', accept: '.wav,.mp3,.m4a,.flac,.ogg,audio/*' },
  };
  const LIMIT = { image: 9, video: 3, audio: 3 };
  const LS_KEY = 'tela_seq_project_v1';

  const uid = () => Math.random().toString(36).slice(2, 10);
  const frames = (sec) => { const s = Math.max(0.5, Number(sec) || 0); const k = Math.max(1, Math.round((s * 24 - 5) / 17)); return 17 * k + 5; };
  const fmtS = (v) => (Math.round((Number(v) || 0) * 100) / 100).toFixed(2).replace(/\.?0+$/, '') || '0';
  const H = (s) => (typeof esc === 'function' ? esc(s) : String(s ?? ''));

  // ------------------------------------------------------------------ state
  function newSeg(over) {
    return Object.assign({
      id: uid(), type: 't2v', seconds: 5, prompt: '', neg: '', usePublic: true, run: true,
      cont: { on: true, ctx: 22, mode: 'guide', redraw: 0.1 },
      first: null, last: null, assets: [], pubTrim: {}, tagMap: {},
      audio: { mode: 'generate', src: '', start: 0 },
      refmods: [], ov: {}, upscaleOff: false, collapsed: false, advOpen: false, lastSig: '',
    }, over || {});
  }
  function defaultProject() {
    return {
      projectId: 'p' + Date.now().toString(36), name: '多段视频', contEnabled: true, keepTail: true, seamColor: true, seamBridge: true,
      pub: { prompt: '', assets: [], open: true }, segs: [newSeg()],
    };
  }
  let P = null;
  function load() {
    try { P = JSON.parse(localStorage.getItem(LS_KEY) || 'null'); } catch (e) { P = null; }
    if (!P || !Array.isArray(P.segs) || !P.segs.length) P = defaultProject();
    P.segs = P.segs.map(s => newSeg(s));
    P.pub = Object.assign({ prompt: '', assets: [], open: true }, P.pub || {});
  }
  let saveT = 0;
  const aiBusy = {};
  let packBusy = false;   // segment id → AI 写词 running
  function save() {
    clearTimeout(saveT);
    saveT = setTimeout(() => { try { localStorage.setItem(LS_KEY, JSON.stringify(P)); } catch (e) { /* quota */ } }, 300);
    if (typeof schedulePreview === 'function') schedulePreview();
  }

  // ------------------------------------------------------------------ numbering (F3/F4/F8)
  function lockAssetId(seg) { return seg.audio.mode === 'lock' ? seg.audio.src : ''; }
  /** Ordered refs of one segment: public first (when enabled), then own; numbered per kind. Lock-drive audio is not a ref. */
  function refsOf(seg) {
    const out = [];
    const count = { image: 0, video: 0, audio: 0 };
    const lockId = lockAssetId(seg);
    const push = (a, pub) => {
      if (a.id === lockId) return;
      count[a.kind] += 1;
      out.push({ a, pub, n: count[a.kind], tag: `<${KIND[a.kind].tag} ${count[a.kind]}>`, label: KIND[a.kind].short + count[a.kind] });
    };
    if (seg.usePublic) P.pub.assets.forEach(a => push(a, true));
    seg.assets.forEach(a => push(a, false));
    return out;
  }
  // ------------------------------------------------------------------ per-segment AI 写词 (plan D14)
  /** What one segment sends to the global「AI 写词」endpoints. Picked from the segment's own type, and the images go
   *  in this segment's numbering order (public first), so the <Picture n> tags the LLM writes match what tela gets.
   *  A continued segment's first frame is the previous tail (not sent to tela), so it is not sent here either. */
  function aiRequest(s, i) {
    const cont = contFwd(i);
    const bwd = contBack(i);
    const nextSeg = bwd ? P.segs[i + 1] : null;
    const refs = refsOf(s);
    const pics = refs.filter(r => r.a.kind === 'image').map(r => r.a.path);
    const others = refs.filter(r => r.a.kind !== 'image').map(r => r.tag);
    const prev = i > 0 ? P.segs[i - 1] : null;
    let notes = (s.prompt || '').trim();
    const ctx = [];
    if (s.usePublic && P.pub.prompt.trim()) ctx.push(`公共设定（出片时会自动加在本段前面，不用重复写）：${P.pub.prompt.trim().slice(0, 300)}`);  // i18n: data (sent to the prompt LLM, not shown)
    if (cont && prev && prev.prompt.trim()) ctx.push(`本段紧接上一段，开头画面就是上一段的结尾，动作和声音要顺着接下去。上一段：${prev.prompt.trim().slice(0, 400)}`);  // i18n: data (sent to the prompt LLM, not shown)
    if (cont && bwd) ctx.push('本段是夹在两段之间的过渡段：开头画面是上一段的结尾，结尾画面必须变成下一段的开头。只写从前一个状态走到后一个状态的动作；如果两个状态差不多，就写一个小动作再回到同一状态。不要引入新场景、新物体、新人物，不要换镜头。');  // i18n: data (sent to the prompt LLM, not shown)
    if (bwd) ctx.push(`本段是下一段之前发生的事：本段的最后画面会被直接换成下一段的开头，所以结尾的人物位置、动作、景别和镜头角度都要自然地走到下一段开头的样子（写清楚最后一两秒怎么过渡过去，不要在结尾换镜头）。${nextSeg?.prompt?.trim() ? '下一段：' + nextSeg.prompt.trim().slice(0, 400) : ''}`);  // i18n: data (sent to the prompt LLM, not shown)
    if (s.audio.mode === 'lock') ctx.push('本段的声音已经由程序直接锁定（对白或歌曲已经定好），它不是参考素材：不要用 <Audio n> 之类的标签指代它，不要写 audio reuse / fully_copy 之类的音频说明，也不要编写台词或歌词内容，只写人物的口型、表情和动作跟着正在播放的声音走');  // i18n: data (sent to the prompt LLM, not shown)
    else if (s.audio.mode === 'mute') ctx.push('本段静音，不要写台词、对白、音效和音乐');  // i18n: data (sent to the prompt LLM, not shown)
    if (ctx.length) notes = [notes, ...ctx.map(t => `（${t}）`)].filter(Boolean).join('\n');
    const sec = Number(s.seconds) || 5;
    const firstOk = !cont && !bwd && s.first?.path;
    const write = (mode, images, role, label) => ({ url: '/api/ai-write-prompt', label,
      body: { mode, images, frame_role: role || '', other_refs: role ? [] : others, user_text: notes, seconds: sec, window_beats: 1 } });
    if (s.type === 'i2v' && firstOk) return write('video_standard', [s.first.path], '', '首帧图');
    if (s.type === 'fl2v') {
      if (firstOk && s.last?.path && !bwd) return write('video_fl2va', [s.first.path, s.last.path], '', '首帧 + 尾帧');
      if (s.last?.path && !bwd) return write('video_fl2va', [s.last.path], 'last', '尾帧图');
      if (firstOk) return write('video_fl2va', [s.first.path], 'first', '首帧图');
    }
    if (pics.length) return write('video_multiref', pics, '', `${pics.length} 张参考图${others.length ? ' + ' + others.join(' ') : ''}`);
    if (!notes.trim()) return { error: '这段没有图，先写几句草稿再点「AI 写词」' };
    return { url: '/api/polish-prompt', label: '只按文字扩写',
      body: { mode: others.length ? 'video_multiref' : 'video_base', raw_text: notes, seconds: sec, window_beats: 1 } };
  }

  /** Rewrite <Picture n>/<Video n>/<Audio n> in the prompt when numbering moved (asset added/removed/public toggled). */
  function reconcileTags(seg) {
    const now = {};
    refsOf(seg).forEach(r => { now[r.a.id] = r.tag; });
    const old = seg.tagMap || {};
    const moves = Object.keys(now).filter(id => old[id] && old[id] !== now[id]).map(id => [old[id], now[id]]);
    if (moves.length && seg.prompt) {
      let p = seg.prompt;
      moves.forEach(([from], i) => { p = p.split(from).join(`\u0000${i}\u0000`); });
      moves.forEach(([, to], i) => { p = p.split(`\u0000${i}\u0000`).join(to); });
      seg.prompt = p;
    }
    seg.tagMap = now;
  }
  function badTags(seg) {
    const valid = new Set(refsOf(seg).map(r => r.tag));
    const found = (seg.prompt || '').match(/<(Picture|Video|Audio) \d+>/g) || [];
    return [...new Set(found.filter(t => !valid.has(t)))];
  }

  // ------------------------------------------------------------------ public A/V chaining (F5/F6)
  function chainPublicTrims() {
    P.pub.assets.filter(a => a.kind !== 'image').forEach(a => {
      let prevEnd = 0;
      P.segs.forEach(seg => {
        const usesAsRef = seg.usePublic;
        const usesAsLock = seg.usePublic && seg.audio.mode === 'lock' && seg.audio.src === a.id;
        if (!usesAsRef && !usesAsLock) return;
        const dur = Number(a.dur) || 0;
        let t = seg.pubTrim[a.id];
        if (!t || !t.manual) {
          let start = prevEnd;
          if (dur > 0 && start >= dur - 0.05) start = 0;
          let end = start + Number(seg.seconds || 0);
          if (dur > 0) end = Math.min(end, dur);
          t = { start: +start.toFixed(3), end: +end.toFixed(3), manual: false };
          seg.pubTrim[a.id] = t;
        }
        prevEnd = t.end;
      });
    });
  }

  // ------------------------------------------------------------------ uploads
  function pickFiles(accept, multiple) {
    return new Promise(resolve => {
      const inp = document.createElement('input');
      inp.type = 'file'; inp.accept = accept; inp.multiple = !!multiple;
      inp.onchange = () => resolve(Array.from(inp.files || []));
      inp.click();
    });
  }
  async function uploadOne(f) {
    const fd = new FormData();
    fd.append('file', f);
    const r = await fetch('/api/upload', { method: 'POST', body: fd });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || '上传失败');
    return {
      id: uid(), kind: d.media_type, path: d.path, url: d.url, name: d.orig_name || d.filename,
      dur: Number(d.meta?.duration || 0), size: 'match', start: 0, end: null,
    };
  }
  async function addAssets(target, files) {
    for (const f of files) {
      try {
        const a = await uploadOne(f);
        const have = target.filter(x => x.kind === a.kind).length;
        if (have >= LIMIT[a.kind]) { toast(`${KIND[a.kind].short}素材最多 ${LIMIT[a.kind]} 个`); continue; }
        target.push(a);
      } catch (e) { toast(e.message); }
    }
  }

  // ------------------------------------------------------------------ render
  const box = () => document.getElementById('pv-seq-box');
  function segById(id) { return P.segs.find(s => s.id === id); }
  /** The seam above card i (i > 0): 'fwd' = card i continues card i-1; 'back' = card i-1 is a Before of card i
   *  (it is made after card i and ends on card i's opening); '' = hard cut. */
  function seamDir(i) {
    const s = P.segs[i];
    if (!(i > 0 && s && P.contEnabled && s.cont.on)) return '';
    return s.cont.dir === 'back' ? 'back' : 'fwd';
  }
  const contFwd = (i) => seamDir(i) === 'fwd';
  const contBack = (i) => i + 1 < P.segs.length && seamDir(i + 1) === 'back';
  /** Cards that must be re-made when card i's main version changes (forward successors, Befores in front). */
  function dependents(i) {
    const out = [];
    for (let j = i + 1; j < P.segs.length && seamDir(j) === 'fwd'; j++) out.push(j);
    for (let j = i - 1; j >= 0 && seamDir(j + 1) === 'back'; j--) out.push(j);
    return out;
  }
  function totalSeconds() {
    let t = 0;
    P.segs.forEach((s, i) => { if (s.run || s.lastSig) t += Number(s.seconds) || 0; });
    return t;
  }
  function render() {
    const el = box();
    if (!el) return;
    P.segs.forEach(reconcileTags);
    chainPublicTrims();
    const segsHtml = P.segs.map((s, i) => (i > 0 ? seamHtml(s, i) : '') + cardHtml(s, i)).join('');
    el.innerHTML = `
      <div class="sq-head">
        <input class="sq-name" value="${H(P.name)}" title="工程名（成片文件名）" onchange="SeqUI.set('name', this.value)" />
        <span class="sq-sum">${P.segs.length} 段 · 约 ${fmtS(totalSeconds())} 秒</span>
        <span class="sq-grow"></span>
        <label class="sq-chk" title="关掉后所有段都硬切，不承接上一段"><input type="checkbox" ${P.contEnabled ? 'checked' : ''} onchange="SeqUI.set('contEnabled', this.checked)" /> 段间承接</label>
        <label class="sq-chk" title="连着承接的几段，颜色整体对齐这一串的第一段（防止越往后越亮、越艳），接缝处剩下的差距在前后各 1 秒内抹平。硬切的段不动。"><input type="checkbox" ${P.seamColor !== false ? 'checked' : ''} onchange="SeqUI.set('seamColor', this.checked)" /> 接缝调色</label>
        <label class="sq-chk" title="用 RIFE 重画每个承接接缝前后各 2 帧，动作的一下突变变成平滑过渡（借用 ComfyUI 的 Python 和 RIFE 模型，几秒钟）。硬切的段不动。"><input type="checkbox" ${P.seamBridge !== false ? 'checked' : ''} onchange="SeqUI.set('seamBridge', this.checked)" /> 接缝补帧</label>
        <label class="sq-chk" title="勾选：承接段多出来的尾巴也保留（成片稍长）；不勾：每段严格按设定秒数裁剪"><input type="checkbox" ${P.keepTail ? 'checked' : ''} onchange="SeqUI.set('keepTail', this.checked)" /> 保留尾帧</label>
        <button type="button" class="btn btn-sm" onclick="SeqUI.exportFilm()" title="把每段当前的主线版本拼成整片（接缝调色 + 补帧），不重跑任何段">导出整片</button>
        <button type="button" class="btn btn-sm" onclick="SeqUI.menu(event)">工程 ▾</button>
      </div>
      <div class="sq-live-slot">${liveBar()}</div>
      ${pubHtml()}
      <div class="sq-list">${segsHtml}</div>
      <div class="sq-foot">
        <button type="button" class="btn btn-sm btn-blue" onclick="SeqUI.addSeg()">+ 添加一段</button>
        <button type="button" class="btn btn-sm" onclick="SeqUI.addBefore()" title="在第 1 段前面加一段：新段的结尾接上第 1 段的开头（倒着往前补剧情）">+ 往前加一段</button>
        <span class="sq-hint">生成只跑勾选「运行」的段（参数没变直接用缓存），每段单独出片，不拼接；满意后点「导出整片」把各段的主线版本拼成整片。</span>
      </div>`;
    // long LoRA lists: same in-list search as the main LoRA dropdowns
    if (typeof enhanceSearchSelect === 'function') el.querySelectorAll('.sq-lora-sel').forEach(sel => enhanceSearchSelect(sel));
  }

  /** One asset chip. In a segment (seg != null) public assets are read-only except their per-segment trim;
   *  in the public panel (seg == null) assets are editable and show their full length. */
  function assetChip(r, seg, ctx) {
    const a = r.a;
    const sid = seg ? seg.id : '';
    const editable = !seg || !r.pub;
    let trim = null;
    if (a.kind !== 'image') trim = seg && r.pub ? seg.pubTrim[a.id] : (seg ? { start: a.start || 0, end: a.end } : null);
    const thumb = a.kind === 'image'
      ? `<img src="${H(a.url)}" onclick="previewBySrc('${H(a.url)}','${H(a.name)}')" title="点击放大" />`
      : `<div class="sq-av" onclick="SeqUI.trim('${ctx}','${a.id}','${sid}')" title="${seg ? '播放 / 裁切' : '播放'}">${a.kind === 'video' ? '▶' : '♪'}</div>`;
    let range = '';
    if (trim) range = `<span class="sq-trim ${trim.manual ? 'man' : ''}" onclick="SeqUI.trim('${ctx}','${a.id}','${sid}')" title="点击裁切${r.pub ? '本段使用的部分' : ''}">${fmtS(trim.start)}–${trim.end == null ? '尾' : fmtS(trim.end)}s</span>`;
    else if (!seg && a.kind !== 'image') range = `<span class="sq-sub">${fmtS(a.dur)}s</span>`;
    const size = a.kind === 'image' && editable
      ? `<select class="sq-mini" title="参考图尺寸" onchange="SeqUI.assetSet('${ctx}','${sid}','${a.id}','size',this.value)">${['match', '512', '768', '1024', 'max'].map(v => `<option ${a.size === v ? 'selected' : ''}>${v}</option>`).join('')}</select>` : '';
    const del = editable ? `<button type="button" class="sq-x" title="移除" onclick="SeqUI.delAsset('${ctx}','${a.id}','${sid}')">×</button>` : '';
    const insert = seg ? `onclick="SeqUI.insertTag('${sid}','${r.tag}')" title="点击把 ${r.tag} 插入提示词"` : `title="在每段里的编号：${r.tag}（关闭「使用公共参数」的段不占这个编号）"`;
    const drag = editable
      ? `draggable="true" ondragstart="SeqUI.aDragStart(event,'${ctx}','${sid}','${a.id}')" ondragover="SeqUI.aDragOver(event,'${ctx}','${sid}')" ondrop="SeqUI.aDrop(event,'${ctx}','${sid}','${a.id}')" ondragend="SeqUI.aDragEnd()"`
      : '';
    return `<div class="sq-asset ${r.pub || !seg ? 'pub' : ''} ${editable ? 'sq-dragable' : ''}" data-aid="${a.id}" title="${H(a.name)}${editable ? '（可拖动调整顺序，提示词里的编号会跟着改）' : ''}" ${drag}>${thumb}<span class="sq-tag" ${insert}>${r.label}${seg && r.pub ? '·公' : ''}</span>${range}${size}${del}</div>`;
  }

  function pubHtml() {
    const refs = [];
    const c = { image: 0, video: 0, audio: 0 };
    P.pub.assets.forEach(a => { c[a.kind] += 1; refs.push({ a, pub: false, n: c[a.kind], label: KIND[a.kind].short + c[a.kind], tag: `<${KIND[a.kind].tag} ${c[a.kind]}>` }); });
    const users = P.segs.filter(s => s.usePublic).length;
    return `
      <div class="sq-pub ${P.pub.open ? '' : 'closed'}">
        <div class="sq-pub-h" onclick="SeqUI.set('pubOpen', ${!P.pub.open})">
          <b>公共参数</b><span class="sq-sub">${P.pub.assets.length} 个素材 · ${users}/${P.segs.length} 段在用 · 公共素材在每段里排在最前面</span>
          <span class="sq-grow"></span><span>${P.pub.open ? '收起 ▴' : '展开 ▾'}</span>
        </div>
        ${P.pub.open ? `
        <textarea class="sq-ta" rows="2" placeholder="公共提示词（可选）：加在每个「使用公共参数」段的提示词前面，例如人物外貌、画风" oninput="SeqUI.set('pubPrompt', this.value, true)">${H(P.pub.prompt)}</textarea>
        <div class="sq-assets">
          ${refs.map(r => assetChip(r, null, 'pub')).join('')}
          <button type="button" class="sq-add" onclick="SeqUI.addPub()">+ 素材</button>
        </div>
        <div class="sq-sub">公共音频/视频在每段里默认接着上一段用到的位置往后取，长度 = 该段时长；在段里点时间可单独改。</div>
        ${contLoraRow()}` : ''}
      </div>`;
  }

  // Local: a LoRA only the continued segments get (e.g. H3 Anti-Burn against "burn" building up clip after clip)
  function contLoraRow() {
    const cl = P.pub.contLora || { file: '', strength: 0.5 };
    const loras = (appStatus?.models?.available_loras || []).filter(l => l.role !== 'codecopsd' && l.role !== 'dwd_adapter');
    return `<div class="sq-row" title="只挂在接着上一段（或下一段）续写的段上，第一段和硬切的段不挂。用来压长视频越接越「烧」：脸部纹理越来越粗、画面越来越生硬。抗烧 LoRA 建议从 0.5 开始试">
          <span class="sq-sub" style="white-space:nowrap;">续写段额外 LoRA</span>
          <select class="sq-mini sq-lora-sel" style="flex:1;min-width:0;" onchange="SeqUI.set('contLoraFile', this.value, true)"><option value="">不挂</option>${loras.map(l => `<option value="${H(l.filename)}" ${cl.file === l.filename ? 'selected' : ''}>${H(l.filename)}</option>`).join('')}</select>
          <input type="number" class="sq-mini mono" style="width:64px;" step="0.05" min="0" max="2" value="${H(cl.strength ?? 0.5)}" title="强度" onchange="SeqUI.set('contLoraStr', this.value, true)" />
        </div>`;
  }

  function seamHtml(s, i) {
    const on = P.contEnabled && s.cont.on;
    const ins = `<button type="button" class="sq-seam-btn sq-ins" onclick="SeqUI.insertBridge('${s.id}')" title="在第 ${i} 段和第 ${i + 1} 段中间插一段过渡：开头接第 ${i} 段的结尾，结尾接第 ${i + 1} 段的开头">⊕ 插入过渡段</button>`;
    if (!P.contEnabled) return `<div class="sq-seam off"><span>✂ 硬切（段间承接总开关已关）</span>${ins}</div>`;
    if (!on) return `<div class="sq-seam off"><button type="button" class="sq-seam-btn" onclick="SeqUI.cont('${s.id}','on',true)" title="点一下改成承接上一段">✂ 硬切 · 不承接上段</button>${ins}</div>`;
    const back = s.cont.dir === 'back';
    return `<div class="sq-seam ${back ? 'back' : ''}">
      <button type="button" class="sq-seam-btn on" onclick="SeqUI.cont('${s.id}','on',false)" title="点一下改成硬切">${back ? '⟲ 倒接' : '⛓ 承接上段'}</button>
      <select class="sq-mini" title="承接：第 ${i + 1} 段的开头接第 ${i} 段的结尾（第 ${i} 段先出）。倒接：第 ${i} 段的结尾接第 ${i + 1} 段的开头（第 ${i + 1} 段先出，第 ${i} 段倒着往前补）" onchange="SeqUI.cont('${s.id}','dir',this.value)">
        <option value="fwd" ${back ? '' : 'selected'}>第 ${i + 1} 段接第 ${i} 段 ↓</option>
        <option value="back" ${back ? 'selected' : ''}>第 ${i} 段倒接第 ${i + 1} 段 ↑</option>
      </select>
      <select class="sq-mini" title="${back ? '锁住下一段开头几帧放在上一段结尾' : '接上一段最后几帧'}（越多越连贯，但新内容越少）" onchange="SeqUI.cont('${s.id}','ctx',+this.value)">${CTX.map(n => `<option value="${n}" ${s.cont.ctx === n ? 'selected' : ''}>${n} 帧 · ${fmtS(n / FPS)}s</option>`).join('')}</select>
      <select class="sq-mini" title="引导：承接的帧原样锁住；引导+重绘：承接帧也轻微重画，接缝更自然" onchange="SeqUI.cont('${s.id}','mode',this.value)">
        <option value="guide" ${s.cont.mode === 'guide' ? 'selected' : ''}>原样锁住</option>
        <option value="redraw" ${s.cont.mode === 'redraw' ? 'selected' : ''}>锁住+轻重绘</option>
      </select>
      ${s.cont.mode === 'redraw' ? `<label class="sq-sub">重绘 <input type="number" class="sq-num" min="0.02" max="0.95" step="0.02" value="${s.cont.redraw}" onchange="SeqUI.cont('${s.id}','redraw',+this.value)" /></label>` : ''}
      <span class="sq-sub">声音也一起接上</span>
      ${ins}
    </div>`;
  }

  function frameSlot(seg, which, label, disabledText) {
    const f = seg[which];
    if (disabledText) return `<div class="sq-slot dis"><div class="sq-slot-l">${label}</div><div class="sq-sub">${disabledText}</div></div>`;
    if (f) return `<div class="sq-slot has" data-seg="${seg.id}" data-which="${which}"><img src="${H(f.url)}" onclick="previewBySrc('${H(f.url)}','${H(f.name || '')}')" title="点击放大" /><div class="sq-slot-l">${label}</div><button type="button" class="sq-x" onclick="SeqUI.frame('${seg.id}','${which}',null)">×</button></div>`;
    return `<div class="sq-slot" data-seg="${seg.id}" data-which="${which}" onclick="SeqUI.frame('${seg.id}','${which}')"><div class="sq-slot-l">${label}</div><div class="sq-sub">点击上传</div></div>`;
  }

  const mmss = (t) => { t = Math.max(0, Math.round(t)); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`; };
  // tela's HUD line → one short phrase; anything unrecognised (perf warnings, exit codes) keeps the last phrase
  let hudLast = { txt: '', frac: 0 };
  function hudInfo(txt) {
    const t = String(txt || '');
    const m = /step\s+(\d+)\s*\/\s*(\d+)/i.exec(t);
    if (m) hudLast = { txt: `采样 ${m[1]}/${m[2]} 步`, frac: 0.1 + 0.8 * (+m[1] / Math.max(1, +m[2])) };
    else if (/decode/i.test(t)) hudLast = { txt: '解码成视频', frac: 0.92 };
    else if (/encode|calibrate/i.test(t)) hudLast = { txt: '编码素材', frac: Math.max(hudLast.frac, 0.05) };
    else if (/loading|load\b/i.test(t) && !hudLast.txt) hudLast = { txt: '加载模型', frac: 0.02 };
    return hudLast;
  }
  const hudStep = (txt) => hudInfo(txt).txt;
  function liveChip(seg) {
    const e = live?.segs?.[seg.id];
    if (!e) return '';
    const ago = live.now - (live.updated || live.now);
    if (live.running) {
      if (e.state === 'running' && live.current !== seg.id) return '';
      if (e.state === 'running') return `<span class="sq-st run" title="正在生成这一段">⏳ 生成中 · ${hudStep(live.hud) || '准备'} · ${mmss(live.now - e.t0)}</span>`;
      if (e.state === 'queued') return `<span class="sq-st" title="这一轮会跑，排在后面">排队中</span>`;
      if (e.state === 'rendered') return `<span class="sq-st ok" title="这一轮刚生成完">✓ 本轮已出片 · ${mmss(e.secs || 0)}</span>`;
      if (e.state === 'cached') return `<span class="sq-st ok" title="参数没变，这一轮直接用缓存">✓ 用缓存</span>`;
      return '';
    }
    if (e.state === 'canceled' && ago < 3600) return `<span class="sq-st warn" title="这一轮被手动停止，这段没生成完">■ 已停止</span>`;
    if (e.state === 'error' && ago < 3600) return `<span class="sq-st bad" title="${H(live.error || '')}">✗ 这段出错了</span>`;
    return '';
  }
  function liveBar() {
    if (!live) return '';
    const segs = P.segs.filter(x => live.segs?.[x.id]);
    const busy = segs.filter(x => ['running', 'rendered', 'cached', 'queued'].includes(live.segs[x.id].state));
    const done = segs.filter(x => ['rendered', 'cached', 'skipped'].includes(live.segs[x.id].state)).length;
    const total = live.now - (live.started || live.now);
    if (live.running) {
      const cur = P.segs.findIndex(x => x.id === live.current);
      const stage = { join: '拼接各段', level: '接缝调色', bridge: '接缝补帧（RIFE）' }[live.stage];
      const what = stage ? `正在${stage}` : (cur >= 0 ? `第 ${cur + 1} 段生成中 · ${hudStep(live.hud) || '准备'}` : '准备中');
      const inSeg = cur >= 0 && live.segs[live.current]?.state === 'running' ? hudInfo(live.hud).frac : 0;
      const pct = segs.length ? Math.round(100 * (stage ? 0.97 : (done + inSeg) / segs.length)) : 0;
      return `<div class="sq-live"><span>▶ ${what}</span><span class="sq-grow"></span><span>${done}/${segs.length} 段完成 · 已用 ${mmss(total)}</span><div class="sq-live-bar"><i style="width:${pct}%"></i></div></div>`;
    }
    if (live.updated && live.now - live.updated < 120) {
      if (live.error === 'canceled') return `<div class="sq-live">■ 这一轮已手动停止（已完成的段都存进缓存了，下次直接用）</div>`;
      if (live.stage === 'error') return `<div class="sq-live bad" title="${H(live.error || '')}">✗ 这一轮没跑完：${H(live.error === 'interrupted' ? '任务被中断（Studio 重启或崩溃）' : (live.error || '').slice(0, 80))}</div>`;
      return `<div class="sq-live ok">✓ 这一轮完成：${H(live.final || '')}（${busy.length} 段 · 用时 ${mmss((live.updated || 0) - (live.started || 0))}）</div>`;
    }
    return '';
  }
  function paintLive() {
    const el = box(); if (!el) return;
    const bar = el.querySelector('.sq-live-slot'); if (bar) bar.innerHTML = liveBar();
    P.segs.forEach(seg => { const c = el.querySelector(`.sq-card[data-id="${seg.id}"] .sq-st`); if (c) c.outerHTML = statusChip(seg); });
  }

  function statusChip(seg) {
    const lc = liveChip(seg);
    if (lc) return lc;
    const sig = sigOf(seg);
    if (seg.reroll) return `<span class="sq-st warn" title="下次运行会换个种子再出一版">待再抽</span>`;
    const si = P.segs.indexOf(seg);
    if (chainStale(seg, si)) return `<span class="sq-st warn" title="上一段的主线换了版本，本段要重跑才能接上">需重跑</span>`;
    if (seg.out && seg.lastSig && seg.lastSig === sig) return `<span class="sq-st ok" title="上次出片的参数和现在一样">已出片</span>`;
    if (seg.out && !seg.lastSig) return `<span class="sq-st ok" title="有上次的成片；参数没变的话运行时会直接用缓存">已出片</span>`;
    if (seg.out) return `<span class="sq-st warn" title="改过参数，勾选运行后会重跑">参数已改</span>`;
    return `<span class="sq-st">未出片</span>`;
  }

  function cardHtml(s, i) {
    const n = i + 1;
    const cont = contFwd(i);
    const bwd = contBack(i);
    const nx = bwd ? P.segs[i + 1] : null;
    const fr = frames(s.seconds);
    const refs = refsOf(s);
    const bad = badTags(s);
    const loras = (appStatus?.models?.available_loras || []).filter(l => l.role !== 'codecopsd' && l.role !== 'dwd_adapter');
    const rms = appStatus?.models?.available_refmods || [];
    const audios = [...(s.usePublic ? P.pub.assets : []), ...s.assets].filter(a => a.kind === 'audio');
    const head = `
      <div class="sq-card-h">
        <span class="sq-drag" draggable="true" ondragstart="SeqUI.dragStart(event,'${s.id}')" title="拖动排序">⋮⋮</span>
        <b>第 ${n} 段</b>
        ${cont && bwd ? `<span class="sq-badge" title="开头接第 ${n - 1} 段的结尾，结尾接第 ${n + 1} 段的开头；那两段都出片后才出这一段">过渡段</span>` : ''}
        ${statusChip(s)}
        <span class="sq-grow"></span>
        <label class="sq-chk" title="勾选：这次生成会跑这一段（参数没变用缓存）"><input type="checkbox" ${s.run ? 'checked' : ''} onchange="SeqUI.seg('${s.id}','run',this.checked)" /> 运行</label>
        <button type="button" class="sq-ico" title="只跑这一段（其它段用上次的成片拼接）" onclick="SeqUI.runOnly('${s.id}')">▶</button>
        <button type="button" class="sq-ico" title="复制这一段" onclick="SeqUI.dup('${s.id}')">⧉</button>
        <button type="button" class="sq-ico" title="删除这一段" onclick="SeqUI.del('${s.id}')">🗑</button>
        <button type="button" class="sq-ico" title="${s.collapsed ? '展开' : '折叠'}" onclick="SeqUI.seg('${s.id}','collapsed',${!s.collapsed})">${s.collapsed ? '▾' : '▴'}</button>
      </div>
      <div class="sq-card-h2">
        <div class="seg sq-types">${TYPES.map(t => `<button type="button" class="seg-item ${s.type === t.v ? 'active' : ''}" title="${t.tip}" onclick="SeqUI.seg('${s.id}','type','${t.v}')">${t.label}</button>`).join('')}</div>
        <label class="sq-sub" title="H3 帧数按 17k+5 对齐">时长 <input type="number" class="sq-num" min="1" max="30" step="0.5" value="${s.seconds}" onchange="SeqUI.seg('${s.id}','seconds',+this.value)" /> 秒 <span class="mono">→ ${fr} 帧${cont ? ` + 承接 ${s.cont.ctx}` : ''}${bwd ? ` + 倒接 ${nx.cont.ctx}` : ''}</span></label>
      </div>`;
    if (s.collapsed) {
      return `<div class="sq-card collapsed" data-id="${s.id}" ondragover="SeqUI.dragOver(event)" ondrop="SeqUI.drop(event,'${s.id}')">${head}<div class="sq-sub sq-peek">${H((s.prompt || '（还没写提示词）').slice(0, 90))}</div></div>`;
    }
    const showFirst = s.type === 'i2v' || s.type === 'fl2v';
    const showLast = s.type === 'fl2v';
    const frameRow = (showFirst || showLast) ? `<div class="sq-frames">
        ${showFirst ? frameSlot(s, 'first', '首帧', cont ? `开头由上一段最后 ${s.cont.ctx} 帧接上，不用首帧` : (bwd ? '倒接段不用首帧（结尾锁着下一段的开头）' : '')) : ''}
        ${showLast ? frameSlot(s, 'last', '尾帧', bwd ? `结尾由第 ${n + 1} 段开头 ${nx.cont.ctx} 帧接上，不用尾帧` : '') : ''}
      </div>` : '';
    const lockSel = s.audio.mode === 'lock' ? `
        <select class="sq-mini" onchange="SeqUI.audio('${s.id}','src',this.value)">
          <option value="">选择驱动音频…</option>
          ${audios.map(a => `<option value="${a.id}" ${s.audio.src === a.id ? 'selected' : ''}>${H(a.name)}${P.pub.assets.includes(a) ? '（公共）' : ''}</option>`).join('')}
        </select>
        ${s.audio.src ? `<button type="button" class="btn btn-sm" onclick="SeqUI.trim('${P.pub.assets.some(a => a.id === s.audio.src) ? 'pub' : 'seg'}','${s.audio.src}','${s.id}')">播放/裁切</button>` : ''}
        <button type="button" class="btn btn-sm" onclick="SeqUI.addAudio('${s.id}')">+ 上传音频</button>` : '';
    const ov = s.ov || {};
    return `<div class="sq-card" data-id="${s.id}" ondragover="SeqUI.dragOver(event)" ondrop="SeqUI.drop(event,'${s.id}')">
      ${head}
      <div class="sq-body">
        <div class="sq-row">
          <label class="sq-chk" title="关掉：本段不用公共提示词和公共素材，素材编号也不给公共素材留位置"><input type="checkbox" ${s.usePublic ? 'checked' : ''} onchange="SeqUI.seg('${s.id}','usePublic',this.checked)" /> 使用公共参数</label>
          ${s.usePublic && P.pub.prompt ? `<span class="sq-sub" title="${H(P.pub.prompt)}">（会加上公共提示词）</span>` : ''}
        </div>
        <textarea class="sq-ta" rows="3" data-seg="${s.id}" placeholder="第 ${n} 段画面与声音描述。输入 @ 可插入素材编号" oninput="SeqUI.prompt('${s.id}', this)" onkeydown="SeqUI.promptKey(event,'${s.id}')">${H(s.prompt)}</textarea>
        <div class="sq-row sq-ai">
          <button type="button" class="sq-add" ${aiBusy[s.id] ? 'disabled' : ''} onclick="SeqUI.ai('${s.id}')" title="用「设置」里的大模型，按本段的类型和素材写成 H3 提示词（会替换上面的文字，可以还原）">${aiBusy[s.id] ? '写词中…' : '✨ AI 写词'}</button>
          <button type="button" class="sq-add" onclick="telaInsertDialog(this.closest('.sq-card').querySelector('textarea.sq-ta[data-seg]'))" title="插入一句台词：(S1) says: <d>[Chinese] …</d>，再点一次换下一个说话人">+ 台词</button>
          <span class="sq-sub">${H(aiRequest(s, i).label || '')}</span>
          ${s.aiPrev != null && !aiBusy[s.id] ? `<button type="button" class="sq-add" onclick="SeqUI.aiUndo('${s.id}')" title="换回 AI 写词前的文字">↶ 还原</button>` : ''}
        </div>
        ${bad.length ? `<div class="sq-warn">提示词里的 ${bad.map(H).join('、')} 没有对应的素材</div>` : ''}
        ${frameRow}
        <div class="sq-assets">
          ${refs.map(r => assetChip(r, s, r.pub ? 'pub' : 'seg')).join('')}
          <button type="button" class="sq-add" onclick="SeqUI.addOwn('${s.id}')">+ 本段素材</button>
          ${s.type !== 'r2v' && refs.length ? `<span class="sq-sub">非「多参考」段也会把这些素材作为参考送进去</span>` : ''}
        </div>
        <div class="sq-row">
          <span class="sq-lbl">声音</span>
          <div class="seg sq-types">
            ${[['generate', 'AI 生成'], ['lock', '锁定音频驱动'], ['mute', '静音']].map(([v, l]) => `<button type="button" class="seg-item ${s.audio.mode === v ? 'active' : ''}" onclick="SeqUI.audio('${s.id}','mode','${v}')">${l}</button>`).join('')}
          </div>
          ${lockSel}
        </div>
        ${s.audio.mode === 'lock' && cont ? `<div class="sq-sub">承接段：开头 ${fmtS(s.cont.ctx / FPS)}s 用上一段的尾音，之后接驱动音频（从裁切起点开始）。</div>` : ''}
        ${s.audio.mode === 'lock' && bwd ? `<div class="sq-sub">倒接段：先放驱动音频（从裁切起点开始），最后 ${fmtS(nx.cont.ctx / FPS)}s 是下一段开头的声音。</div>` : ''}
        <div class="sq-row">
          <span class="sq-lbl">RefMod</span>
          ${(s.refmods || []).map((rm, k) => `<span class="sq-rm">${H(rm.name)} <input type="number" class="sq-num" min="0" max="1" step="0.05" value="${rm.strength}" title="强度" onchange="SeqUI.refmod('${s.id}',${k},'strength',+this.value)" /><button type="button" class="sq-x" onclick="SeqUI.refmod('${s.id}',${k},'del')">×</button></span>`).join('')}
          <select class="sq-mini" onchange="SeqUI.refmod('${s.id}',-1,'add',this.value);this.value=''">
            <option value="">${rms.length ? '+ 添加 RefMod' : '没有已编译的 RefMod'}</option>
            ${rms.map(r => `<option value="${H(r.name)}">${H(r.name)}</option>`).join('')}
          </select>
        </div>
        <details class="sq-adv" ${s.advOpen ? 'open' : ''} ontoggle="SeqUI.segQuiet('${s.id}','advOpen',this.open)">
          <summary>本段单独设置（留空 = 跟随全局）${Object.keys(ov).filter(k => ov[k] !== '' && ov[k] != null).length || s.neg || s.upscaleOff ? ' · 已改' : ''}</summary>
          <div class="sq-grid">
            <div class="sq-loras">
              <div class="sq-lora-row"><span class="sq-lbl">LoRA</span>
                <select class="sq-mini sq-lora-sel" onchange="SeqUI.ov('${s.id}','lora',this.value)"><option value="">跟随全局</option><option value="none" ${ov.lora === 'none' ? 'selected' : ''}>不用 LoRA</option>${loras.map(l => `<option value="${H(l.filename)}" ${ov.lora === l.filename ? 'selected' : ''}>${H(l.filename)}</option>`).join('')}</select>
                <input type="number" class="sq-num" step="0.05" value="${ov.lora_strength ?? ''}" placeholder="强度" title="强度" onchange="SeqUI.ov('${s.id}','lora_strength',this.value)" /></div>
              ${ov.lora === 'none' ? '' : (ov.extra_loras || []).map((x, k) => `<div class="sq-lora-row"><span class="sq-lbl">+ ${k + 2}</span>
                <select class="sq-mini sq-lora-sel" onchange="SeqUI.lora('${s.id}',${k},'file',this.value)"><option value="">（选一个 LoRA）</option>${loras.map(l => `<option value="${H(l.filename)}" ${x.file === l.filename ? 'selected' : ''}>${H(l.filename)}</option>`).join('')}</select>
                <input type="number" class="sq-num" step="0.05" value="${x.strength ?? 1}" title="强度" onchange="SeqUI.lora('${s.id}',${k},'strength',this.value)" />
                <button type="button" class="sq-x" title="去掉" onclick="SeqUI.lora('${s.id}',${k},'del')">×</button></div>`).join('')}
              ${ov.lora === 'none' ? '' : `<button type="button" class="sq-add" onclick="SeqUI.lora('${s.id}',-1,'add')">+ 加 LoRA</button>
              <span class="sq-sub">${(ov.extra_loras || []).length ? '本段的附加 LoRA 替换全局的附加 LoRA' : '不加就沿用全局的附加 LoRA'}</span>`}
            </div>
            <label>步数 <input type="number" class="sq-num" value="${ov.steps ?? ''}" onchange="SeqUI.ov('${s.id}','steps',this.value)" /></label>
            <label>CFG <input type="number" class="sq-num" step="0.1" value="${ov.cfg ?? ''}" onchange="SeqUI.ov('${s.id}','cfg',this.value)" /></label>
            <label>shift <input class="sq-txt" value="${H(ov.shift ?? '')}" onchange="SeqUI.ov('${s.id}','shift',this.value)" /></label>
            <label>knots <input class="sq-txt" value="${H(ov.knots ?? '')}" onchange="SeqUI.ov('${s.id}','knots',this.value)" /></label>
            <label>种子 <input type="number" class="sq-num" value="${ov.seed ?? ''}" placeholder="全局" onchange="SeqUI.ov('${s.id}','seed',this.value)" /></label>
            <label class="sq-chk"><input type="checkbox" ${s.upscaleOff ? 'checked' : ''} onchange="SeqUI.seg('${s.id}','upscaleOff',this.checked)" /> 本段不超分</label>
          </div>
          <textarea class="sq-ta" rows="2" placeholder="本段负面提示词（CFG>1 才生效；留空用全局）" oninput="SeqUI.segQuiet('${s.id}','neg',this.value)">${H(s.neg)}</textarea>
        </details>
        ${s.out ? outHtml(s, i) : ''}
      </div>
    </div>`;
  }

  // ------------------------------------------------------------------ versions (每次出片都保留，可切主线)
  const viewTake = {};   // segment id → take key being previewed (not necessarily the main line)
  function fmtTime(sec) {
    const d = new Date((sec || 0) * 1000);
    return `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  }
  /** A continued segment whose main-line version was made from another version of the previous segment. */
  /** The versions a version was made from: [{key, sid, no, dir, gone}] (old versions recorded one, as prev_*). */
  function tSrcs(t) {
    if (!t) return [];
    if (Array.isArray(t.srcs) && t.srcs.length) return t.srcs;
    return t.prev_key ? [{ key: t.prev_key, sid: t.prev_sid, no: t.prev_no, gone: !!t.prev_gone }] : [];
  }
  /** The neighbours card i hangs on now: the previous card (↓ seam) and/or the next one (↑ seam). */
  function needSrcs(i) {
    return [contFwd(i) ? P.segs[i - 1] : null, contBack(i) ? P.segs[i + 1] : null].filter(Boolean);
  }
  /** The frame a version is cut at for the next segment to continue from (null = its own end). */
  function effOut(t) {
    if (!t || t.out_f == null || t.locks?.[1] || !t.span || !t.span0) return null;
    return t.span[1] < t.span0[1] ? t.span[1] : null;
  }
  /** 出入点 row under the player: points in seconds of the version's own clip, buttons work at the playhead. */
  function trimHtml(s, t) {
    if (!t || !t.span0) return '';
    const sec = f => (f / 24).toFixed(2) + 's';
    const lockIn = !!t.locks?.[0], lockOut = !!t.locks?.[1];
    const cut = t.span && (t.span[0] !== t.span0[0] || t.span[1] !== t.span0[1]);
    const info = cut ? `用 ${sec(t.span[0])}–${sec(t.span[1])}（原本 ${sec(t.span0[0])}–${sec(t.span0[1])}）` : `用整段 ${sec(t.span0[0])}–${sec(t.span0[1])}`;
    const b = (lbl, fn, dis, tip) => `<button type="button" class="btn btn-sm" ${dis ? 'disabled' : ''} title="${H(tip)}" onclick="SeqUI.${fn}('${s.id}','${H(t.key)}')">${lbl}</button>`;
    return `<div class="sq-trim">
        <span class="sq-lbl">出入点</span>
        ${b('入点 = 这里', 'trimIn', lockIn, lockIn ? '开头接着上一段（或被上一段倒接），剪掉会对不上接缝' : '成片里这一版从播放器当前位置开始')}
        ${b('出点 = 这里', 'trimOut', lockOut, lockOut ? '结尾锁在下一段开头上，剪掉会对不上接缝' : '成片里这一版剪到播放器当前位置；接着它的下一段也从这里接（下次运行重跑下一段）')}
        ${b('结尾退 17 帧', 'trimDrop', lockOut, '结尾跑偏了：出点往前挪 17 帧，下一段从那里重新接（原片完整保留）')}
        ${cut || t.in_f != null || t.out_f != null ? b('清除', 'trimClear', false, '回到整段（原片一直都在）') : ''}
        <span class="sq-sub">${info}</span>
      </div>`;
  }
  /** The main version of card i was not made from the current main versions of the cards it hangs on. */
  function chainStale(s, i) {
    if (!s.out) return false;
    const t = (s.out.takes || []).find(x => x.key === s.out.active);
    const have = tSrcs(t);
    if (!t || !have.length) return false;  // unknown (made before sources were recorded)
    return needSrcs(i).some(nb => {
      const x = have.find(h => h.sid === nb.id);
      if (!x || x.gone || x.key !== nb.out?.active) return true;
      // the version is right, but its out point moved since this one was made from it
      return x.dir === 'prev' && (x.out ?? null) !== effOut((nb.out.takes || []).find(k => k.key === nb.out.active));
    });
  }
  /** Which versions of which segments a version continues from, and whether that still holds. */
  function lineage(t) {
    const list = tSrcs(t);
    if (!list.length) return null;
    const selfIdx = P.segs.findIndex(x => x.out?.takes?.some(k => k.key === t.key));
    const parts = list.map(x => {
      const j = P.segs.findIndex(sg => sg.id === x.sid);
      const seg = j >= 0 ? `第 ${j + 1} 段` : '相邻段';
      const no = x.no ? `#${x.no}` : '某个版本';
      const verb = j >= 0 && selfIdx >= 0 && j > selfIdx ? '倒接' : '接自';
      // the seam was changed since (hard cut / other direction / cards moved): history only, nothing to warn about
      const linked = selfIdx < 0 || j < 0 || (j === selfIdx - 1 && contFwd(selfIdx)) || (j === selfIdx + 1 && contBack(selfIdx));
      if (!linked) return { short: no, warn: false, txt: `当初${verb}${seg} ${no}（现在已经不接它了）` };
      if (x.gone) return { short: no + '已删', warn: true, txt: `${verb}${seg} ${no}（这个版本已删除，接缝对不上了，建议重跑）` };
      const mainKey = P.segs[j]?.out?.active;
      if (mainKey && mainKey !== x.key) {
        const mainNo = (P.segs[j].out.takes || []).find(k => k.key === mainKey)?.n;
        return { short: no, warn: true, txt: `${verb}${seg} ${no}，但${seg}主线现在是 #${mainNo ?? '?'}，要重跑才接得上` };
      }
      return { short: no, warn: false, txt: `${verb}${seg} ${no}${mainKey ? '（主线）' : ''}${verb === '倒接' ? '：本段结尾接它的开头' : ''}` };
    });
    // a seam turned on after this version was made: it does not hang on that neighbour yet
    if (selfIdx >= 0) needSrcs(selfIdx).forEach(nb => {
      if (!list.some(x => x.sid === nb.id)) parts.push({ short: '', warn: true, txt: `还没接第 ${P.segs.indexOf(nb) + 1} 段（接缝是后来设的），要重跑` });
    });
    return { short: parts.map(p => p.short).filter(Boolean).join('·'), warn: parts.some(p => p.warn), txt: parts.map(p => p.txt).join('；') };
  }
  /** Versions (any segment) made by continuing from one of `keys`, recursively: [{seg, i, t}]. */
  function childrenOf(keys) {
    const out = [], seen = new Set(keys);
    let front = new Set(keys);
    while (front.size) {
      const nxt = new Set();
      P.segs.forEach((sg, i) => (sg.out?.takes || []).forEach(t => {
        if (!seen.has(t.key) && tSrcs(t).some(x => front.has(x.key))) { seen.add(t.key); nxt.add(t.key); out.push({ seg: sg, i, t }); }
      }));
      front = nxt;
    }
    return out;
  }
  function listTakes(items) {
    const by = new Map();
    items.forEach(({ i, t }) => { if (!by.has(i)) by.set(i, []); by.get(i).push('#' + t.n); });
    return [...by.entries()].sort((a, b) => a[0] - b[0]).map(([i, ns]) => `第 ${i + 1} 段 ${ns.join('、')}`).join('；');
  }
  /** Small dialog with several answers; resolves with the chosen value (null = closed). */
  function askChoice(title, html, buttons) {
    return new Promise(resolve => {
      const ov = document.createElement('div');
      ov.className = 'sq-modal';
      ov.innerHTML = `<div class="sq-modal-in sq-ask">
        <div class="sq-modal-h"><b>${H(title)}</b></div><div class="sq-ask-body">${html}</div>
        <div class="sq-row"><span class="sq-grow"></span>${buttons.map((b, k) => `<button type="button" class="btn btn-sm ${b.cls || ''}" data-k="${k}">${H(b.label)}</button>`).join('')}</div></div>`;
      const done = v => { ov.remove(); resolve(v); };
      ov.addEventListener('click', e => { const k = e.target?.dataset?.k; if (k != null) done(buttons[+k].value); else if (e.target === ov) done(null); });
      document.body.appendChild(ov);
    });
  }
  function outHtml(s, i) {
    const takes = s.out.takes || [];
    const act = s.out.active;
    const showKey = viewTake[s.id] && takes.some(t => t.key === viewTake[s.id]) ? viewTake[s.id] : act;
    const shown = takes.find(t => t.key === showKey) || s.out;
    const src = shown.body_url || shown.raw_url;
    const isMain = showKey === act;
    const chips = takes.map(t => {
      const ln = lineage(t);
      return `<button type="button" class="sq-take ${t.key === act ? 'main' : ''} ${t.key === showKey ? 'view' : ''} ${ln?.warn ? 'stale' : ''}"
        onclick="SeqUI.viewTake('${s.id}','${H(t.key)}')" title="${fmtTime(t.at)}${t.seed != null ? ' · 种子 ' + t.seed : ''}${t.reroll ? ' · 再抽' : ''}${t.key === act ? ' · 主线' : ''}${ln ? ' · ' + H(ln.txt) : ''}">#${t.n}${t.key === act ? ' ★' : ''}${ln && ln.short ? `<small class="sq-take-from"> ←${H(ln.short)}</small>` : ''}<span class="sq-take-x" title="删除这个版本" onclick="event.stopPropagation();SeqUI.delTake('${s.id}','${H(t.key)}')">✕</span></button>`;
    }).join('');
    const shownT = takes.find(t => t.key === showKey);
    const ln = lineage(shownT);
    const unknownFrom = !ln && shownT && (contFwd(i) || contBack(i)) && shownT.prev_key == null && !shownT.srcs;
    const kids = shownT ? childrenOf([shownT.key]).filter(c => tSrcs(c.t).some(x => x.key === shownT.key)) : [];
    return `<div class="sq-out">
        <video src="${H(src)}${shownT?.span ? '?v=' + shownT.span.join('-') : ''}" controls preload="metadata" data-seqvid="${s.id}"></video>
        <div class="sq-takes">
          ${takes.length ? `<span class="sq-lbl">版本</span>${chips}` : ''}
          ${takes.length > 1 && !isMain ? `<button type="button" class="btn btn-sm btn-blue" onclick="SeqUI.pickTake('${s.id}','${H(showKey)}')">设为主线</button>` : ''}
          <button type="button" class="btn btn-sm ${s.reroll ? 'btn-blue' : ''}" onclick="SeqUI.reroll('${s.id}')" title="参数不变，换个种子再出一版（旧版本都保留，可以随时切回来）">${s.reroll ? '✓ 下次运行再抽一次' : '🎲 再抽一次'}</button>
        </div>
        ${trimHtml(s, shownT)}
        <span class="sq-sub">${isMain ? '主线' : `正在看 #${(takes.find(t => t.key === showKey) || {}).n} · 不是主线`}${shown.ctx ? `（已去掉开头 ${shown.ctx} 帧承接部分）` : ''}</span>
        ${ln ? `<span class="sq-sub sq-from ${ln.warn ? 'sq-warn' : ''}">↖ ${H(ln.txt)}</span>` : ''}
        ${unknownFrom ? `<span class="sq-sub sq-from">↖ 接自上一段哪个版本：不清楚（旧版本没有记录）</span>` : ''}
        ${kids.length ? `<span class="sq-sub sq-from">↘ ${H(listTakes(kids))} 是接着这个版本出的</span>` : ''}
      </div>`;
  }

  // ------------------------------------------------------------------ signature (for 已出片/参数已改)
  /** What a version remembers of its card, so switching to it brings its prompt/settings back. */
  const SNAP_KEYS = ['type', 'seconds', 'prompt', 'neg', 'usePublic', 'first', 'last', 'assets', 'pubTrim', 'audio', 'refmods', 'ov', 'upscaleOff', 'cont'];
  function snapOf(seg) {
    const o = {};
    SNAP_KEYS.forEach(k => { o[k] = JSON.parse(JSON.stringify(seg[k] ?? null)); });
    return o;
  }
  /** Neighbour pairs (above id + card id) before cards are deleted / moved. */
  function seamPairs() { return new Set(P.segs.slice(1).map((s, k) => P.segs[k].id + '>' + s.id)); }
  /** Seams between cards that were not neighbours before become hard cuts (never silently join unrelated clips). */
  function cutNewSeams(pairs) {
    const cut = [];
    P.segs.forEach((s, i) => {
      if (i > 0 && s.cont.on && !pairs.has(P.segs[i - 1].id + '>' + s.id)) { s.cont.on = false; cut.push(`${i}/${i + 1}`); }
    });
    if (cut.length) toast(`第 ${cut.join('、')} 段之间原来不相邻，接缝先改成硬切，需要的话再打开`);
  }
  function sigLinks(idx, seg, prev) {
    const f = contFwd(idx) ? [seg.cont, prev?.lastSig] : null;
    const b = contBack(idx) ? ['back', P.segs[idx + 1].cont, P.segs[idx + 1].lastSig] : null;
    return f && b ? [f, b] : (f || b || 0);
  }
  function sigOf(seg) {
    const idx = P.segs.indexOf(seg);
    const prev = idx > 0 ? P.segs[idx - 1] : null;
    return JSON.stringify([seg.type, seg.seconds, seg.prompt, seg.neg, seg.usePublic, seg.usePublic ? P.pub.prompt : '',
      seg.first?.path, seg.last?.path, refsOf(seg).map(r => [r.a.path, r.a.size, r.pub ? seg.pubTrim[r.a.id] : [r.a.start, r.a.end]]),
      seg.audio, seg.refmods, seg.ov, seg.upscaleOff, sigLinks(idx, seg, prev)]);
  }

  // ------------------------------------------------------------------ trim modal (F2/F5)
  function findAsset(ctx, id, segId) {
    if (ctx === 'pub') return P.pub.assets.find(a => a.id === id);
    const s = segById(segId);
    return s ? s.assets.find(a => a.id === id) : null;
  }
  function openTrim(ctx, id, segId) {
    const a = findAsset(ctx, id, segId);
    if (!a) return;
    const seg = segId ? segById(segId) : null;
    const isPubInSeg = ctx === 'pub' && seg;
    const cur = isPubInSeg ? (seg.pubTrim[id] || { start: 0, end: a.dur }) : { start: a.start || 0, end: a.end };
    const dur = Number(a.dur) || 0;
    let st = Number(cur.start) || 0;
    let en = cur.end == null ? dur : Number(cur.end);
    const ov = document.createElement('div');
    ov.className = 'sq-modal';
    const tag = a.kind === 'video' ? 'video' : 'audio';
    const title = isPubInSeg ? `第 ${P.segs.indexOf(seg) + 1} 段使用「${a.name}」的哪一部分` : (ctx === 'pub' ? `公共素材「${a.name}」（只播放；每段用哪部分在段里裁）` : `裁切「${a.name}」`);
    const canTrim = !(ctx === 'pub' && !seg);
    ov.innerHTML = `<div class="sq-modal-in" onclick="event.stopPropagation()">
      <div class="sq-modal-h"><b>${H(title)}</b><span class="sq-grow"></span><button type="button" class="btn btn-sm" data-act="close">关闭</button></div>
      <${tag} src="${H(a.url)}" controls preload="auto" class="sq-media"></${tag}>
      ${canTrim ? `<div class="sq-bar"><div class="sq-bar-sel"></div><input type="range" class="sq-r a" min="0" max="${dur}" step="0.01" value="${st}" /><input type="range" class="sq-r b" min="0" max="${dur}" step="0.01" value="${en}" /></div>
      <div class="sq-row">
        <label>起点 <input type="number" class="sq-num st" step="0.01" min="0" max="${dur}" value="${fmtS(st)}" /> s</label>
        <label>终点 <input type="number" class="sq-num en" step="0.01" min="0" max="${dur}" value="${fmtS(en)}" /> s</label>
        <span class="sq-sub len"></span><span class="sq-grow"></span>
        <button type="button" class="btn btn-sm" data-act="play">▶ 播放选段</button>
        ${isPubInSeg ? `<button type="button" class="btn btn-sm" data-act="auto" title="恢复：接着上一段用到的位置往后取">恢复自动</button>` : ''}
        <button type="button" class="btn btn-sm btn-blue" data-act="ok">确定</button>
      </div>
      ${isPubInSeg ? `<div class="sq-sub">${seg.pubTrim[id]?.manual ? '已手动设置，后面的段会接着这里的终点往后取。' : '当前是自动：接着上一段的终点往后取，长度 = 本段时长。'}</div>` : ''}` : ''}
    </div>`;
    document.body.appendChild(ov);
    const media = ov.querySelector('.sq-media');
    const close = () => { media.pause(); ov.remove(); };
    ov.addEventListener('click', close);
    ov.querySelector('[data-act=close]').onclick = close;
    if (!canTrim) return;
    const ra = ov.querySelector('.sq-r.a'), rb = ov.querySelector('.sq-r.b');
    const ia = ov.querySelector('.st'), ib = ov.querySelector('.en');
    const sel = ov.querySelector('.sq-bar-sel'), len = ov.querySelector('.len');
    const sync = (from) => {
      if (from === 'r') { st = +ra.value; en = +rb.value; }
      if (from === 'i') { st = +ia.value; en = +ib.value; }
      st = Math.max(0, Math.min(st, dur)); en = Math.max(0, Math.min(en, dur));
      if (en < st + 0.05) { if (from === 'r' && document.activeElement === ra) st = Math.max(0, en - 0.05); else en = Math.min(dur, st + 0.05); }
      ra.value = st; rb.value = en; ia.value = fmtS(st); ib.value = fmtS(en);
      const pa = dur ? st / dur * 100 : 0, pb = dur ? en / dur * 100 : 100;
      sel.style.left = pa + '%'; sel.style.width = Math.max(0, pb - pa) + '%';
      len.textContent = `选中 ${fmtS(en - st)} 秒` + (seg ? `（本段 ${fmtS(seg.seconds)} 秒）` : '');
    };
    [ra, rb].forEach(r => r.addEventListener('input', () => { sync('r'); media.currentTime = r === ra ? st : Math.max(st, en - 1); }));
    [ia, ib].forEach(r => r.addEventListener('change', () => sync('i')));
    sync();
    let stopAt = null;
    media.addEventListener('timeupdate', () => { if (stopAt != null && media.currentTime >= stopAt) { media.pause(); stopAt = null; } });
    ov.querySelector('[data-act=play]').onclick = () => { media.currentTime = st; stopAt = en; media.play(); };
    const auto = ov.querySelector('[data-act=auto]');
    if (auto) auto.onclick = () => { delete seg.pubTrim[id]; close(); save(); render(); };
    ov.querySelector('[data-act=ok]').onclick = () => {
      if (isPubInSeg) seg.pubTrim[id] = { start: +st.toFixed(3), end: +en.toFixed(3), manual: true };
      else { a.start = +st.toFixed(3); a.end = en >= dur - 0.01 ? null : +en.toFixed(3); }
      close(); save(); render();
    };
  }

  // ------------------------------------------------------------------ @ mention
  let popEl = null;
  function hidePop() { if (popEl) { popEl.remove(); popEl = null; } }
  function showPop(ta, seg) {
    hidePop();
    const refs = refsOf(seg);
    if (!refs.length) return;
    popEl = document.createElement('div');
    popEl.className = 'sq-pop';
    popEl.innerHTML = refs.map(r => `<div class="sq-pop-i" data-tag="${H(r.tag)}">${r.label}${r.pub ? '·公' : ''} <span class="sq-sub">${H(r.a.name)}</span></div>`).join('');
    const rc = ta.getBoundingClientRect();
    popEl.style.left = rc.left + 'px'; popEl.style.top = (rc.bottom + 2) + 'px';
    document.body.appendChild(popEl);
    popEl.querySelectorAll('.sq-pop-i').forEach(it => it.addEventListener('mousedown', (e) => {
      e.preventDefault();
      const pos = ta.selectionStart;
      const before = ta.value.slice(0, pos).replace(/[@＠]$/, '');
      ta.value = before + it.dataset.tag + ta.value.slice(pos);
      seg.prompt = ta.value;
      hidePop(); save();
    }));
    setTimeout(() => ta.addEventListener('blur', hidePop, { once: true }), 0);
  }

  // ------------------------------------------------------------------ drag reorder
  let dragId = null;
  let exportMode = false;   // 导出整片: next submit joins the main-line versions, renders nothing
  let exportRange = null;   // 导出指定范围: [from, to] segment numbers, only for that export
  let aDrag = null;   // asset being dragged: {ctx: 'pub'|'seg', sid, aid}

  // ------------------------------------------------------------------ status from backend
  let live = null, liveTimer = 0;
  function schedulePoll() {
    clearTimeout(liveTimer);
    liveTimer = setTimeout(async () => { if (!box()?.classList.contains('hidden')) await refreshStatus(); schedulePoll(); }, live?.running ? 1500 : 5000);
  }
  async function refreshStatus() {
    try {
      const d = await apiJson('/api/seq/status?project_id=' + encodeURIComponent(P.projectId));
      const was = !!live?.running;
      const prevCur = live?.current;
      live = d.progress ? Object.assign(d.progress, { now: d.now || Date.now() / 1000 }) : null;
      if (live?.current !== prevCur) hudLast = { txt: '', frac: 0 };
      if (was !== !!live?.running) schedulePoll();
      paintLive();
      let changed = false;
      const ids = new Set((d.segments || []).map(e => e.id));
      P.segs.forEach(s => { if (s.out && !ids.has(s.id)) { s.out = null; changed = true; } });  // every version deleted
      (d.segments || []).forEach(e => {
        const s = P.segs.find(x => x.id === e.id);
        if (!s) return;
        const key = JSON.stringify(e);
        if (!s.out || s.out._k !== key) { s.out = Object.assign({}, e, { _k: key }); changed = true; }
      });
      if (changed) { save(); if (!box()?.contains(document.activeElement)) render(); }
    } catch (e) { /* backend older than this file */ }
  }

  // ------------------------------------------------------------------ public API
  const api = {
    init() { render(); refreshStatus(); schedulePoll(); },
    render,
    set(k, v, quiet) {
      if (k === 'pubOpen') P.pub.open = v;
      else if (k === 'pubPrompt') P.pub.prompt = v;
      else if (k === 'contLoraFile') P.pub.contLora = { ...(P.pub.contLora || { strength: 0.5 }), file: v };
      else if (k === 'contLoraStr') P.pub.contLora = { ...(P.pub.contLora || { file: '' }), strength: Math.max(0, Math.min(2, Number(v) || 0)) };
      else P[k] = v;
      save(); if (!quiet) render();
    },
    seg(id, k, v) {
      const s = segById(id); if (!s) return;
      s[k] = v;
      if (k === 'seconds') s.seconds = Math.max(0.5, Math.min(60, Number(v) || 5));
      if (k === 'usePublic' && !v && P.pub.assets.some(a => a.id === s.audio.src)) s.audio.src = '';
      save(); render();
    },
    segQuiet(id, k, v) { const s = segById(id); if (s) { s[k] = v; save(); } },
    prompt(id, ta) {
      const s = segById(id); if (!s) return;
      s.prompt = ta.value; save();
      const chip = ta.closest('.sq-card')?.querySelector('.sq-st');
      if (chip) chip.outerHTML = statusChip(s);
      if (/[@＠]/.test(ta.value.slice(ta.selectionStart - 1, ta.selectionStart))) showPop(ta, s); else hidePop();  // Local: ＠ too
    },
    promptKey(e) { if (e.key === 'Escape') hidePop(); },
    async ai(id) {
      const s = segById(id); if (!s || aiBusy[id]) return;
      const i = P.segs.indexOf(s);
      const r = aiRequest(s, i);
      if (r.error) { toast(r.error); return; }
      aiBusy[id] = true; render();
      try {
        const res = await apiJson(r.url, { method: 'POST', body: JSON.stringify(r.body) });
        const cur = segById(id); if (!cur || !res?.prompt) throw new Error('大模型没有返回提示词');
        cur.aiPrev = cur.prompt;
        cur.prompt = String(res.prompt).trim();
        cur.tagMap = Object.fromEntries(refsOf(cur).map(r => [r.a.id, r.tag]));   // tags were written against today's numbering
        save();
        toast(res.h3_validation && res.h3_validation.ok === false
          ? `第 ${i + 1} 段已写入，但 H3 格式校验没完全通过，请看一下`
          : `第 ${i + 1} 段提示词已写好（${r.label}）`);
      } catch (err) {
        toast(`第 ${i + 1} 段 AI 写词失败：${err.message || err}`);
      } finally {
        delete aiBusy[id]; render();
      }
    },
    aiUndo(id) {
      const s = segById(id); if (!s || s.aiPrev == null) return;
      s.prompt = s.aiPrev; delete s.aiPrev; s.tagMap = Object.fromEntries(refsOf(s).map(r => [r.a.id, r.tag])); save(); render();
    },
    insertTag(id, tag) {
      const ta = document.querySelector(`.sq-ta[data-seg="${id}"]`);
      const s = segById(id); if (!s || !ta) return;
      const p = ta.selectionStart ?? ta.value.length;
      ta.value = ta.value.slice(0, p) + tag + ta.value.slice(p);
      s.prompt = ta.value; save(); ta.focus();
    },
    cont(id, k, v) { const s = segById(id); if (!s) return; s.cont[k] = v; save(); render(); },
    audio(id, k, v) {
      const s = segById(id); if (!s) return;
      s.audio[k] = v;
      if (k === 'mode' && v === 'lock' && !s.audio.src) {
        const first = [...(s.usePublic ? P.pub.assets : []), ...s.assets].find(a => a.kind === 'audio');
        if (first) s.audio.src = first.id;
      }
      save(); render();
    },
    async addAudio(id) {
      const s = segById(id); if (!s) return;
      const files = await pickFiles(KIND.audio.accept, false);
      if (!files.length) return;
      await addAssets(s.assets, files);
      const a = s.assets.filter(x => x.kind === 'audio').pop();
      if (a) { s.audio.mode = 'lock'; s.audio.src = a.id; }
      save(); render();
    },
    ov(id, k, v) {
      const s = segById(id); if (!s) return;
      if (v === '' || v == null) delete s.ov[k];
      else s.ov[k] = ['steps', 'seed'].includes(k) ? Math.round(Number(v)) : (['cfg', 'lora_strength'].includes(k) ? Number(v) : v);
      save(); render();
    },
    refmod(id, k, act, v) {
      const s = segById(id); if (!s) return;
      if (act === 'add' && v) { if (!s.refmods.some(r => r.name === v)) s.refmods.push({ name: v, strength: 1.0 }); }
      else if (act === 'del') s.refmods.splice(k, 1);
      else if (act === 'strength') s.refmods[k].strength = Math.max(0, Math.min(1, v));
      save(); render();
    },
    async frame(id, which, clear) {
      const s = segById(id); if (!s) return;
      if (clear === null) { s[which] = null; save(); render(); return; }
      const files = await pickFiles('image/*', false);
      if (!files.length) return;
      try { s[which] = await uploadOne(files[0]); } catch (e) { toast(e.message); }
      save(); render();
    },
    /** Local: Ctrl+V over the 多段 panel. Frame slot → that frame; a card → its own assets; 公共参数 → public assets.
     *  Returns false when the pointer is not over any of them (the generic upload-box paste then decides). */
    pasteFiles(el, files) {
      const slot = el?.closest?.('#pv-seq-box .sq-slot[data-seg]');
      const card = el?.closest?.('#pv-seq-box .sq-card[data-id]');
      const pub = el?.closest?.('#pv-seq-box .sq-pub');
      if (!slot && !card && !pub) return false;
      if (pub && !P.pub.open) { toast('先展开「公共参数」再粘贴'); return true; }
      (async () => {
        if (slot) {
          const s = segById(slot.dataset.seg); if (!s) return;
          const img = files.find(f => (f.type || '').startsWith('image/') || /\.(png|jpe?g|webp|bmp|gif|avif)$/i.test(f.name || ''));
          if (!img) { toast('首尾帧只能放图片'); return; }
          try { s[slot.dataset.which] = await uploadOne(img); } catch (e) { toast(e.message); }
        } else if (card) {
          const s = segById(card.dataset.id); if (!s) return;
          await addAssets(s.assets, files);
        } else {
          await addAssets(P.pub.assets, files);
        }
        save(); render();
      })();
      return true;
    },
    async addPub() {
      const files = await pickFiles('image/*,video/*,.wav,.mp3,.m4a,.flac,.ogg', true);
      if (!files.length) return;
      await addAssets(P.pub.assets, files);
      save(); render();
    },
    async addOwn(id) {
      const s = segById(id); if (!s) return;
      const files = await pickFiles('image/*,video/*,.wav,.mp3,.m4a,.flac,.ogg', true);
      if (!files.length) return;
      await addAssets(s.assets, files);
      save(); render();
    },
    assetSet(ctx, segId, aid, k, v) { const a = findAsset(ctx, aid, segId); if (a) { a[k] = v; save(); } },
    delAsset(ctx, aid, segId) {
      if (ctx === 'pub') {
        if (!confirm('删除这个公共素材？所有段都会去掉它，后面素材的编号会往前补。')) return;
        P.pub.assets = P.pub.assets.filter(a => a.id !== aid);
        P.segs.forEach(s => { delete s.pubTrim[aid]; if (s.audio.src === aid) s.audio.src = ''; });
      } else {
        const s = segById(segId); if (!s) return;
        s.assets = s.assets.filter(a => a.id !== aid);
        if (s.audio.src === aid) s.audio.src = '';
      }
      save(); render();
    },
    trim: openTrim,
    addSeg() {
      const last = P.segs[P.segs.length - 1];
      const s = newSeg(last ? { type: last.type, seconds: last.seconds, cont: Object.assign({}, last.cont, { dir: 'fwd' }), ov: Object.assign({}, last.ov), refmods: JSON.parse(JSON.stringify(last.refmods || [])) } : {});
      if (last) last.collapsed = true;
      P.segs.push(s); save(); render();
      setTimeout(() => document.querySelector(`.sq-ta[data-seg="${s.id}"]`)?.focus(), 30);
    },
    /** +Before: a new card in front of the film; the old first card gets an 倒接 seam (its opening ends the new one). */
    addBefore() {
      const first = P.segs[0];
      if (!first) return api.addSeg();
      if (!P.contEnabled) P.contEnabled = true;
      const s = newSeg({ type: 't2v', seconds: first.seconds, ov: Object.assign({}, first.ov), refmods: JSON.parse(JSON.stringify(first.refmods || [])) });
      first.cont = Object.assign({ ctx: 22, mode: 'guide', redraw: 0.1 }, first.cont, { on: true, dir: 'back' });
      P.segs.unshift(s); save(); render();
      toast('已在最前面加了一段：它的结尾会接上原来第 1 段的开头（原来的段编号都往后挪一位，已出的片不受影响）');
      setTimeout(() => document.querySelector(`.sq-ta[data-seg="${s.id}"]`)?.focus(), 30);
    },
    dup(id) {
      const i = P.segs.findIndex(s => s.id === id); if (i < 0) return;
      const c = JSON.parse(JSON.stringify(P.segs[i]));
      c.id = uid(); c.out = null; c.lastSig = ''; c.assets.forEach(a => { a.id = uid(); }); c.tagMap = {}; c.pubTrim = {};
      if (c.cont) c.cont.dir = 'fwd';
      P.segs.splice(i + 1, 0, newSeg(c)); save(); render();
    },
    del(id) {
      if (P.segs.length <= 1) return toast('至少保留 1 段');
      const s = segById(id);
      if ((s.prompt || '').trim() && !confirm(`删除第 ${P.segs.indexOf(s) + 1} 段？`)) return;
      const pairs = seamPairs();
      P.segs = P.segs.filter(x => x.id !== id);
      cutNewSeams(pairs); save(); render();
    },
    /** A Bridge between card i-1 and card i (the seam above `id`): opens on i-1's ending, ends on i's opening. */
    insertBridge(id) {
      const i = P.segs.findIndex(s => s.id === id); if (i <= 0) return;
      const nx = P.segs[i], pv = P.segs[i - 1];
      if (!P.contEnabled) P.contEnabled = true;
      const base = { ctx: 22, mode: 'guide', redraw: 0.1 };
      const m = newSeg({ type: 't2v', seconds: 3, ov: Object.assign({}, pv.ov), refmods: JSON.parse(JSON.stringify(pv.refmods || [])),
        cont: Object.assign({}, base, { on: true, dir: 'fwd' }) });
      nx.cont = Object.assign({}, base, nx.cont, { on: true, dir: 'back' });
      P.segs.splice(i, 0, m); save(); render();
      toast(`已插入过渡段（第 ${i + 1} 段）：开头接第 ${i} 段，结尾接第 ${i + 2} 段。两边都出片后它才出；原来两段的片不动`);
      setTimeout(() => document.querySelector(`.sq-ta[data-seg="${m.id}"]`)?.focus(), 30);
    },
    async exportRangeFilm() {
      const n = P.segs.length;
      const ans = prompt(`导出第几段到第几段？（共 ${n} 段，例如 2-4；只写一个数字就是只导出那一段）`, n > 1 ? `1-${n}` : '1');
      if (ans == null) return;
      const m = String(ans).trim().match(/^(\d+)\s*(?:[-–~\u81f3\u5230]\s*(\d+))?$/);
      if (!m) return toast('没看懂范围，写成 2-4 这样');
      const a = Math.max(1, Math.min(n, +m[1])), b = Math.max(1, Math.min(n, +(m[2] || m[1])));
      exportRange = [Math.min(a, b), Math.max(a, b)];
      return api.exportFilm(true);
    },
    async exportFilm(keepRange) {
      if (!keepRange) exportRange = null;
      if (live?.running) return toast('正在出片，等这次跑完再导出整片');
      const have = P.segs.filter(s => s.out);
      if (!have.length) return toast('还没有任何一段出过片，没法导出整片');
      const notes = [];
      P.segs.forEach((s, i) => {
        if (exportRange && (i + 1 < exportRange[0] || i + 1 > exportRange[1])) return;
        if (!s.out) notes.push(`第 ${i + 1} 段还没出过片，不进整片`);
        else if (chainStale(s, i)) notes.push(`第 ${i + 1} 段是接着上一段旧版本出的，接缝可能对不上`);
        else if (s.lastSig && s.lastSig !== sigOf(s)) notes.push(`第 ${i + 1} 段改过参数还没重跑，会用上次的成片`);
      });
      if (notes.length && !confirm('导出整片（用每段当前的主线版本，不重跑）：\n\n' + notes.join('\n') + '\n\n继续导出？')) return;
      exportMode = true;
      try { await submitGeneration(); } finally { exportMode = false; exportRange = null; }
    },
    viewTake(id, key) { viewTake[id] = key; render(); },
    // ---- 出入点 (Local): in/out per version; the raw clip is never touched
    async _trim(id, key, upd) {
      const s = segById(id), t = (s?.out?.takes || []).find(x => x.key === key); if (!t) return;
      if (live?.running) return toast('正在出片，等这次跑完再改出入点');
      const body = { project_id: P.projectId, seg_id: id, key, in_f: t.in_f ?? null, out_f: t.out_f ?? null, ...upd };
      let res;
      try {
        res = await apiJson('/api/seq/take/trim', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      } catch (e) { return toast('改出入点失败：' + (e.message || e)); }
      const before = effOut(t);
      Object.assign(t, { span: res.span, span0: res.span0, in_f: res.in_f, out_f: res.out_f });
      const i = P.segs.indexOf(s), redo = [];
      if (key === s.out.active && effOut(t) !== before) dependents(i).forEach(j => { if (contFwd(j)) { P.segs[j].run = true; redo.push(j + 1); } });
      save(); render(); refreshStatus();
      toast(`第 ${i + 1} 段 #${t.n}：成片用 ${(res.span[0] / 24).toFixed(2)}s–${(res.span[1] / 24).toFixed(2)}s` + (redo.length ? `；接着它的第 ${redo.join('、')} 段已勾上运行，点生成会从新出点重新接` : ''));
    },
    _playFrame(id, t) {
      const v = document.querySelector(`video[data-seqvid="${id}"]`);
      return (t.span || t.span0)[0] + Math.round((v?.currentTime || 0) * 24);
    },
    trimIn(id, key) { const t = (segById(id)?.out?.takes || []).find(x => x.key === key); if (t) SeqUI._trim(id, key, { in_f: SeqUI._playFrame(id, t) }); },
    trimOut(id, key) { const t = (segById(id)?.out?.takes || []).find(x => x.key === key); if (t) SeqUI._trim(id, key, { out_f: SeqUI._playFrame(id, t) }); },
    trimDrop(id, key) {  // Geiru Drop: the end went wrong, continue 17 frames earlier
      const t = (segById(id)?.out?.takes || []).find(x => x.key === key); if (!t) return;
      SeqUI._trim(id, key, { out_f: (t.span || t.span0)[1] - 17 });
    },
    trimClear(id, key) { SeqUI._trim(id, key, { in_f: null, out_f: null }); },
    async pickTake(id, key) {
      const s = segById(id); if (!s || !s.out) return;
      if (live?.running) return toast('正在出片，等这次跑完再切换版本');
      try {
        await apiJson('/api/seq/take/select', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ project_id: P.projectId, seg_id: id, key }) });
      } catch (e) { return toast('切换失败：' + (e.message || e)); }
      const t = (s.out.takes || []).find(x => x.key === key);
      if (t?.ui_snap) SNAP_KEYS.forEach(k => { if (k in t.ui_snap && t.ui_snap[k] !== null) s[k] = JSON.parse(JSON.stringify(t.ui_snap[k])); });
      s.lastSig = sigOf(s);
      s.out.active = key; delete viewTake[id];
      // segments continuing from this one were made from the old version: tick them so the next run re-renders them
      const i = P.segs.indexOf(s);
      const redo = [];
      dependents(i).forEach(j => { P.segs[j].run = true; redo.push(j + 1); });
      save(); render(); refreshStatus();
      toast(`第 ${i + 1} 段主线换成 #${t?.n || ''}` + (redo.length ? `；承接它的第 ${redo.join('、')} 段已勾上运行，点生成会重跑并重新拼接` : '；点生成会重新拼接成片'));
    },
    async delTake(id, key) {
      const s = segById(id); if (!s || !s.out) return;
      if (live?.running) return toast('正在出片，等这次跑完再删版本');
      const i = P.segs.indexOf(s);
      const t = (s.out.takes || []).find(x => x.key === key); if (!t) return;
      const kids = childrenOf([key]);
      const head = `删除第 ${i + 1} 段 #${t.n}${key === s.out.active ? '（主线）' : ''}？<br>会删掉它的缓存文件和画廊里出过的这一段视频，<b>删了不能恢复</b>。`;
      const pick = kids.length
        ? await askChoice('删除版本', `${head}<br><br>下面这些版本是接着它出的：<br><b>${H(listTakes(kids))}</b><br>要一起删掉吗？保留的话会标成「接的版本已删除」。`,
            [{ label: '取消', value: null }, { label: '保留它们，只删这个', value: 'keep' }, { label: '一起删除', value: 'all', cls: 'btn-red' }])
        : await askChoice('删除版本', head, [{ label: '取消', value: null }, { label: '删除', value: 'one', cls: 'btn-red' }]);
      if (!pick) return;
      let res;
      try {
        res = await apiJson('/api/seq/take/delete', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ project_id: P.projectId, seg_id: id, key, cascade: pick === 'all' }) });
      } catch (e) { return toast('删除失败：' + (e.message || e)); }
      delete viewTake[id];
      await refreshStatus();
      // segments whose main line moved: bring back the new main version's card settings, re-tick what continues from them
      const redo = new Set();
      (res.main_changed || []).forEach(sid => {
        const sg = segById(sid); if (!sg) return;
        const nt = (sg.out?.takes || []).find(x => x.key === sg.out.active);
        if (nt?.ui_snap) { SNAP_KEYS.forEach(k => { if (k in nt.ui_snap && nt.ui_snap[k] !== null) sg[k] = JSON.parse(JSON.stringify(nt.ui_snap[k])); }); sg.lastSig = sigOf(sg); }
        dependents(P.segs.indexOf(sg)).forEach(j => { P.segs[j].run = true; redo.add(j + 1); });
      });
      save(); render();
      if ((res.outputs || []).length || (res.deleted || []).length) globalThis.refreshGalleryAfterDelete?.();  // Local: the deleted takes' videos leave the gallery now
      const n = (res.deleted || []).length, o = (res.outputs || []).length;
      toast(`已删除 ${n} 个版本` + (o ? `、画廊里 ${o} 个片段` : '') + (redo.size ? `；承接的第 ${[...redo].sort((a, b) => a - b).join('、')} 段已勾上运行` : ''));
    },
    reroll(id) {
      const s = segById(id); if (!s) return;
      s.reroll = !s.reroll;
      if (s.reroll) s.run = true;
      save(); render();
    },
    lora(id, k, act, v) {
      const s = segById(id); if (!s) return;
      const list = Array.isArray(s.ov.extra_loras) ? s.ov.extra_loras : (s.ov.extra_loras = []);
      if (act === 'add') list.push({ file: '', strength: 1.0 });
      else if (act === 'del') list.splice(k, 1);
      else if (act === 'file') list[k].file = v;
      else if (act === 'strength') list[k].strength = Number(v);
      if (!list.length) delete s.ov.extra_loras;
      save(); render();
    },
    aDragStart(e, ctx, sid, aid) {
      e.stopPropagation();
      aDrag = { ctx, sid, aid };
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('text/plain', aid);
      e.currentTarget.classList.add('dragging');
    },
    aDragOver(e, ctx, sid) {
      if (!aDrag || aDrag.ctx !== ctx || aDrag.sid !== sid) return;
      e.preventDefault(); e.stopPropagation();
      e.dataTransfer.dropEffect = 'move';
      document.querySelectorAll('.sq-asset.drag-over').forEach(n => { if (n !== e.currentTarget) n.classList.remove('drag-over'); });
      if (e.currentTarget.dataset.aid !== aDrag.aid) e.currentTarget.classList.add('drag-over');
    },
    aDrop(e, ctx, sid, aid) {
      if (!aDrag || aDrag.ctx !== ctx || aDrag.sid !== sid) return;
      e.preventDefault(); e.stopPropagation();
      const list = ctx === 'pub' ? P.pub.assets : segById(sid)?.assets;
      const from = list ? list.findIndex(a => a.id === aDrag.aid) : -1, to = list ? list.findIndex(a => a.id === aid) : -1;
      aDrag = null;
      if (from < 0 || to < 0 || from === to) return render();
      const [m] = list.splice(from, 1); list.splice(to, 0, m);
      save(); render();   // render() renumbers <Picture n> etc. in every affected prompt
    },
    aDragEnd() { aDrag = null; document.querySelectorAll('.sq-asset.dragging,.sq-asset.drag-over').forEach(n => n.classList.remove('dragging', 'drag-over')); },
    dragStart(e, id) { dragId = id; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', id); },
    dragOver(e) { if (dragId) { e.preventDefault(); e.dataTransfer.dropEffect = 'move'; } },
    drop(e, id) {
      if (!dragId || dragId === id) { dragId = null; return; }
      e.preventDefault();
      const from = P.segs.findIndex(s => s.id === dragId), to = P.segs.findIndex(s => s.id === id);
      const pairs = seamPairs();
      const [m] = P.segs.splice(from, 1); P.segs.splice(to, 0, m);
      cutNewSeams(pairs);
      dragId = null; save(); render();
    },
    runOnly(id) {
      P.segs.forEach(s => { s._runSaved = s.run; s.run = s.id === id; });
      const restore = () => { P.segs.forEach(s => { if ('_runSaved' in s) { s.run = s._runSaved; delete s._runSaved; } }); save(); render(); };
      Promise.resolve(submitGeneration()).finally(restore);
    },
    menu(e) {
      e.stopPropagation();
      document.querySelector('.sq-menu')?.remove();
      const m = document.createElement('div');
      m.className = 'sq-menu';
      m.innerHTML = `<div data-a="film" title="把每段当前的主线版本拼成整片（接缝调色 + 补帧），不重跑任何段">导出整片</div><div data-a="filmr" title="只把其中几段（例如第 2–4 段）拼起来导出">导出指定范围…</div><div class="sq-menu-sep"></div><div data-a="pexp" title="工程 + 所有用到的图片、视频、音频打成一个 zip，换电脑或发给别人都能直接导入">导出工程包（含素材 .zip）</div><div data-a="pimp">导入工程包 (.zip)</div><div class="sq-menu-sep"></div><div data-a="exp" title="只有段落和参数，素材还指向这台电脑上的文件">只导出工程 JSON（不含素材）</div><div data-a="imp">导入工程 / 故事板 JSON</div><div data-a="expand">全部展开</div><div data-a="fold">全部折叠</div><div data-a="new">新建空工程</div>`;
      const r = e.target.getBoundingClientRect();
      m.style.left = Math.max(8, r.right - 250) + 'px'; m.style.top = (r.bottom + 4) + 'px';
      document.body.appendChild(m);
      const off = () => { m.remove(); document.removeEventListener('click', off); };
      setTimeout(() => document.addEventListener('click', off), 0);
      m.addEventListener('click', async (ev) => {
        const a = ev.target.dataset.a;
        if (a === 'film') { off(); api.exportFilm(); return; }
        if (a === 'filmr') { off(); api.exportRangeFilm(); return; }
        if (a === 'pexp') { off(); api.exportPack(); return; }
        if (a === 'pimp') { off(); api.importPack(); return; }
        if (a === 'exp') {
          const blob = new Blob([JSON.stringify(P, null, 1)], { type: 'application/json' });
          const link = document.createElement('a'); link.href = URL.createObjectURL(blob); link.download = (P.name || 'seq') + '.json'; link.click();
        } else if (a === 'imp') {
          const files = await pickFiles('.json,application/json', false);
          if (files.length) api.importJson(await files[0].text());
        } else if (a === 'expand' || a === 'fold') {
          P.segs.forEach(s => { s.collapsed = a === 'fold'; }); save(); render();
        } else if (a === 'new') {
          if (confirm('新建空工程？当前工程会被替换（建议先导出）。')) { P = defaultProject(); save(); render(); }
        }
        off();
      });
    },
    async exportPack() {
      if (packBusy) return toast('工程包正在处理，请稍等');
      packBusy = true;
      toast('正在打包工程和素材…');
      try {
        const ui = JSON.parse(JSON.stringify(P));
        const res = await apiJson('/api/seq/pack/export', { method: 'POST', body: JSON.stringify({ ui }) });
        const link = document.createElement('a');
        link.href = res.url; link.download = res.name; document.body.appendChild(link); link.click(); link.remove();
        const mb = (res.bytes / 1048576).toFixed(1);
        toast(`已导出 ${res.name}（${res.segments} 段 · ${res.files} 个素材 · ${mb} MB）` + (res.missing?.length ? `；找不到的素材没打进去：${res.missing.join('、')}` : ''));
      } catch (err) {
        toast('导出工程包失败：' + (err.message || err));
      } finally { packBusy = false; }
    },
    async importPack() {
      if (packBusy) return toast('工程包正在处理，请稍等');
      const files = await pickFiles('.zip,application/zip', false);
      if (!files.length) return;
      const nonTrivial = P.segs.length > 1 || P.segs.some(s => (s.prompt || '').trim());
      if (nonTrivial && !confirm(`用工程包「${files[0].name}」替换当前的多段工程？（当前工程可先导出）`)) return;
      packBusy = true;
      toast('正在导入工程包…');
      try {
        const fd = new FormData(); fd.append('file', files[0]);
        const resp = await fetch('/api/seq/pack/import', { method: 'POST', body: fd });
        const res = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(res.detail || `请求失败 (${resp.status})`);
        const d = res.ui || {};
        if (!Array.isArray(d.segs)) throw new Error('工程包里没有段落');
        P = Object.assign(defaultProject(), d);
        P.pub = Object.assign({ prompt: '', assets: [], open: true }, d.pub || {});
        P.segs = d.segs.map(x => newSeg(x));
        save(); render(); refreshStatus();
        toast(`已导入工程「${P.name}」：${P.segs.length} 段 · ${res.files} 个素材` + (res.missing?.length ? `；缺少：${res.missing.join('、')}` : ''));
      } catch (err) {
        toast('导入工程包失败：' + (err.message || err));
      } finally { packBusy = false; }
    },
    importJson(txt) {
      let d;
      try { d = JSON.parse(txt); } catch (e) { return toast('不是有效的 JSON'); }
      if (d && Array.isArray(d.segs)) {
        P = Object.assign(defaultProject(), d);
        P.pub = Object.assign({ prompt: '', assets: [], open: true }, d.pub || {});
        P.segs = d.segs.map(s => newSeg(s));
      }
      else {
        const shots = Array.isArray(d) ? d : (d?.shots || []);
        if (!shots.length) return toast('JSON 里没有找到段 / shots');
        P.segs = shots.map(sh => newSeg({
          prompt: String(sh.prompt || ''), seconds: Number(sh.seconds) || (sh.frames ? sh.frames / FPS : 5),
          cont: { on: !!(sh.chain || sh.first_frame === 'prev'), ctx: 22, mode: 'guide', redraw: 0.1 },
        }));
      }
      save(); render(); toast(`已导入 ${P.segs.length} 段`);
    },
    validate() {
      if (exportMode) return P.segs.some(s => s.out) ? [] : ['还没有任何一段出过片，没法导出整片'];
      const msgs = [];
      const run = P.segs.filter(s => s.run);
      if (!run.length) msgs.push('没有勾选「运行」的段');
      P.segs.forEach((s, i) => {
        if (!s.run) return;
        const n = i + 1;
        if (!(s.prompt || '').trim() && !(s.usePublic && P.pub.prompt.trim())) msgs.push(`第 ${n} 段还没写提示词`);
        const cont = contFwd(i) || contBack(i);
        if (s.type === 'i2v' && !cont && !s.first) msgs.push(`第 ${n} 段是「首帧」但没传首帧图`);
        if (s.type === 'fl2v' && !s.last && !(s.first && !cont)) msgs.push(`第 ${n} 段是「首尾帧」但首帧、尾帧都没有`);
        if (s.type === 'r2v' && !refsOf(s).length && !(s.refmods || []).length) msgs.push(`第 ${n} 段是「多参考」但没有素材`);
        if (s.audio.mode === 'lock' && !s.audio.src) msgs.push(`第 ${n} 段选了锁定音频驱动，但没选音频`);
        const bad = badTags(s);
        if (bad.length) msgs.push(`第 ${n} 段提示词里 ${bad.join('、')} 没有对应素材`);
        if (contFwd(i)) {
          const prev = P.segs[i - 1];
          if (!prev.run && !prev.out) msgs.push(`第 ${n} 段要承接第 ${i} 段，但第 ${i} 段没勾运行也没有成片`);
        }
        if (contBack(i)) {
          const nx = P.segs[i + 1];
          if (!nx.run && !nx.out) msgs.push(`第 ${n} 段要倒接第 ${n + 1} 段，但第 ${n + 1} 段没勾运行也没有成片`);
        }
      });
      return msgs;
    },
    payload(forSubmit) {
      if (window.__wsSnapshot) forSubmit = false;   // workspace snapshot, not a real submit
      P.segs.forEach(reconcileTags);
      chainPublicTrims();
      const film = exportMode;
      const segs = P.segs.map((s, i) => {
        const cont = contFwd(i);
        const bwd = contBack(i);
        const nc = bwd ? P.segs[i + 1].cont : null;
        const refs = refsOf(s).map(r => {
          const t = r.pub ? (s.pubTrim[r.a.id] || {}) : { start: r.a.start, end: r.a.end };
          return { kind: r.a.kind, path: r.a.path, size: r.a.kind === 'image' ? (r.a.size || 'match') : undefined, start: t.start, end: t.end };
        });
        let audio = { mode: s.audio.mode };
        if (s.audio.mode === 'lock') {
          const pub = P.pub.assets.find(a => a.id === s.audio.src);
          const own = s.assets.find(a => a.id === s.audio.src);
          const a = pub || own;
          const start = pub ? (s.pubTrim[pub.id]?.start || 0) : (own?.start || 0);
          audio = { mode: 'lock', path: a ? a.path : '', start };
        }
        const prompt = [s.usePublic ? P.pub.prompt.trim() : '', (s.prompt || '').trim()].filter(Boolean).join('\n');
        const ov = JSON.parse(JSON.stringify(s.ov || {}));
        if (ov.lora === 'none') ov.extra_loras = [];
        else if (Array.isArray(ov.extra_loras)) {
          ov.extra_loras = ov.extra_loras.filter(x => x.file).map(x => ({ file: x.file, strength: Number(x.strength ?? 1) }));
          if (!ov.extra_loras.length) delete ov.extra_loras;
        }
        return {
          id: s.id, type: s.type, seconds: Number(s.seconds) || 5, prompt, prompt_neg: s.neg || '',
          run: film ? false : !!s.run, continue_prev: cont, ctx: s.cont.ctx, redraw: cont && s.cont.mode === 'redraw' ? Number(s.cont.redraw) || 0.1 : 0,
          first_frame: s.first?.path || '', last_frame: s.last?.path || '', refs, audio,
          refmods: (s.refmods || []).map(r => ({ name: r.name, strength: r.strength, copies: 1 })),
          overrides: ov, upscale: s.upscaleOff ? 'off' : 'inherit',
          reroll: !film && !!(s.reroll && s.run), ui_snap: forSubmit && !film ? snapOf(s) : undefined,
          ...(bwd ? { continue_next: true, ctx_next: nc.ctx, redraw_next: nc.mode === 'redraw' ? Number(nc.redraw) || 0.1 : 0 } : {}),
        };
      });
      if (forSubmit && !film) { P.segs.forEach(s => { if (s.run) { s.lastSig = sigOf(s); s.reroll = false; } }); save(); }
      const ui = JSON.parse(JSON.stringify(P));
      ui.segs.forEach(s => { delete s.out; });
      const cl = P.pub.contLora;
      return { project_id: P.projectId, project_name: P.name, keep_tail: !!P.keepTail,
        cont_lora: cl && cl.file ? { file: cl.file, strength: Number(cl.strength ?? 0.5) } : null, seam_color: P.seamColor !== false, seam_bridge: P.seamBridge !== false, segments: segs, ui, export_film: film, export_range: film && exportRange ? exportRange : null };
    },
    /** Gallery「复用参数」: restore a 多段 run exactly, or turn an old single-mode / storyboard task into segments. */
    fromParams(p) {
      const nonTrivial = P.segs.length > 1 || P.segs.some(s => (s.prompt || '').trim());
      if (nonTrivial && !confirm('用这条记录的参数替换当前的多段工程？（当前工程可先在「工程 ▾」里导出）')) return;
      const asAsset = (raw) => {
        const path = String(raw || '').replace(/:(match|max|\d+|\d+x\d+)$/i, '');
        const low = path.toLowerCase();
        const kind = /\.(mp4|mov|mkv|webm|avi)$/.test(low) ? 'video' : (/\.(wav|mp3|m4a|flac|ogg)$/.test(low) ? 'audio' : 'image');
        const name = path.split(/[\\/]/).pop();
        return { id: uid(), kind, path, url: '/outputs/uploads/' + name, name, dur: 0, size: 'match', start: 0, end: null };
      };
      const frameOf = (raw) => raw ? asAsset(raw) : null;
      const sub = p.video_submode || 'standard';
      if (sub === 'seq' && p.seq?.ui) { P = Object.assign(defaultProject(), p.seq.ui); P.segs = p.seq.ui.segs.map(s => newSeg(s)); }
      else {
        P = defaultProject();
        if (sub === 'seq' && Array.isArray(p.seq?.segments)) {
          P.name = p.seq.project_name || P.name; P.keepTail = p.seq.keep_tail !== false;
          P.segs = p.seq.segments.map(sg => {
            const seg = newSeg({ id: sg.id || uid(), type: sg.type || 't2v', seconds: sg.seconds || 5, prompt: sg.prompt || '', neg: sg.prompt_neg || '',
              usePublic: false, cont: { on: !!sg.continue_prev, ctx: sg.ctx || 22, mode: sg.redraw > 0 ? 'redraw' : 'guide', redraw: sg.redraw || 0.1 },
              first: frameOf(sg.first_frame), last: frameOf(sg.last_frame), refmods: sg.refmods || [], ov: sg.overrides || {}, upscaleOff: sg.upscale === 'off' });
            seg.assets = (sg.refs || []).map(r => Object.assign(asAsset(r.path), { kind: r.kind, size: r.size || 'match', start: r.start || 0, end: r.end ?? null }));
            if (sg.audio?.mode === 'lock' && sg.audio.path) {
              const a = Object.assign(asAsset(sg.audio.path), { kind: 'audio', start: sg.audio.start || 0 });
              seg.assets.push(a); seg.audio = { mode: 'lock', src: a.id, start: a.start };
            } else seg.audio = { mode: sg.audio?.mode || 'generate', src: '', start: 0 };
            return seg;
          });
          p.seq.segments.forEach((sg, i) => {
            if (sg.continue_next && P.segs[i + 1]) P.segs[i + 1].cont = { on: true, dir: 'back', ctx: sg.ctx_next || 22, mode: sg.redraw_next > 0 ? 'redraw' : 'guide', redraw: sg.redraw_next || 0.1 };
          });
          P.projectId = p.seq.project_id || P.projectId;
        } else if (sub === 'shots' && Array.isArray(p.shots) && p.shots.length) {
          P.segs = p.shots.map((sh, i) => newSeg({
            prompt: String(sh.prompt || ''), seconds: Number(sh.seconds) || (sh.frames ? sh.frames / FPS : 5),
            type: sh.last_frame ? 'fl2v' : (sh.first_frame && sh.first_frame !== 'prev' ? 'i2v' : 't2v'),
            first: sh.first_frame && sh.first_frame !== 'prev' ? frameOf(sh.first_frame) : null, last: frameOf(sh.last_frame),
            cont: { on: i > 0 && (!!sh.chain || sh.first_frame === 'prev'), ctx: 22, mode: 'guide', redraw: 0.1 },
          }));
        } else {
          const seg = newSeg({ prompt: String(p.prompt || ''), seconds: Number(p.seconds) || 5, neg: String(p.prompt_neg || '') });
          if (sub === 'multiref') { seg.type = 'r2v'; seg.assets = (p.ref_items || []).map(asAsset); }
          else if (sub === 'fl2va') { seg.type = 'fl2v'; seg.first = frameOf(p.first_frame); seg.last = frameOf(p.last_frame); }
          else if (p.ref_image) { seg.type = 'i2v'; seg.first = frameOf(p.ref_image); }
          seg.refmods = (p.refmods || []).map(r => (typeof r === 'object' ? { name: r.name, strength: r.strength ?? 1 } : { name: String(r), strength: 1 }));
          P.segs = [seg];
        }
        toast('已把这条记录转成多段工程');
      }
      save(); render(); refreshStatus();
    },
    summaryPrompt() { return P.segs.map(s => (s.prompt || '').trim()).filter(Boolean).join(' / '); },
    totalSeconds,
  };
  load();
  window.SeqUI = api;
})();
