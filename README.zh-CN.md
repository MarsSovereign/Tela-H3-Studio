# Tela WebUI

**开放好用的 [tela](https://github.com/sfumato-ai/tela) 网页界面，专为用家用显卡做内容的创作者打造。**
本地出 AI 视频、配音、生图、超分，不用连线拖节点，填好参数点一下就出片。项目一直紧跟 tela 上游更新，新增功能、持续优化。

[![tela 0.5.24](https://img.shields.io/badge/tela-0.5.24-10B981)](https://github.com/sfumato-ai/tela/releases)
[![模型](https://img.shields.io/badge/模型-MiniMax--H3%20·%20Ideogram%204.6%20·%20RelayVSR%20·%20SeedVR2-2563EB)](#支持的模型)
[![语言](https://img.shields.io/badge/界面-简体%20|%20繁體%20|%20EN-blue)](#多语言支持--language-support)
[![Stars](https://img.shields.io/github/stars/MarsSovereign/Tela-WebUI?style=social)](https://github.com/MarsSovereign/Tela-WebUI)

[English](./README.md) | **简体中文** | [本分支新增功能与授权](./FORK.md) | [完整更新日志](./CHANGELOG.zh-CN.md)

![Tela WebUI 主界面：多段长视频](./docs/screenshots/tela-webui-main.png)

## 支持的模型

tela 目前支持的模型，这里全都能用：

| 能做什么 | 模型 |
|---|---|
| 视频 + 同步音频：文生、首帧、首尾帧、多参考数字人 | MiniMax-H3（Ref2VA / FL2VA）、FastH3 Omni、pi-H3，以及社区合并底座和 LoRA |
| 视频换人、视频编辑 | Viggle Remake |
| 生图、改图、多参考换装、文字排版 | Ideogram 4.6 dev、MiniMax-H3-Image |
| 视频 / 图片超分 | RelayVSR（×2 / ×4）、SeedVR2 |

## Tela WebUI 新增了什么

下面这些都是本分支自己做的，上游 Tela Studio 没有。完整清单见 [FORK.md](./FORK.md)，更新记录见 [CHANGELOG.zh-CN.md](./CHANGELOG.zh-CN.md)。

### 多段长视频
*专业模式 → 视频生成 → 多段。* 用一段段短的 H3 视频拼出长片，每一段都从上一段停下的地方接着往下拍。

- **段数不限**：每段可以单独选类型（文生、首帧、首尾帧、多参考）、时长、提示词、种子和 LoRA（数量不限），也可以直接用公共参数。
- **画面 + 声音一起承接**：下一段锁住上一段结尾的画面**和**最后一截声音再生成，动作、人声、音乐都能顺着接缝延续，不会重新开始。
- **三种接缝**：往下承接（↓）、**倒接**（↑，新段的结尾锁住后一段的开头，用来往前补镜头）、硬切。一段的两条接缝都指向它，它就是**过渡段**：开头接上一段，结尾落到下一段。
- **版本与主线**：每段可以反复抽卡。每个版本编号固定，记着自己接的是前后段的哪个版本；来源被改或被删会提醒。改了哪段只重跑受影响的后续段；切回旧版本时，之前接着它出过的后续版本直接复用。
- **出入点**：某段结尾崩了不用整段重抽，点「结尾退 17 帧」或把出点设在播放位置，成片只用好的那截，下一段从新出点重新接；原片一直保留，随时能改回去。另外可以只导出其中几段。[怎么用](./docs/guide/multiseg-in-out.zh-CN.md)
- **接缝干净**：「接缝调色」把整条承接链的颜色对齐到第一段，避免越往后越亮、越艳；「接缝补帧」用 RIFE 重画接缝前后几帧。
- **每段 AI 写词**：按本段的类型和素材写 H3 提示词；段素材、公共素材都能用 `@` 引用；公共提示词和公共素材所有段共用。
- **一键导出整片**（拼接 + 调色 + 补帧），**工程包**能把整个工程连同素材带到另一台电脑接着做。

### 采样实时预览
tela 采样时弹出一个浮窗显示实时画面（取自 tela 自己的 HUD 预览）。每一步留一张缩略图可以回看，下面显示显存和每步耗时，还有「取消当前任务」按钮。浮窗能拖动、能调宽度，比例跟着任务的横竖屏走。装了官方 TAEH3 解码器就用 TAEH3，没装就自动用 linear 预览，tela 不会卡在下载上。

### 超分前后对比
超分舞台可以切「成片 / 并排对比 / 拖拽卷帘」，原片和超分后的视频同步播放。从画廊把视频拖去超分，传的是原文件，不是缩略图。

### 写提示词的辅助
- **台词辅助**：点「+ 台词」在光标处插入 H3 台词格式 `(S1) says: <d>[Chinese] …</d>`，再点一次换下一个说话人；提示词框里不同说话人的台词用不同底色标出来。
- **`@` 引用素材**：中文输入法的全角 `＠` 也能用，放大编辑框里也能用。
- **Claude Code 当写词 LLM**：不需要 API Key（OpenAI 兼容接口照样能用）。

### Ideogram 4.6
自动识别 Ideogram 底座并单独分组显示；默认 2MP；文本编码器固定用 Qwen3-VL 8B 并显式传给 tela；改图支持 `--snapback`；有 **Magic Prompt**，照 ComfyUI Ideogram 节点的流程用设置里的 LLM 扩写提示词。

### LoRA 与采样
- **LoRA 叠加不限数量**，新手模式也行；**LoRA 列表可搜索**，显示完整文件名。
- **按文件名认出 N 步加速 LoRA**：turbo、DMAD、TaoMate、FastH3 VSA 这类（`…_4step`、`…-3Step`、`…_4-steps`）自动用对应步数、euler、CFG 1。
- **Pika 6 步调度器**预设（lcm、CFG 1、官方 sigmas）。

### 参数完全按你填的来
- **不拦截、不纠正**：冲突只作提示，不会挡住你，也不会偷偷改你的参数。
- **配方完整保存**：专业模式视频页的每个参数都存下来，套用时原样恢复。
- **刷新不丢**：所有任务页的每个输入框、下拉框，刷新或重开页面后都原样恢复。

### 上传素材更省事
拖进去、**Ctrl+V** 粘贴到鼠标所在的上传框（多段的帧位也行），或者把画廊里的作品直接拖到上传框。

### tela 0.5.22 适配
视频 VAE fp16 无损解码；`text=w4a16`（加载时把 INT8 文本编码器压成 4 位）；TAEH3 预览解码器；tela 版本不够时自动退回。模型可以放在不在默认位置的 ComfyUI 目录，或平铺在一个附加文件夹里；显存档位多一个「full」。

## 继承自 Tela Studio 的功能

本分支保留了上游打下的扎实基础，感谢 Shawll（panxxpan）和 Tela Studio 的各位贡献者：
新手 / 专业双模式；H3 视频（文生、单图、多参考最多 9 图 + 视频 + 音频、首尾帧、故事板分镜、局部重绘、续写、无损配音）；Ref2VA 或 Viggle Remake 换人，并排 / 卷帘对比；H3-Image 和 4–16MP 超清生图；RelayVSR / SeedVR2 超分；模型管家一键下载、只读复用 ComfyUI 模型；多显卡 `--device` 选择；6–32GB 显卡按块流式显存档位、`--ram-budget` / `--spill-dir`；`--knots` Sigma 曲线可视化编辑和 ComfyUI JSON 参数导入；画廊收藏和参数复用；任务完成通知和自动关机。

> 本项目基于 [Tela Studio](https://github.com/panxxpan/Tela-H3-Studio) v0.5.1 二次开发并独立维护，感谢原作者 Shawll（panxxpan）的工作。我们自己的新增代码没有任何限制（Unlicense），来自上游的部分仍按上游许可证，详见 [FORK.md](./FORK.md)。本仓库只含界面层，`tela` 主程序和模型权重需要另外准备（见下方「安装」）。本项目为非官方独立作品，与 Sfumato AI 无隶属关系。

## 多语言支持 / Language Support

Tela Studio 的**新手模式**和**专业模式**均支持简体中文、繁體中文与英文，覆盖**视频换人、视频生成和超清生图**。

- 在顶部点击 **简体**、**繁體** 或 **EN** 即可即时切换，无需重启，默认随浏览器/简体中文。
- 语言偏好保存在当前浏览器（`tela.ui.language`）中，下次打开同一工作台地址时自动恢复。
- 语言切换仅影响界面显示，模型标识、用户提示词、CLI 参数和推理载荷保持完全一致。
- 了解本地化架构、上游更新后的翻译审计流程及添加新语言的方法，请参阅[本地化文档](./docs/I18N.md)。

## 需要准备什么

- **系统与显卡**：Windows 10 或 11，NVIDIA 显卡，显存 6GB 起步。`tela` 预编译包面向 `sm_86`、`sm_89`、`sm_120` 架构（RTX 30、40、50 系），多卡主机（如 40 系 + 50 系混插）可直接在界面内指定目标显卡。
- **显卡驱动**：支持 CUDA 12.8 或更高版本（Windows 推荐 `572+` 驱动）。
- **磁盘空间**：预留 40GB 以上空间放模型（4-bit Qwen3-VL 与 Viggle INT4 体积均减半，且支持只读复用 ComfyUI 目录已有模型）。
- **系统内存**：物理内存不超过 32GB 的电脑，建议把 Windows 虚拟内存设为 45GB–65GB（放在固态硬盘上），界面会自动读取本机真实可用提交内存给出防爆提醒。
- **Python**：Python 3.9 以上。没装也没关系，首次启动会自动下载免安装版 Python 3.12。
- **Tela 引擎**：到 [tela Releases](https://github.com/sfumato-ai/tela/releases) 下载 `tela-windows-x86_64-cu134.zip`（CUDA 13+ 驱动）或 `tela-windows-x86_64-cu128.zip` 并解压（若使用原生 **RelayVSR / SeedVR2** 超分，需使用最新 `tela main` 构建版）。最佳兼容 **tela v0.5.24**（通过严格 L0 版本门禁向后兼容 `v0.5.1+`）。

## 安装

1. 在 [本仓库](https://github.com/MarsSovereign/Tela-WebUI) 点 Code → Download ZIP 下载并解压。
2. 把 `studio/` 文件夹、`run_tela.py` 和 `启动Tela创作中台.bat` 放进 `tela` 解压目录，与 `bin` 同级：

   ```text
   D:\Tela\
   ├── bin\tela.exe           官方包自带
   ├── assets\                官方包自带
   ├── presets\               官方包自带
   ├── studio\                本仓库
   ├── run_tela.py            本仓库
   └── 启动Tela创作中台.bat    本仓库
   ```

3. 双击 `启动Tela创作中台.bat`。它会自动查找或下载便携 Python、安装界面依赖并打开窗口。工作期间请保持黑色命令行窗口开启。
4. 点击顶部的「模型管家」：
   - **多卡用户**：先在「运行显卡设备 (`--device`)」选中目标显卡，界面会自动按该卡架构给出精度推荐（如 RTX 50 系自动高亮 `NVFP4`）。
   - **已有 ComfyUI**：填入 ComfyUI 目录并点「关联 / 扫描目录」，零空间复用已有 H3 模型。
   - **全新部署**：选择存放目录，按显卡与玩法勾选组合（50 系首选 NVFP4，30/40 系首选 INT4；依托 50 层按块流式机制，小显存同样可选 21GB 魔搭直连原版 INT8），点击「一键下载所选组合」即可自动补齐 CUDA 12 运行库、FFmpeg 与模型。

## 致谢

- **Shawll（[panxxpan](https://github.com/panxxpan)）** 开发了 [Tela Studio](https://github.com/panxxpan/Tela-H3-Studio)，本项目的界面骨架、任务队列、模型扫描、参数面板都来自他的工作。
- **[Sfumato AI](https://github.com/sfumato-ai)** 开发并开源了 [tela](https://github.com/sfumato-ai/tela) 引擎。

<details>
<summary>Tela Studio 的贡献者（上游，截至 v0.5.1）</summary>

- **[@98jinshanshan](https://github.com/98jinshanshan)** — 贡献模型管家校准/扫描操作拆分与运行按钮上方模式就绪状态条，合入 `v0.4.12`（[PR #31](https://github.com/panxxpan/Tela-H3-Studio/pull/31)、[PR #32](https://github.com/panxxpan/Tela-H3-Studio/pull/32)）。
- **[@wangqianreally](https://github.com/wangqianreally)** — 贡献换人舞台「洋葱皮叠加对比（Onion Skin）」功能及三语本地化，合入 `v0.4.12`（[PR #33](https://github.com/panxxpan/Tela-H3-Studio/pull/33)）。
- **[@jerryYuX](https://github.com/jerryYuX)** — 提出配置附加模型扫描目录（`extra_model_dirs`）需求建议，落地于 `v0.4.12`（[Issue #34](https://github.com/panxxpan/Tela-H3-Studio/issues/34)）。
- **[@chenfanjey](https://github.com/chenfanjey)** — 反馈本地上传与输出重复文件占用空间问题，推动 `v0.4.12` 上线 SHA-256 上传去重与安全清理（[Issue #30](https://github.com/panxxpan/Tela-H3-Studio/issues/30)）。
- **社区微信群友（魔改中台贡献者）** — 分享社区魔改中台特性与交互思路并在 `v0.4.12` 中吸纳落地（实时硬件监控浮窗、日志自动折叠、换人 AI 看片写词、硬切检测、H3 提示词编写参考手册与 Reinhard 色彩迁移）。
- **[@pokedo0](https://github.com/pokedo0)** — 贡献 `21:9` 超宽电影画幅支持，合入 `v0.4.11`（[PR #28](https://github.com/panxxpan/Tela-H3-Studio/pull/28)）。
- **[@jovanyGao](https://github.com/jovanyGao)** — 反馈中文 Windows 提示词 GBK/UTF-8 编码问题，合入 `v0.4.11`（[Issue #27](https://github.com/panxxpan/Tela-H3-Studio/issues/27)）。
- **[@MarsSovereign](https://github.com/MarsSovereign)** — 提供详尽使用体验与优化建议，推动 `v0.4.11` 落地调度器预设、自由实验模式持久化、配方全保真与子模式引导（[Issue #26](https://github.com/panxxpan/Tela-H3-Studio/issues/26)）。
- **[@Ning-987](https://github.com/Ning-987)** — 提出单任务叠加多个 LoRA 需求建议，合入 `v0.4.11`（[Issue #23](https://github.com/panxxpan/Tela-H3-Studio/issues/23)）。
- **[@yishiqwq](https://github.com/yishiqwq)** — 提交详尽的复现环境、根因分析与验收标准，协助完成 `v0.4.5` 多卡 `CUDA_DEVICE_ORDER=PCI_BUS_ID` 对齐、pip 官方 PyPI 回退及竖屏图片/作品库画幅适配（[Issues #18](https://github.com/panxxpan/Tela-H3-Studio/issues/18)、[#19](https://github.com/panxxpan/Tela-H3-Studio/issues/19)、[#20](https://github.com/panxxpan/Tela-H3-Studio/issues/20)），并提出接入官方 MiniMax-H3 写词 Skill 建议（[Issue #25](https://github.com/panxxpan/Tela-H3-Studio/issues/25)）。
- **[@vstone2024](https://github.com/vstone2024)** — 提出多参考图鼠标拖动排序需求建议，修复合入 `v0.4.5`（[Issue #22](https://github.com/panxxpan/Tela-H3-Studio/issues/22)）。
- **[@madisonTc](https://github.com/madisonTc)** — 提供 `hf-mirror.com` 下载异常完整日志，推动加入 HuggingFace 官方直连回退与代理/SSL 排查提示（[Issue #21](https://github.com/panxxpan/Tela-H3-Studio/issues/21)）。
- **[@dj1394](https://github.com/dj1394)** — 提出模型管家高亮并自动展开所需模型列表的需求建议，合入 `v0.4.5`（[Issue #14](https://github.com/panxxpan/Tela-H3-Studio/issues/14)）。
- **[@eokoo](https://github.com/eokoo)** — 反馈本地素材拖放上传触发浏览器跳转（[Issue #12](https://github.com/panxxpan/Tela-H3-Studio/issues/12) 合入 `v0.4.1`）以及关联 ComfyUI 目录在根目录冗余写入硬链接的问题（[Issue #16](https://github.com/panxxpan/Tela-H3-Studio/issues/16) 修复合入 `v0.4.5`）。
- **[@BIGWOO](https://github.com/BIGWOO)** — 贡献繁體中文（`繁體中文`）界面本地化支持（[PR #11](https://github.com/panxxpan/Tela-H3-Studio/pull/11)）。
- **爱鼓捣的大白（微信一群）** — 贡献多项实测稳定性与交互优化并合入 `v0.3.5` 与 `v0.3.7`：`run_tela.py` 解决 ComfyUI 便携包 `._pth` 启动隔离、日志 SSE 重连与贴底滚动、任务总耗时、自动 LoRA 白名单、`runtime_mixed` 隔离、空描述换人防退回提示词、专业模式顶部横向管线条、`@` 素材引用补全、参考图灯箱预览及分栏作品墙思路。
- **[@xiyunyun](https://github.com/xiyunyun)** — 贡献 Windows 上传中文/非 ASCII 文件名纯 ASCII 化修复，彻底避免 `ffprobe` 与 `tela` 路径解析报错（[PR #3](https://github.com/panxxpan/Tela-H3-Studio/pull/3)）。
- **[@aigc-unclejoel](https://github.com/aigc-unclejoel)** — 贡献完整中英文双语界面、本地化自动化测试套件及 `tools/audit_i18n.py` 翻译审计工具（[PR #2](https://github.com/panxxpan/Tela-H3-Studio/pull/2)）。
- **[@jammyjaccy](https://github.com/jammyjaccy)** — 提出并详述多显卡设备选择（`--device`）与 `CUDA_VISIBLE_DEVICES` 需求建议（[Issue #1](https://github.com/panxxpan/Tela-H3-Studio/issues/1)）。
- **[sfumato-ai/tela](https://github.com/sfumato-ai/tela)** — 提供上游原生 C++/CUDA 推理引擎，让本地流畅运行 MiniMax-H3 与 Viggle Remake 成为可能。

</details>

## 许可

- **本分支新增的代码**（清单见 [FORK.md](./FORK.md#授权)）：[Unlicense](./UNLICENSE-FORK.txt)，没有任何限制。
- **来自上游 Tela Studio v0.5.1 的代码**：[Source-Available Community License v1.0](./LICENSE)。个人非商业使用免费；年营收或累计融资达到 100 万美元的组织商用需要找上游作者授权；再分发要保留协议并注明改动。
