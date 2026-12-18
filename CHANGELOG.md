# Changelog

[简体中文](./CHANGELOG.zh-CN.md) | **English**

Changes made in **Tela WebUI** (this fork). Versions are dated; each one is tagged `webui-YYYY.MM.DD` on [Releases](https://github.com/MarsSovereign/Tela-WebUI/releases).
The history of upstream Tela Studio up to v0.5.1, which this fork is built on, is kept in [docs/upstream/CHANGELOG.md](./docs/upstream/CHANGELOG.md).

---

## 2026.12.18

### Changed
- **tela 0.5.24**: best compatible version (Mie-Tela runtime updated too). Its fix for the latent upscaler keeping the 多段 continuation lock (tela#349) was verified (45.96 dB on the locked frames), but tela still refuses the overlap audio lock together with the latent upscaler, so continued segments keep rendering directly at the final size for now; requested upstream ([sfumato-ai/tela#460](https://github.com/sfumato-ai/tela/issues/460)).

### New
- **LiteCa step cache** (tela 0.5.24): pick `liteca` in the step-cache list; about 1.7× faster on deterministic samplers (euler and the like) with 10+ steps; tela skips it by itself on lcm and other stochastic samplers.
- **Spectral `speed`** (tela 0.5.24): a third Spectral setting that also shrinks reference pictures and videos on the coarse steps, about 7–10% faster than `on` when there are references.
- **NVENC video output** (tela 0.5.24): Settings → output video encoding: libx264 (default), auto (graphics card when it has NVENC) or h264_nvenc; finishes the clip faster with near-identical quality.
- **Ideogram inpaint / img2img** (tela 0.5.24): with an Ideogram checkpoint, the image page's Inpaint mode now repaints only the masked area natively (outside pixels unchanged, picture keeps its size); without a mask it is img2img at the chosen denoise. Older tela still falls back to reference editing.
- **Export compare**: the upscale and character-swap stages have an "Export compare" button that saves source and result side by side as one MP4 (PNG for pictures); Shift+click stacks them top / bottom. The source is scaled to the result's size, and the result's sound is used (else the source's). Idea from [tela-workspace](https://github.com/mangfufu/tela-workspace).
- **NVENC preset**: Settings → graphics card encoding preset p1 (fastest) … p7 (best), p4 by default; used only with h264_nvenc.
- **RefVSR 2K upscale** (tela 0.5.24): a new "RefVSR 2K" engine on the upscale page runs TaoMate-RefVSR, an H3 render that takes a video to 2× (about 2K) guided by a prompt and an optional reference picture. You pick any H3 base yourself (community bases often don't say ref2va in the name, or are hybrids). The adapter LoRA and upsampler are in the Model Manager.

### Fixed
- **Character swap "AI watch" on landscape videos**: the 4-column contact sheet used an odd cell height (189 px) that could make ffmpeg fail; cells are now 352×198. The filter graph is also passed in a file, so videos with many shots no longer hit Windows' 8191-character command-line limit (works with old ffmpeg and with ffmpeg 7.1+/9).
- The Spectral hint now says it cannot be used with latent upscale, inpainting, windowing or continued 多段 segments.

## 2026.12.17

### Changed
- **Our own name and version in the app**: the page title, top-left label, launcher window, notifications and update dialog say Tela WebUI, and the version shown is this release's date (2026.12.17) instead of upstream's v0.5.1.
- **Check for updates looks at this repo**: it reports the latest Tela WebUI release and links to its page; to update, run `git pull` (git installs) or download the new release over the old one. It no longer points at upstream Studio's releases.

### New
- **多段 in / out points**: under each version's player, set the in or out point at the playhead, or press "End back 17 frames" when the ending goes wrong. The film uses only that part, and the next segment continues from the new out point on the next run (only it re-renders). The original clip is never touched: Clear brings the whole version back and the next segment returns to its earlier version from cache. Ends locked to a neighbour's frames cannot be cut.
- **多段 export a range**: Project ▾ → Export a range… joins only, say, segments 2–4. Guide: [docs/guide/multiseg-in-out.md](./docs/guide/multiseg-in-out.md).
- **Ideogram edit in a box** (image page, Pro mode): draw a box on your picture; only that part (with some room around it) goes to Ideogram 4.6, then it is pasted back with a soft edge and matched tone. Nothing outside the box changes, and the result keeps your picture's full size.
- **Ideogram layout boxes** (new pictures): draw boxes on an empty frame and say what goes in each, or which words to write; they become placement sentences after your prompt.
- **Ideogram rotate / outpaint** (image page, Pro mode): drag handles right on the picture to crop, turn it and add space on any side; Ideogram 4.6 paints the new area with AusBoss's Outpaint LoRA (in the Model Manager), then the original is put back over the kept part with a soft edge and the new area is tone-matched.
- **tela 0.5.23**: recommended version; Mie-Tela runtime updated too. Fixes the Windows VRAM floor (≈13.8 GB cap on 16 GB cards) and LoRAs with full-width AdaLN keys on curve-form checkpoints.
- **RIFE frame interpolation** on the upscale page (24 → 48 / 60 fps), results in the gallery with the before/after view.
- **LoRA on/off switches** for main, secondary and every extra LoRA; switched-off LoRAs stay in the params.
- **Reuse params, two ways**: settings only (media, prompt and multi-segment project untouched) or everything.
- **`--spectral`** speed-up option (tela 0.5.23).
- **Character swap background reference**: a "background" extra image becomes an environment-only reference in the AI prompt.
- 多段: the custom output name is used for segment clips.
- 多段: an extra LoRA for continued segments only (shared settings), e.g. H3 Anti-Burn at 0.5.
- 多段 works with the pi-H3 DWD adapter (verified: continuation, seam colour matching, seam interpolation, full export). The DWD/windowing hint no longer suggests DWD is single-shot only.

### Fixed
- Seam interpolation converts with the clip's colour matrix (BT.709 since tela 0.5.23), so redrawn frames no longer shift colour.
- 多段 re-encodes (continuation canvas, trims, seam colour matching, joins, seam interpolation, frame interpolation) keep the source's colour tags; before, the full film and the canvas handed to tela came out untagged.
- Pro card titles no longer squeeze into a vertical strip; the 多段 canvas header shows only the size.
- The tela version hint no longer says "recommended 0.5.8".

## 2026.12.16.2

> **Note for existing recipes:** with the latent upscaler on, the canvas now means the *final output* size (it used to be the stage-1 size). A recipe saved before this release renders at half the size you expect; set the canvas to the output size you want.

### Changed
- **Latent two-stage upscale works like ComfyUI SelfLift**: the canvas is the final output size; set the small-image ratio (stage 1 renders at canvas × ratio) and, for split, the hires steps (S1 = total − hires). The separate S1, split-sigma, scale and output W×H fields are gone. Multi-segment continued segments, which skip the latent stage (tela#349), now render directly at the canvas size.
- Mode labels: split (SelfLift-like) / upscale+refine (upscale, then refine with the same model) / upscale_only (upscale only, no resampling), each with a one-line explanation. 3D-Conv / LMS are labelled "latent upscale models" (they only upscale). The refine-steps hint now says plainly that tela derives the steps from stage-1 steps × denoise.
- A different model for the refine pass, same-size refine and a separate refine step count are requested upstream ([sfumato-ai/tela#427](https://github.com/sfumato-ai/tela/issues/427)) and will follow once tela supports them natively.

### Docs
- README (English and Chinese) now describes Tela WebUI's own features in full; upstream features are summarised with credit. This changelog lists only Tela WebUI's changes; the upstream history moved to `docs/upstream/`.

## 2026.12.16

### New
- **Live sampling preview window**: live frames from tela's HUD preview, a thumbnail per step, VRAM and seconds per step, draggable and resizable, follows the task's aspect ratio, with a "Cancel current task" button. The log panel stays collapsed while a task runs and opens by itself on errors.
- **Upscale before/after view**: Result / Side by side / Drag curtain on the upscale stage, source and upscaled videos playing in sync.
- **Dialogue helper**: "+ Dialogue" inserts `(S1) says: <d>[Chinese] …</d>` and alternates speakers; each speaker's lines are colour-marked inside the prompt box (video prompts, expanded editor, every multi-segment prompt).
- **Ctrl+V paste**: paste an image or file into the upload box under the mouse, including multi-segment frame slots, segment media and shared media.
- **Drag from the gallery**: drop a finished result straight into an upload box; the real file is used, never its thumbnail.
- **N-step distilled LoRAs** (turbo, DMAD, TaoMate, FastH3 VSA …) are recognised by file name and get their step count, euler and CFG 1.

### Fixed
- `lightx2v_turbo_4step` was run with 8 steps; it now uses 4.
- Upscaling a gallery video sometimes sent the 360 px thumbnail and produced a single image.
- Upscale-only jobs opened the sampling preview.
- Without a TAEH3 decoder tela tried to download it from HuggingFace (stalls without a proxy); the preview now falls back to linear.
- `@` media references: the full-width `＠` works, the list opens after the input method commits, it no longer closes when moving to the expanded editor, and it sits above that editor.
- Deleting a multi-segment take now removes it from the gallery immediately.
- Multi-segment page fully translated to English and Traditional Chinese.

### Project
- Renamed to **Tela WebUI** (github.com/MarsSovereign/Tela-WebUI); new README in English and Chinese, English FORK.en.md, clean screenshots, first release.

## 2026.12.15

### New
- **Independent fork** of Tela Studio v0.5.1; upstream Studio updates are no longer pulled or checked.
- **tela 0.5.22 support**: fp16 video VAE decode (lossless), `text=w4a16` (INT8 text encoder compressed to 4 bits at load time); both fall back on older tela.
- **Multi-segment: prepend (↑)**: a new segment whose ending is locked to the start of the next segment, for adding shots in front.
- **Multi-segment: bridge segments**: each seam has a direction (continue ↓ / prepend ↑ / hard cut); a segment both seams point to bridges its neighbours. "Insert bridge" on any seam; AI prompt writing for a bridge only describes the motion between the two states.
- **Multi-segment: take management**: takes keep their number for life; delete a take (and optionally everything continuing from it); every take shows which takes it continues from and warns when that source changed or was deleted.
- **Pika 6-step scheduler** preset: lcm, CFG 1, official sigmas.

### Fixed
- Ideogram lists only the Qwen3-VL 8B text encoder and passes it to tela explicitly, so H3's 32B encoder is never used by mistake.
- Upstream v0.5.1's LoRA dropdown styling no longer overrides this fork's LoRA rows and strength boxes.

## 2026.12.14 and earlier

### New
- **Multi-segment long videos**: any number of segments with picture + audio continuation, takes and main line with re-rendering of only the affected segments, seam colour matching, RIFE seam interpolation, per-segment AI prompt writing, shared prompt and media, one-click full export, project packages, live progress.
- **Ideogram 4.6**: own model scan and command, its own group in the image model list, 2 MP default, `--snapback` for edits, **Magic Prompt** with the configured LLM.
- **Claude Code as the prompt LLM** (no API key).
- **Settings as typed**: all checks are advisory only; recipes store every Pro video field; every input on every page survives a reload.
- **LoRAs**: searchable lists with full file names, unlimited extra LoRAs in Beginner mode too.
- **Model folders**: own models folder plus flat extra folders, ComfyUI outside the default location; "full" VRAM policy.

### Fixed
- LoRA strength boxes no longer swallow the decimal point, and a box being typed in is never overwritten.
- Multi-segment lengths follow tela's 17k+5 frame rule; audio-lock windows computed per seam.
