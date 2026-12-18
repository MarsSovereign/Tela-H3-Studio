# Tela WebUI (Mars's fork of Tela Studio)

**English** | [简体中文](./FORK.md)

**An open, easy-to-use web UI for tela, built for creators working on home hardware.**

The engine underneath is [sfumato-ai/tela](https://github.com/sfumato-ai/tela). This project follows tela upstream closely and keeps adding features and optimizations; it currently targets **tela 0.5.22**.

This repository is built on [panxxpan/Tela-H3-Studio](https://github.com/panxxpan/Tela-H3-Studio) **v0.5.1** and has been maintained independently since then. Newer upstream Studio releases (v0.5.2 and later) are not merged. Studio's built-in "check for updates" is turned off, so it never pulls upstream versions or overwrites local code.

## Thanks

Thanks to **Shawll ([panxxpan](https://github.com/panxxpan))** for creating Tela Studio. The UI skeleton, task queue, model scanning and parameter panels of this fork all come from that work; this fork would not exist without it.
Thanks also to [Sfumato AI](https://github.com/sfumato-ai) for open-sourcing the tela engine.
The image page's Rotate / Outpaint follows **[AusBoss](https://github.com/ausboss)**'s Ideogram 4.6 outpaint workflow and drag-handle editor ([ausboss-nodes](https://github.com/ausboss/ComfyUI-AusBoss), MIT) and uses his [Outpaint LoRA](https://civitai.com/models/3083965); Edit in a box and Layout boxes follow his workflows and Layout Boxes node too. The editors here are our own, smaller rewrites.

## License

In the open-source spirit, **our own additions carry no restrictions at all**: new code is released under the [Unlicense](./UNLICENSE-FORK.txt). Anyone may take, modify, redistribute or sell it, with no attribution and no need to tell us.

The upstream v0.5.1 code, however, remains under the upstream license (Source-Available Community License v1.0, see [LICENSE](./LICENSE)): personal and non-commercial use, modification and distribution are free; organizations with US$1M or more in annual revenue or funding need separate permission from the upstream author for commercial use. Those terms are set upstream and we cannot lift them. So:

| Part | License |
|---|---|
| Files we added (see "New files" below) | Unlicense: no restrictions |
| The rest, based on upstream v0.5.1 | Upstream LICENSE v1.0 |

Upstream license files and copyright notices are kept as they are. Every change we made to an upstream file is marked with a `Local` comment in the code (`# Local` / `// Local` / `<!-- Local -->`).

**New files (all written by us, released under the Unlicense):**

- `studio/segments.py`, `studio/seq_bridge.py`: multi-segment video backend
- `studio/seq_interp.py`: whole-clip RIFE frame interpolation
- `studio/static/outpaint-editor.js`: drag-handle editor for Ideogram rotate / outpaint
- `studio/static/box-editor.js`: box editor for Ideogram edit in a box / layout boxes
- `studio/local_ext.py`, `studio/routes/local_routes.py`: this fork's backend extensions
- `studio/claude_code.py`: prompt writing through Claude Code
- `studio/static/mars-local.js`, `mars-local.css`, `segments.js`, `segments.css`: frontend extensions
- `tests/test_multi_segment.py`, `tests/test_ideogram_text_encoder.py`

## Features added in this fork

### Multi-segment video (Pro mode → Video → Multi-segment)
- Line up any number of segments in one project. Each segment can be text-to-video, first frame, first/last frame or multi-reference, with its own length, prompt, LoRAs (no limit), and seed.
- **Continuation across segments**: the next segment locks the last frames and audio of the previous one and continues from there, so seams stay coherent.
- **Prepend (+ add a segment before)**: the new segment's ending is locked to the start of the following segment, for adding shots in front.
- **Bridge segments**: insert a segment between two others; its start continues the previous segment and its end leads into the next.
- **Takes and main line**: roll each segment as many times as you like and switch the main take at any time. Only the affected downstream segments re-render; switching back to an older take reuses the downstream takes made from it.
- **Take lineage**: every take shows which takes of the neighbouring segments it continues from. You are told to re-render when a source take is deleted or the main line changes. Deleting a take can cascade to its descendants or keep them.
- **Extra LoRA for continued segments**: the shared settings can name a LoRA that only continued segments get (not the first segment or hard cuts), e.g. the H3 Anti-Burn LoRA against the "burn" that builds up over a long chain; start at 0.5.
- **In / out points**: each version can get an in / out point, or "End back 17 frames"; the film uses only that part and the next segment continues from the new out point; the original stays and Clear restores it. [Guide](./docs/guide/multiseg-in-out.md)
- **Export a range**: Project ▾ → Export a range… joins only some segments.
- **Seam colour matching**: all segments in one continuation chain are colour-matched to the first one.
- **Seam frame interpolation**: RIFE redraws the frames around each continuation seam for a smoother transition.
- **Output**: normally only the ticked segments render; "Export full video" joins every segment, colour-matches and interpolates the seams into one file.
- **Project package**: export a whole multi-segment project (media included) as one archive and import it on another machine.
- **Live progress**: shows which segment and which step is running.

### Images
- **Ideogram 4.6**: Ideogram checkpoints are detected automatically, 2 MP by default; the text encoder is fixed to Qwen3-VL 8B (only 8B is listed); reference-image editing supports snapback; from tela 0.5.24 Inpaint is native (outside the mask stays untouched), and without a mask it is img2img.
- **Magic Prompt**: follows the ComfyUI Ideogram node flow and expands prompts with the LLM configured in Studio (text-to-image and editing).

### Sampling and LoRAs
- **Pika 6-step scheduler**: lcm, CFG 1 and the official sigmas in one click.
- **Latent two-stage upscale, ComfyUI SelfLift style**: the canvas resolution is the final output. You set only the "small-image ratio" (small = canvas × ratio) and, in split mode, the "hires steps" (the last steps of the total run on the large image), instead of separate stage-1/stage-2 steps, a scale and an output size. The modes are labelled split (SelfLift-like) / upscale+refine (upscale, then refine with the same model) / upscale_only (upscale only, no resampling), each with a one-line explanation; the old "different model / same model" labels were wrong, since no mode swaps the base model. 3D-Conv and LMS only upscale and never sample, so they are now called "latent upscale models". A different model for the refine pass, same-size refine and a separate refine step count are requested upstream (sfumato-ai/tela#427).
- **Any number of stacked LoRAs, in Beginner mode too**.
- **Searchable LoRA dropdowns**: a search box inside the open list, multi-keyword; the list is wide enough to show full file names.
- **More N-step distilled LoRAs recognised**: turbo, DMAD, TaoMate, FastH3 VSA and similar LoRAs whose file name carries a step count ("4step", "3Step", "4-steps") get that step count automatically, with the euler sampler and CFG 1 (`lightx2v_turbo_4step` used to be forced to 8 steps). Training-step tags such as `step600` are not mistaken for sampling steps.

### tela 0.5.22 support (done in this fork)
- **fp16 video VAE decode**: native lossless decoding. Needs tela 0.5.22 and `minimax_h3_video_vae_fp16.safetensors`; falls back to int8 on older tela.
- **w4a16 text encoder**: compresses the existing INT8 encoder to 4 bits at load time to save VRAM, with no extra W4A8 download.

### Live sampling preview (inspired by ComfyUI KJNodes' Model Preview Override)
- While rendering, a floating window in the lower-right corner shows the sampling frames live (tela's TAEH3 preview). It can be dragged and resized, and follows the task's aspect ratio (landscape and portrait remember their own widths).
- Every step leaves a thumbnail you can click to look back; VRAM and per-step time are shown below.
- A "Cancel current task" button at the bottom (click twice to confirm) stops a render that went wrong.
- With the window there, the log panel stays collapsed during a task; it opens by itself on errors, but not on a manual cancel.
- The preview decoder is the official `taeh3_decoder_int8.safetensors` in tela's `models/vae_approx/` (tela does not accept kijai's 2D taeh3 from ComfyUI).
- Without a TAEH3 that tela accepts, the preview falls back to linear, so tela never tries its HuggingFace download (which stalls on networks without a proxy).

### Other
- **RIFE frame interpolation**: pick "RIFE frame interpolation" as the engine on the upscale page to turn a 24 fps clip into 48 or 60 fps (ComfyUI's comfyui-frame-interpolation RIFE 4.26, converted with the clip's own colour matrix, original frames untouched). Results go to the gallery like upscales, with the before/after view.
- **LoRA on/off switches**: main and secondary LoRA switches sit next to their labels, each extra LoRA row starts with one. Off keeps the choice but skips the LoRA for this render; reloads, reused params and recipes keep the switch state.
- **Two ways to reuse params**: on the video page, hover "Reuse params" and pick "Reuse settings only" (model, LoRA, sampling, canvas; media, prompt and multi-segment project stay) or "Reuse everything".
- **Spectral speed-up**: the sampling settings can turn on tela's `--spectral` (coarse-to-fine, about 1.1–1.2× faster; tela 0.5.24's `speed` setting adds about 7–10% with references); it is left out with samplers it doesn't support.
- **LiteCa step cache**: pick `liteca` (tela 0.5.24) in the step cache; about 1.7× faster with euler-type samplers at 10+ steps.
- **NVENC output**: Settings → output video encoding auto / h264_nvenc uses tela 0.5.24's NVENC encoder.
- **RefVSR 2K upscale**: pick "RefVSR 2K" as the upscale engine (tela 0.5.24), choose any H3 base, write a prompt, optionally add a reference picture, and the video goes to 2×; the adapter LoRA and upsampler are in the Model Manager.
- **Background reference for character swap**: an extra swap image tagged "background" is written into the AI prompt as an environment-only reference (not a character); background, lighting and colour follow it while `<Video 1>` supplies framing, camera and motion.
- **Before/after upscale compare**: the upscale stage switches between "Result / Side by side / Drag curtain", with both videos playing in sync. Comparison is available when the source file is inside `outputs/`.
- **Dialogue helper**: video prompts, the expanded editor and every multi-segment prompt have a "+ Dialogue" button that inserts `(S1) says: <d>[Chinese] …</d>`; click again for the next speaker. Each speaker's lines get their own background colour.
- **Ctrl+V paste**: hover over an upload box (also multi-segment frame slots, segment media and shared media) and press Ctrl+V.
- **Claude Code as the prompt LLM**: no API key needed.
- **Guard rails off**: every conflict is a hint, nothing is blocked, and parameters run exactly as you entered them.
- **Complete recipes**: saving stores every Pro video field and applying restores them exactly, with no automatic "corrections".
- **Workspace survives reloads**: every input and dropdown on every task page is saved and restored after a refresh or restart.
- **Extra model folders**: works when ComfyUI is not in the default location, and models can sit flat in one folder; the VRAM policy gains a "full" tier.
- **Auto-update off**: only the tela version is checked, never upstream Studio.

## Fixes and improvements
- LoRA strength boxes: the decimal point is no longer swallowed, and a box being typed in is never overwritten.
- Multi-segment continuation lengths and frame counts follow tela's 17k+5 frame rule; audio-lock ranges for bridge and prepended segments are computed separately.
- In Ideogram mode the CLI passes `--text-encoder` explicitly, so H3's 32B encoder is never picked by mistake.
- Upstream v0.5.1's LoRA dropdown styling applies only to its own component and leaves this fork's dropdowns alone.
- `@` media references: the full-width `＠` from Chinese input methods opens the list too; the list opens correctly after the IME commits; moving from the main box to the expanded editor no longer closes it by mistake; the list sits above the expanded editor.
- Deleting a take in a multi-segment project removes it from the gallery immediately, without a page refresh.
- Dragging a gallery video into the upscaler sends the original file, not its thumbnail; upscale-only jobs no longer open the sampling preview.
