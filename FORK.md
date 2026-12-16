# Tela WebUI（基于 Tela Studio 的 Mars 分支版）

**开放好用的 tela WebUI，专为用家用硬件做内容的创作者打造。**

底层引擎是 [sfumato-ai/tela](https://github.com/sfumato-ai/tela)。本项目会一直跟着 tela 上游更新，持续加新功能、做优化；目前已适配 **tela 0.5.22**。

本仓库基于 [panxxpan/Tela-H3-Studio](https://github.com/panxxpan/Tela-H3-Studio) **v0.5.1** 二次开发，从 v0.5.1 起独立维护，不再合并上游 Studio 的新版本（v0.5.2 及以后）。Studio 自带的「检查更新」已关掉，不会去拉上游版本，也不会覆盖本地代码。

## 鸣谢

感谢 **Shawll（[panxxpan](https://github.com/panxxpan)）** 开发了 Tela Studio。本分支的界面骨架、任务队列、模型扫描、参数面板等都来自他的工作，没有这个基础就没有这个分支。
也感谢 [Sfumato AI](https://github.com/sfumato-ai) 开源 tela 引擎。

## 授权

本着开源精神，**我们自己的二次开发没有任何限制**：新增的代码按 [Unlicense](./UNLICENSE-FORK.txt) 发布，放弃一切权利，任何人都可以随便取用、修改、再发布、商用，不用署名，也不用告诉我们。

但上游 v0.5.1 的那部分代码，仍受上游许可证约束（Source-Available Community License v1.0，见 [LICENSE](./LICENSE)）：个人、非商业使用可以自由修改和分发；年营收或融资达到 100 万美元的机构，商用需要另找上游作者授权。这部分限制是上游定的，我们没有办法替上游放开。所以：

| 部分 | 授权 |
|---|---|
| 我们新增的文件（见下方「新增文件」） | Unlicense：无任何限制 |
| 基于上游 v0.5.1 的其余代码 | 上游 LICENSE v1.0 |

上游的许可证文件和版权声明原样保留。我们对上游文件的改动，在代码里都用 `Local` 注释标出来了（`# Local` / `// Local` / `<!-- Local -->`）。

**新增文件（全部是我们自己写的，按 Unlicense 发布）：**

- `studio/segments.py`、`studio/seq_bridge.py`：多段视频后端
- `studio/local_ext.py`、`studio/routes/local_routes.py`：本分支的后端扩展
- `studio/claude_code.py`：Claude Code 写词
- `studio/static/mars-local.js`、`mars-local.css`、`segments.js`、`segments.css`：前端扩展
- `tests/test_multi_segment.py`、`tests/test_ideogram_text_encoder.py`

## 上游没有、我们自己做的功能

### 多段视频（专业模式 → 视频生成 → 多段）
- 一个工程里排任意多段。每段可选文生、首帧、首尾帧、多参考，有自己的时长、提示词、LoRA（数量不限）、种子。
- **段间承接**：下一段锁住上一段结尾的画面和声音接着生成，接缝处连贯。
- **倒接（+ 往前加一段）**：新段的结尾锁住后一段的开头，用来往前补镜头。
- **过渡段**：在两段之间插入一段，开头接上一段、结尾接下一段。
- **版本与主线**：每段可以多次抽卡，随时切换主线版本。只重跑受影响的后续段，切回旧版本时，之前出过的后续版本直接复用。
- **版本来源**：每个版本标明接的是前后段的哪个版本；来源被删或换了主线会提示要重跑。删版本时可选级联删除，或保留后续版本。
- **接缝调色**：同一条承接链里的段，统一按第一段的颜色校准。
- **接缝补帧**：承接接缝处用 RIFE 补帧，过渡更顺。
- **出片方式**：平时只输出勾选的段；需要时一键「导出整片」，把所有段拼接、调色、补帧成一条成片。
- **工程包**：整个多段工程（含素材）可以导出成一个压缩包，换台电脑导入继续做。
- **实时进度**：显示当前跑到第几段、哪一步。

### 出图
- **Ideogram 4.6**：自动识别 Ideogram 底座，默认 2MP；文本编码器固定用 Qwen3-VL 8B（列表只显示 8B）；参考图编辑支持 snapback。
- **Magic Prompt**：照 ComfyUI Ideogram 节点的流程，用 Studio 设置的 LLM 扩写提示词（文生图和改图都支持）。

### 采样与 LoRA
- **Pika 6 步调度器**：lcm、CFG 1、官方 sigmas，一键套用。
- **新手模式也能叠加任意多个 LoRA**。
- **LoRA 下拉框可搜索**：搜索框在展开的列表里，支持多个关键词；列表宽度足够，显示完整文件名。

### tela 0.5.22 适配（本分支自己做的）
- **视频 VAE 解码 fp16**：原生无损解码。需要 tela 0.5.22 和 `minimax_h3_video_vae_fp16.safetensors`；tela 版本不够时会自动退回 int8。
- **文本编码 w4a16**：用现有的 INT8 编码器，加载时压成 4 位，省显存，不用另外下载 W4A8 文件。

### 采样实时预览（参考 ComfyUI KJNodes 的 Model Preview Override）
- 出片时右下角弹出一个浮窗，实时显示采样画面（tela 的 TAEH3 预览），能拖动、能调宽度，比例跟着当前任务走（横屏、竖屏各记各的宽度）。
- 每一步留一张缩略图，点了可以回看之前的步骤；下面显示显存和每步耗时。
- 浮窗底部有「取消当前任务」按钮（点两次确认），发现跑偏了可以直接停。
- 有了浮窗，执行任务时日志框默认收起；出错时会自动展开，手动取消不会。
- 预览解码器用官方的 `taeh3_decoder_int8.safetensors`，放在 tela 的 `models/vae_approx/`（ComfyUI 里 kijai 的 2D 版 taeh3 tela 不认）。

### 其他
- **Claude Code 当写词 LLM**：不需要 API Key。
- **防呆和运行前检查全部关掉**：所有冲突只作提示，不拦截，参数完全按你填的来。
- **配方完整保存**：保存时把专业模式视频页的每个参数都存下来，套用时原样恢复，不会被自动「纠正」。
- **工作区刷新不丢**：所有任务页的每个输入框、下拉框都会保存，刷新或重开页面后原样恢复。
- **附加模型目录**：ComfyUI 不在默认位置也能用，可以把模型直接平铺在一个文件夹里；显存档位多一个「full」。
- **自动更新已关闭**：只检查 tela 版本，不再检查上游 Studio。

## 修过的问题和优化
- LoRA 强度输入框：打小数点不会被吞，正在输入的框不会被回写。
- 多段承接的时长、帧数对齐 tela 的 17k+5 帧规则；过渡段、倒接的音频锁定区间单独计算。
- Ideogram 模式下 CLI 显式传 `--text-encoder`，不会误用 H3 的 32B 编码器。
- 上游 v0.5.1 的 LoRA 下拉框样式只作用于它自己的组件，不影响本分支的下拉框。
