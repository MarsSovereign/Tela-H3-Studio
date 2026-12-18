# Tela WebUI

**An open, easy-to-use web UI for [tela](https://github.com/sfumato-ai/tela), built for creators working on home GPUs.**
Generate AI video with audio, images, and upscales locally: no node graphs to wire, just fill in the settings and render. It follows tela upstream closely and keeps adding features and optimizations.

[![tela 0.5.24](https://img.shields.io/badge/tela-0.5.24-10B981)](https://github.com/sfumato-ai/tela/releases)
[![Models](https://img.shields.io/badge/models-MiniMax--H3%20·%20Ideogram%204.6%20·%20RelayVSR%20·%20SeedVR2-2563EB)](#supported-models)
[![Language](https://img.shields.io/badge/UI-EN%20|%20简体%20|%20繁體-blue)](#language-support--多语言支持)
[![Stars](https://img.shields.io/github/stars/MarsSovereign/Tela-WebUI?style=social)](https://github.com/MarsSovereign/Tela-WebUI)

**English** | [简体中文](./README.zh-CN.md) | [Fork features & license](./FORK.en.md) | [Changelog](./CHANGELOG.md)

![Tela WebUI main interface: multi-segment long video](./docs/screenshots/tela-webui-main-en.png)

## Supported Models

Every model tela currently supports works here:

| What | Models |
|---|---|
| Video + synced audio: text, first frame, first/last frame, multi-reference avatars | MiniMax-H3 (Ref2VA / FL2VA), FastH3 Omni, pi-H3, plus community merges and LoRAs |
| Person swap and video editing | Viggle Remake |
| Image generation, editing, multi-ref outfit swaps, typography | Ideogram 4.6 dev, MiniMax-H3-Image |
| Video / image upscaling | RelayVSR (×2 / ×4), SeedVR2 |

## What Tela WebUI adds

Everything below was built in this fork and does not exist in upstream Tela Studio. Full list: [FORK.en.md](./FORK.en.md) · history: [CHANGELOG.md](./CHANGELOG.md).

### Multi-segment long videos
*Pro mode → Video → Multi-segment.* Build a long video out of short H3 segments, each one picking up exactly where the last one stopped.

- **Any number of segments** in one project. Each segment chooses its own type (text-to-video, first frame, first/last frame, multi-reference), length, prompt, seed and LoRAs (no limit), or simply inherits the shared settings.
- **Picture + audio continuation**: the next segment locks the last frames *and* the last stretch of audio of the previous one, so motion, voice and music carry across the seam instead of restarting.
- **Three seam directions**: continue forward (↓), **prepend** (↑, a new segment whose ending is locked to the start of the next one, for adding shots in front), or hard cut. Pointing both seams at one segment makes it a **bridge** that starts from the previous segment and lands on the next.
- **Takes and a main line**: roll a segment as often as you like. Every take keeps its number, records which takes of its neighbours it continues from, and warns when that source changed or was deleted. Only the segments that depend on a change re-render; switching back to an older take reuses everything already made from it.
- **In / out points**: when a segment's ending falls apart, press "End back 17 frames" or set the out point at the playhead instead of re-rolling it; the film uses only the good part and the next segment continues from the new out point. The original clip is always kept. You can also export just some of the segments. [How to use it](./docs/guide/multiseg-in-out.md)
- **Clean seams**: *seam colour matching* aligns a whole continuation chain to its first segment (no drift towards brighter, more saturated shots), and *seam interpolation* redraws the frames around each seam with RIFE.
- **Per-segment AI prompt writing** that knows the segment type and its media, `@` tags for segment and shared media, public prompt/media shared by every segment.
- **One-click full export** (join, colour-match, interpolate) and **project packages** that carry the whole project with its media to another machine.

### Live sampling preview
A floating window shows the frames while tela samples (read from tela's own HUD preview), with a thumbnail per step to look back, VRAM and seconds per step, and a **Cancel** button. It is draggable and resizable and follows the task's aspect ratio. The official TAEH3 decoder is used when installed; otherwise the preview falls back to linear, so tela never stalls trying to download it.

### Upscale with a before/after view
The upscale stage switches between **Result**, **Side by side** and **Drag curtain**, with source and upscaled video playing in sync. Dragging a finished video from the gallery into the upscaler hands over the real file (not its thumbnail).

### Prompt helpers
- **Dialogue helper**: "+ Dialogue" inserts an H3 dialogue line `(S1) says: <d>[Chinese] …</d>` at the cursor; the next click switches speaker. Lines are colour-marked per speaker right inside the prompt box.
- **`@` media references** that also work with the full-width `＠` of Chinese input methods and inside the expanded editor.
- **Claude Code as the prompt LLM**: no API key needed (any OpenAI-compatible endpoint still works).

### Ideogram 4.6
Ideogram checkpoints are detected and listed as their own group, default to 2 MP, use the right text encoder (Qwen3-VL 8B, passed explicitly), support `--snapback` for edits, and get **Magic Prompt** expansion with the configured LLM, following the ComfyUI Ideogram node flow.

### LoRAs and sampling
- **Unlimited LoRA stacking**, also in Beginner mode; **searchable LoRA lists** that show full file names.
- **N-step distilled LoRAs recognised by name**: turbo, DMAD, TaoMate, FastH3 VSA and similar LoRAs (`…_4step`, `…-3Step`, `…_4-steps`) get that step count, euler and CFG 1 automatically.
- **Pika 6-step scheduler** preset (lcm, CFG 1, official sigmas).

### Your settings, exactly as typed
- **No guard rails overriding you**: conflicts are shown as hints, nothing is blocked or "corrected".
- **Recipes store every field** of the Pro video page and restore them exactly.
- **The workspace survives reloads**: every input and dropdown on every task page comes back after a refresh or restart.

### Easier media input
Drag and drop, **Ctrl+V** to paste an image or file into the upload box under the mouse (multi-segment frame slots too), or drag a result from the gallery straight into any upload box.

### tela 0.5.22 support
fp16 video VAE decode (lossless), `text=w4a16` (4-bit text encoder compressed from the INT8 one at load time), the TAEH3 preview decoder; older tela falls back automatically. Models can also live in a ComfyUI folder outside the default location or flat in one extra folder, and the VRAM policy has a "full" tier.

## Also included (from Tela Studio)

This fork keeps the solid base it was built on, thanks to Shawll (panxxpan) and the Tela Studio contributors:
Beginner / Pro workspaces; H3 video (text, image, multi-reference up to 9 images + video + audio, first/last frame, storyboard shots, inpaint, extend, lossless dub); character swap with Ref2VA or Viggle Remake and a side-by-side / curtain compare; H3-Image and 4–16 MP stills; RelayVSR / SeedVR2 upscaling; the model manager with one-click downloads and read-only reuse of ComfyUI models; multi-GPU `--device` selection; block-streamed VRAM budgets for 6–32 GB cards, `--ram-budget` / `--spill-dir`; a visual `--knots` sigmas editor and ComfyUI JSON parameter import; gallery with starring and parameter reuse; auto-shutdown and completion notifications.

> Independently maintained fork of [Tela Studio](https://github.com/panxxpan/Tela-H3-Studio) v0.5.1; thanks to the original author Shawll (panxxpan). Our own additions are unrestricted (Unlicense); upstream-derived code stays under the upstream license, see [FORK.en.md](./FORK.en.md). This repository contains only the interface layer; the `tela` engine and model weights are installed separately (see Installation). Unofficial project, not affiliated with Sfumato AI.

## Language Support / 多语言支持

**English, 简体中文, and 繁體中文** are built into both **Beginner** and **Pro** workspaces across **Character Swap, Video Generation, and High-Resolution Images**.

- Click **简体**, **繁體**, or **EN** in the top bar to switch instantly without restarting.
- Your preference is stored in the browser (`tela.ui.language`) and restored automatically on future visits.
- Switching languages affects presentation only — model identifiers, user prompts, CLI flags, and generation payloads stay 100% identical.
- See the [localization guide](./docs/I18N.md) for the i18n architecture, `tools/audit_i18n.py` maintenance workflow, and adding new languages.

## Requirements

- **OS & GPU**: Windows 10 or 11 with an NVIDIA GPU (6 GB VRAM minimum). Prebuilt `tela` binaries target `sm_86`, `sm_89`, and `sm_120` (RTX 30, 40, and 50 series). Multi-GPU systems (e.g., RTX 40 + RTX 50) are supported via the built-in `--device` selector.
- **Driver**: NVIDIA driver supporting CUDA 12.8+ (`572+` recommended on Windows).
- **Disk Space**: 40 GB+ free space for models (4-bit Qwen3-VL & Viggle INT4 cut footprint roughly in half; existing ComfyUI models can be reused read-only via zero-space discovery in **Settings** / **Models**).
- **System Memory**: On machines with 32 GB RAM or less, set a 45–65 GB Windows page file on SSD. The UI reads the real available commit memory and VRAM for live OOM protection.
- **Python**: Python 3.9+ (portable Python 3.12 is downloaded automatically on first launch if missing).
- **Tela Engine**: Download `tela-windows-x86_64-cu134.zip` (CUDA 13+ drivers) or `tela-windows-x86_64-cu128.zip` from [tela Releases](https://github.com/sfumato-ai/tela/releases) (or build upstream `main` for native **RelayVSR** / **SeedVR2** upscaling) and extract it. Best compatible with **tela v0.5.24** (backward compatible with `v0.5.1+` via automatic L0 version gating).

## Installation

1. On [this repository](https://github.com/MarsSovereign/Tela-WebUI), click **Code → Download ZIP** and extract it.
2. Copy `studio/`, `run_tela.py`, and `启动Tela创作中台.bat` into your extracted `tela` folder alongside `bin`:

   ```text
   D:\Tela\
   ├── bin\tela.exe           from the official tela release
   ├── assets\                from the official tela release
   ├── presets\               from the official tela release
   ├── studio\                from this repository
   ├── run_tela.py            from this repository
   └── 启动Tela创作中台.bat    from this repository
   ```

3. Double-click `启动Tela创作中台.bat`. Keep the background console window open while using the workbench.
4. Click **Models** (模型管家) in the top bar:
   - **Multi-GPU users**: Pick your preferred GPU from **Active GPU Device (`--device`)** first so precision recommendations (e.g., `NVFP4` on RTX 50 series vs. `INT4` on RTX 30/40 series) match that card.
   - **Existing ComfyUI users**: Point to your ComfyUI models folder and click **Link / Scan** to reuse MiniMax-H3 weights with zero extra disk usage.
   - **Fresh setup**: Pick a model directory, select the features you want, and click **Download Bundle** to automatically set up CUDA 12 runtime libraries, FFmpeg, and model weights.

## Acknowledgments

- **Shawll ([panxxpan](https://github.com/panxxpan))** created [Tela Studio](https://github.com/panxxpan/Tela-H3-Studio); its UI skeleton, task queue, model scanning and parameter panels are the base of this project.
- **[Sfumato AI](https://github.com/sfumato-ai)** built and open-sourced the [tela](https://github.com/sfumato-ai/tela) engine.

<details>
<summary>Tela Studio contributors (upstream, up to v0.5.1)</summary>

- **[@98jinshanshan](https://github.com/98jinshanshan)** — Contributed Model Manager calibration/scan separation and per-mode Model Readiness status strips integrated in `v0.4.12` ([PR #31](https://github.com/panxxpan/Tela-H3-Studio/pull/31), [PR #32](https://github.com/panxxpan/Tela-H3-Studio/pull/32)).
- **[@wangqianreally](https://github.com/wangqianreally)** — Contributed the Swap Onion Skin overlay comparison mode and trilingual translations integrated in `v0.4.12` ([PR #33](https://github.com/panxxpan/Tela-H3-Studio/pull/33)).
- **[@jerryYuX](https://github.com/jerryYuX)** — Proposed configurable multi-directory extra model roots (`extra_model_dirs`) landed in `v0.4.12` ([Issue #34](https://github.com/panxxpan/Tela-H3-Studio/issues/34)).
- **[@chenfanjey](https://github.com/chenfanjey)** — Reported duplicate upload/output storage growth, leading to SHA-256 upload deduplication & cleanup landed in `v0.4.12` ([Issue #30](https://github.com/panxxpan/Tela-H3-Studio/issues/30)).
- **WeChat Community Workbench Contributor** — Shared community workbench enhancements & UX ideas adapted in `v0.4.12` (real-time hardware monitor HUD, log auto-collapse, Swap Watch-Prompt, hard-cut detection, H3 prompt reference guide, Reinhard color transfer).
- **[@pokedo0](https://github.com/pokedo0)** — Contributed `21:9` ultrawide aspect ratio support landed in `v0.4.11` ([PR #28](https://github.com/panxxpan/Tela-H3-Studio/pull/28)).
- **[@jovanyGao](https://github.com/jovanyGao)** — Reported Windows GBK/UTF-8 prompt encoding errors resolved in `v0.4.11` ([Issue #27](https://github.com/panxxpan/Tela-H3-Studio/issues/27)).
- **[@MarsSovereign](https://github.com/MarsSovereign)** — Contributed UX feedback driving scheduler presets, persistent expert mode, custom recipe fidelity, and mode hints in `v0.4.11` ([Issue #26](https://github.com/panxxpan/Tela-H3-Studio/issues/26)).
- **[@Ning-987](https://github.com/Ning-987)** — Requested unlimited single-task multi-LoRA stacking landed in `v0.4.11` ([Issue #23](https://github.com/panxxpan/Tela-H3-Studio/issues/23)).
- **[@yishiqwq](https://github.com/yishiqwq)** — Contributed detailed diagnostics, root-cause writeups, and test criteria for multi-GPU `CUDA_DEVICE_ORDER=PCI_BUS_ID` ordering, pip official PyPI fallback on HTTP 403, and vertical aspect auto-detection & gallery layout fixed in `v0.4.5` ([Issues #18](https://github.com/panxxpan/Tela-H3-Studio/issues/18), [#19](https://github.com/panxxpan/Tela-H3-Studio/issues/19), [#20](https://github.com/panxxpan/Tela-H3-Studio/issues/20)), and proposed integrating the official MiniMax-H3 prompt-writing skill in `v0.4.11` ([Issue #25](https://github.com/panxxpan/Tela-H3-Studio/issues/25)).
- **[@vstone2024](https://github.com/vstone2024)** — Proposed drag-and-drop reference image reordering to keep `<Picture N>` indices intact ([Issue #22](https://github.com/panxxpan/Tela-H3-Studio/issues/22)).
- **[@madisonTc](https://github.com/madisonTc)** — Reported `hf-mirror.com` download failures and logs, leading to direct HuggingFace fallback and clearer SSL/proxy guidance ([Issue #21](https://github.com/panxxpan/Tela-H3-Studio/issues/21)).
- **[@dj1394](https://github.com/dj1394)** — Requested highlighting and auto-expanding required bundle models in Model Manager for local weight reuse ([Issue #14](https://github.com/panxxpan/Tela-H3-Studio/issues/14)).
- **[@eokoo](https://github.com/eokoo)** — Reported the global drag-and-drop browser navigation bug fixed in `v0.4.1` ([Issue #12](https://github.com/panxxpan/Tela-H3-Studio/issues/12)) and the ComfyUI `loras/` root hardlink duplication bug fixed in `v0.4.5` ([Issue #16](https://github.com/panxxpan/Tela-H3-Studio/issues/16)).
- **[@BIGWOO](https://github.com/BIGWOO)** — Contributed Traditional Chinese (`繁體中文`) localization support ([PR #11](https://github.com/panxxpan/Tela-H3-Studio/pull/11)).
- **爱鼓捣的大白（微信一群）** — Contributed real-world stability and UX improvements adopted in `v0.3.5` and `v0.3.7`: `run_tela.py` ComfyUI `python_embeded` (`._pth`) fix, SSE log auto-reconnect & smart scrolling, elapsed timer, `is_accel_lora` & `runtime_mixed` guards, empty-description swap prompt hardening, horizontal Pro pipeline rail, `@` reference autocomplete, Lightbox preview, and per-tab gallery filtering.
- **[@xiyunyun](https://github.com/xiyunyun)** — Fixed Windows `ffprobe` / `tela` path issues with non-ASCII / Chinese uploaded filenames ([PR #3](https://github.com/panxxpan/Tela-H3-Studio/pull/3)).
- **[@aigc-unclejoel](https://github.com/aigc-unclejoel)** — Contributed the full Simplified Chinese / English bilingual UI, automated localization tests, and `tools/audit_i18n.py` ([PR #2](https://github.com/panxxpan/Tela-H3-Studio/pull/2)).
- **[@jammyjaccy](https://github.com/jammyjaccy)** — Proposed and detailed the multi-GPU device selection (`--device`) and `CUDA_VISIBLE_DEVICES` workflow ([Issue #1](https://github.com/panxxpan/Tela-H3-Studio/issues/1)).
- **[sfumato-ai/tela](https://github.com/sfumato-ai/tela)** — Built the upstream native C++/CUDA inference engine powering MiniMax-H3 and Viggle Remake.

</details>

## License

- **Code added in this fork** (listed in [FORK.en.md](./FORK.en.md#license)): [Unlicense](./UNLICENSE-FORK.txt). No restrictions at all.
- **Code from upstream Tela Studio v0.5.1**: [Source-Available Community License v1.0](./LICENSE). Free for personal, non-commercial use; organizations at or above USD 1 million in annual revenue or cumulative funding need a commercial license from the upstream author; redistributions must keep the license and document modifications.
