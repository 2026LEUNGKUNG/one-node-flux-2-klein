# One Node · FLUX.2 [klein] —— 中文使用说明

> 本文件是 `README.md` 的中文翻译与补充说明，方便中文用户阅读。功能以最新版为准。

一个把整套 FLUX.2 [klein] 工作流封装进**单个节点**里的 ComfyUI 自定义节点。不用搭图、不用接线，一个节点搞定全部。

> **界面已支持中文**：节点界面（模式按钮、设置、提示、悬停说明等）已汉化，开箱即用，无需额外配置。
> 部分技术术语（如 LoRA、VAE、CFG、GGUF、模型名、`models/...` 文件夹路径）保留英文，更准确。
> 若改了界面文字未生效，请重启 ComfyUI 或在浏览器按 `Ctrl+F5` 强制刷新。

![One Node · FLUX.2 [klein]](assets/one-node-flux-2-klein.gif)

---

## 目录

- 它能做什么（7 种模式）
- 安装
- 模型下载
- 新功能：一键导入 / 导出提示词预设
- 新功能：图片编辑（EDIT）支持多张参考图
- 更新日志
- 许可说明
- 支持作者

---

## 它能做什么（7 种模式）

节点有 7 种模式，点一下即可切换：

- **T2I（文生图）**：标准的文字生成图片。
- **I2I（图生图）**：适合做变体，或把一张图朝某个方向轻微调整。
- **EDIT（图片编辑）**：载入参考图（现在最多 8 张，见下文），用文字描述你想要的改动。
- **PAINT（绘画）**：三合一工具：
  - Sketch 草图：完整的画布，带图层、画笔、形状等。画点什么，然后据此生成。
  - Inpaint 局部重绘：在你想改的区域涂上遮罩，写下要替换成什么。
  - Outpaint 扩图：拖动边缘，把画面向任意方向扩展。
- **FACESWAP（换脸）**：把一张源图的脸换到目标图上。需要换脸 LoRA。
- **POSE（姿势迁移）**：把一张图的姿势套到参考图的角色身上。需要 DWPose 预处理节点和 RefControl 姿势 LoRA（目前仅支持 9B）。
- **UPSCALE（放大）**：用 SeedVR2 把图放大 2/4/6/8 倍，特别适合小图、糊图。需要 SeedVR2 模型和 VAE（见"模型下载"）。

---

## 安装

把本仓库克隆到 ComfyUI 的 `custom_nodes` 文件夹：

```
git clone https://github.com/yanokusnir-ai/one-node-flux-2-klein.git
```

Inpaint / Outpaint 模式还需要一个额外的自定义节点：
lquesada 的 [ComfyUI-Inpaint-CropAndStitch](https://github.com/lquesada/ComfyUI-Inpaint-CropAndStitch)，同样克隆到该文件夹：

```
git clone https://github.com/lquesada/ComfyUI-Inpaint-CropAndStitch.git
```

POSE 模式还需要 Fannovel16 的 [comfyui_controlnet_aux](https://github.com/Fannovel16/comfyui_controlnet_aux)（提供 DWPose 预处理）。Windows 便携版请在 `ComfyUI_windows_portable` 目录下依次运行：

```
git clone https://github.com/Fannovel16/comfyui_controlnet_aux ComfyUI/custom_nodes/comfyui_controlnet_aux
```

```
python_embeded\python.exe -s -m pip install -r ComfyUI/custom_nodes/comfyui_controlnet_aux/requirements.txt
```

其他环境（venv、ComfyUI Desktop、Linux/Mac）请参考 comfyui_controlnet_aux 官方安装说明。

安装后重启 ComfyUI，节点名为 **One Node · FLUX.2 [klein]**。

> 提示：如果你只是更新了本节点的网页文件（比如新增了导入/导出、多参考图功能），需要重启 ComfyUI，或在浏览器里按 `Ctrl+F5` 强制刷新才会生效。

---

## 模型下载

本节点兼容 Black Forest Labs 官方发布的任意 FLUX.2 [klein] 模型。
官方模型都在 [Black Forest Labs 的 HuggingFace 页面](https://huggingface.co/collections/black-forest-labs/flux2)，按你的显存和用途选版本。你需要：一个扩散模型、配套的文字编码器、以及 VAE。

换脸模式需要换脸 LoRA；POSE 模式需要姿势 LoRA；BiRefNet 是可选的，只用于 PAINT 模式里的"去背景"。

- **文字编码器**（放 `models/text_encoders/`）
  - [9B 模型用 qwen_3_8b](https://huggingface.co/Comfy-Org/vae-text-encorder-for-flux-klein-9b/tree/main/split_files/text_encoders)
  - [4B 模型用 qwen_3_4b](https://huggingface.co/Comfy-Org/vae-text-encorder-for-flux-klein-4b/tree/main/split_files/text_encoders)
- **VAE**（放 `models/vae/`）
  - [flux2-vae](https://huggingface.co/Comfy-Org/vae-text-encorder-for-flux-klein-9b/tree/main/split_files/vae)
- **换脸 LoRA**（放 `models/loras/`）
  - [BFS Head Swap v1 (9b)](https://huggingface.co/Alissonerdx/BFS-Best-Face-Swap/blob/main/bfs_head_v1_flux-klein_9b_step3500_rank128.safetensors)
  - [BFS Head Swap v1 (4b)](https://huggingface.co/Alissonerdx/BFS-Best-Face-Swap/blob/main/bfs_head_v1_flux-klein_4b.safetensors)
- **姿势 LoRA**（放 `models/loras/`，用于 POSE 模式）
  - [RefControl v2 Poses (9b)](https://huggingface.co/thedeoxen/refcontrol-FLUX.2-klein-9B-reference-pose-lora/blob/main/refcontrol_v2_poses.safetensors)
- **去背景**（放 `models/background_removal/`）
  - [birefnet](https://huggingface.co/Comfy-Org/BiRefNet/tree/main/background_removal)
- **放大（SeedVR2）** —— 用于 UPSCALE 模式
  - **放大模型**（放 `models/diffusion_models/`）：[SeedVR2 diffusion models](https://huggingface.co/Comfy-Org/SeedVR2/tree/main/diffusion_models) —— 按显存和速度选
  - **放大 VAE**（放 `models/vae/`）：[ema_vae_fp16](https://huggingface.co/Comfy-Org/SeedVR2/blob/main/vae/ema_vae_fp16.safetensors)

---

## 新功能：一键导入 / 导出提示词预设

位置：提示词输入框那一排，"✦ Discover" 按钮旁边，多了 **导入** 和 **导出** 两个按钮。

- **导出**：把你所有的提示词预设打包成一个 `.json` 文件下载到电脑。包含：
  - 各模式（T2I / EDIT / PAINT / FACESWAP / I2I / POSE）的 Discover 分类与条目；
  - 草图 / 局部重绘 / 扩图的自动填充提示词；
  - T2I 模板。
- **导入**：选择这个 `.json` 文件，一键把整套预设还原回来，Discover 面板会立即刷新。

用途：换电脑、重装、或把你自己积累的提示词库分享给别人，一次搞定。

> 说明：导入会与内置预设合并，不会覆盖掉官方自带的新预设。

---

## 新功能：图片编辑（EDIT）支持多张参考图

EDIT 模式不再只限 2 张图。在 Image 1、Image 2 下方会出现一个"Add image"加号格子，最多可加到**总共 8 张**参考图。

- 每张额外的图都会通过各自的参考潜变量（ReferenceLatent）节点参与生成，适合多服装、多风格、多部件的组合。
- 添加方式：点格子选图、把图拖到格子上、`Ctrl+V` 粘贴（自动填入下一个空位）、或在画廊 / 灯箱菜单里点"Reference ⊕"。
- 删除：点每张图格子右上角的 ×。
- Image 1 和 Image 2 的行为和以前完全一样。

> 注意：参考图越多，显存和计算量越大，和手动串接多个 ReferenceLatent 节点是一样的开销。

---

## 更新日志

### 2026 年 10 月 24 日

- **界面全面汉化**：模式按钮、设置面板、提示与悬停说明等已翻译为中文。
- **EDIT 模式支持更多参考图**：见上文"新功能"。
- **一键导入 / 导出提示词预设**：见上文"新功能"。

### 2026 年 7 月 17 日

- **新增 UPSCALE 放大模式（SeedVR2）**：选 2/4/6/8 倍放大恢复细节；可选"按长边缩放"先缩小再放大，糊图小图效果更好。生成后预览左下角会出现小放大按钮，可不切模式直接放大当前结果。SeedVR2 需要自己的模型和 VAE，在设置里配置。
- **Inpaint 去噪强度控制**：局部重绘编辑器新增"改动强度"滑块，100% 完全重绘遮罩区（默认），调低则保留更多原图内容，改动更微妙。

### 2026 年 7 月 4 日

- **参考图引导的局部重绘**：重绘编辑器右上角新增可选参考图槽，放入后模型用它来填充遮罩区，可把某个物体 / 服装 / 脸直接画进指定位置，遮罩外不受影响；留空则和以前一样。编辑器打开时也能 `Ctrl+V` 直接粘贴参考图。
- **批量生成**：一次最多生成 4 张，支持 T2I / I2I / EDIT / FACESWAP / POSE（Inpaint、Outpaint 因合成方式限制仍为单张）。
- **节点输出与提示词输入**：节点新增图像输出，结果可流向图里其他节点（如放大器）；也新增提示词输入，可接收来自其他节点的提示词。
- **从画廊设为输出**：打开任意画廊图，用新的"Set as output"按钮推到节点输出。
- **自动保存开关**：可关闭自动保存，关闭后结果先以预览显示，你手动点 Save 只保留想要的。
- **画布式缩放平移**：鼠标悬停在节点上时，滚轮缩放、中键拖动平移，和 ComfyUI 画布一致。

### 2026 年 6 月 26 日

- **新增 POSE 模式**：用 DWPose 骨架驱动姿势、参考图驱动外观，通过 RefControl 姿势 LoRA 实现。需要 comfyui_controlnet_aux 与姿势 LoRA。
- **更大的预览布局**：顶栏（设置按钮右侧）新增布局切换，把提示词移到侧栏，让预览占满高度，适合竖图；经典宽提示词布局仍是默认。
- **关闭外部模型时保持连线**：External Models 开关现在是唯一开关，关掉后外部加载器仍连着但改用内置下拉，切换内置/外部无需重新接线。
- **每个 LoRA 槽独立开关**：可停用某个 LoRA 但保留它和强度值，取代旧的逐槽清除按钮。
- **Paint 快捷键与重绘框选**：草图编辑器里 `[` `]` 调笔刷大小（`{` `}` 大步长），重绘遮罩编辑器新增矩形框选工具（`R`）。
- **扩图接缝羽化**：扩图编辑器新增"接缝羽化"滑块，控制遮罩向原图过渡的距离以柔化接缝，默认 Auto。
- **更可靠的 LoRA 强度拖动**。

### 2026 年 6 月 23 日

- **更多 LoRA 槽**：默认 3 个，可"+ Add slot"加到 6 个，面板重做，含可折叠触发词与可滚动列表。
- **参考图降采样（设置项）**：EDIT 与草图模式可在进模型前先缩小输入图，MP 越低生成越快、显存越省，默认 1MP 开启；显存充足可关闭以保最高画质。
- **自定义提示词与设置可跨重装保留**：自定义 Discover 提示词、LoRA 触发词、T2I 模板改存到 ComfyUI 用户目录，更新/重装节点不再丢失。
- **Paint 模式粘贴**：草图画布打开时可直接粘贴剪贴板图片，作为新图层。
- **拖动改 LoRA 强度**：在强度值上横向拖动即可调节，和原生节点一样。
- **识别符号链接模型目录**：扫描器会跟随符号链接，别的盘用 symlink 存的 LoRA 也能被找到。

### 2026 年 6 月 22 日

- **从剪贴板粘贴**：悬停节点时 `Ctrl+V` 直接贴图，EDIT/FACESWAP 会填入第一个空槽。
- **草图改进**：新增全屏；笔刷上限从 200 提到 500px；尺寸输入旁新增宽高比锁定按钮。
- **画廊右键**：缩略图右键弹出"Use as..."快捷菜单。

### 2026 年 6 月 20 日

- **负 LoRA 强度**：强度可填负值，适合做概念滑杆、抑制特定风格或特征。

### 2026 年 6 月 19 日

- **外部加载器（GGUF 支持）**：节点新增可选的 model / clip / VAE 输入槽，在设置里开启"External model/clip/vae inputs"后可接任意加载器（含 GGUF）；接上后对应下拉会自动置灰。
- **刷新模型**：设置与 Add LoRA 面板新增"↻ Refresh models"按钮，加了新模型/LoRA 不必重启 ComfyUI。
- **数位板 / 触控笔支持**：草图画布支持数位板，笔压自动控制笔刷大小。

### 2026 年 6 月 18 日

- 首次发布。

---

## 许可说明（FLUX.2 [klein] 9B）

本节点兼容 FLUX.2 [klein] 的 4B 与 9B 两个版本。4B 采用 Apache 2.0，可自由使用（含商用）。
9B 采用 Black Forest Labs 的 **FLUX 非商用许可**，仅可用于个人与研究，**不可商用**。使用 9B 即表示你自行承担该许可的合规责任。

本节点自身完全开源，无任何限制。

---

## 支持作者

如果觉得有用并想支持后续开发：[buymeacoffee.com/yanokusnir](https://buymeacoffee.com/yanokusnir)

谢谢。去做出酷东西吧。:)