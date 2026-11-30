# One Node · FLUX.2 [klein]（LEUNGKUNG 版）

> 中文说明见下方"中文"部分。See the Chinese section below.

A ComfyUI custom node that wraps the full FLUX.2 [klein] workflow into a single self-contained UI widget. No graph to build, no wires to connect — one node with everything inside.

**Fork 声明 / Fork notice**
- 原作 Original author: [yanokusnir](https://github.com/yanokusnir-ai/one-node-flux-2-klein)
- 维护者 Maintainer: LEUNGKUNG — [github.com/2026LEUNGKUNG](https://github.com/2026LEUNGKUNG) · [Bilibili](https://space.bilibili.com/339719204)
- 许可 License: 见 [LICENSE](LICENSE)（自定义开源许可，含禁止倒卖与免责条款 / custom license, non-resale + disclaimer）

## What it does

7 modes, switchable with one click: **T2I**, **I2I**, **EDIT** (up to 8 reference images), **PAINT** (Sketch / Inpaint / Outpaint), **FACESWAP**, **POSE**, **UPSCALE** (SeedVR2, 2/4/6/8x).

## Installation

```
git clone https://github.com/2026LEUNGKUNG/one-node-flux-2-klein.git
```

Into your ComfyUI `custom_nodes` folder, then restart ComfyUI. The node appears as **One Node · FLUX.2 [klein]**.

Extra dependencies:
- Inpaint / Outpaint: [ComfyUI-Inpaint-CropAndStitch](https://github.com/lquesada/ComfyUI-Inpaint-CropAndStitch) by lquesada.
- POSE: [comfyui_controlnet_aux](https://github.com/Fannovel16/comfyui_controlnet_aux) by Fannovel16 (DWPose).

## Models

Works with any official FLUX.2 [klein] model from Black Forest Labs. You need a diffusion model, a matching text encoder, and the VAE. Faceswap/Pose need their LoRAs; BiRefNet is optional (Remove Background).

- Text encoder (9b): [qwen_3_8b](https://huggingface.co/Comfy-Org/vae-text-encorder-for-flux-klein-9b/tree/main/split_files/text_encoders)
- VAE: [flux2-vae](https://huggingface.co/Comfy-Org/vae-text-encorder-for-flux-klein-9b/tree/main/split_files/vae)
- Upscale: [SeedVR2](https://huggingface.co/Comfy-Org/SeedVR2/tree/main/diffusion_models) + [ema_vae_fp16](https://huggingface.co/Comfy-Org/SeedVR2/blob/main/vae/ema_vae_fp16.safetensors)

> 国内下载可用镜像：把上面链接中的 `huggingface.co` 换成 `hf-mirror.com`。

## License note on FLUX.2 [klein] 9B

The 4B model is Apache 2.0 (free, including commercial). The 9B model is under the **FLUX Non-Commercial License** by Black Forest Labs — personal and research only, no commercial use. Using this node does not change those model restrictions. See [LICENSE](LICENSE) for this repository's own terms (attribution + non-resale + disclaimer).

## Responsible & Legal Use

This tool is provided for lawful purposes only. By using it you agree that you alone are responsible for compliance with all applicable laws and for how you use it and any content you generate.

You must NOT use this tool to:
- Commit fraud, forgery, or create fake IDs, documents, receipts, or financial records.
- Produce sexual, exploitative, or violent content, especially involving real people.
- Violate anyone's portrait rights, privacy, or reputation. For FACESWAP and any person-related feature, you must have the **explicit consent of the person whose face or likeness is used**.
- Impersonate real people or public figures, or spread misinformation or deepfakes presented as authentic footage.
- Generate content that is illegal in your jurisdiction.

In mainland China, AI-generated content is regulated (e.g. the Provisions on the Administration of Deep Synthesis of Internet Information Services and the Interim Measures for the Management of Generative AI Services). You must **clearly label AI-generated content** where required and comply with all filing, labeling, and content rules.

Model licenses still apply: the FLUX.2 [klein] 9B model is non-commercial. You are responsible for ensuring your use (including any commercial use) complies with every model and dependency license.

The author and the maintainer disclaim all liability for any unlawful or harmful use by anyone who runs this software.

---

## Acknowledgements 致谢

内置部分工作流参考 / 改编自以下社区作者的教程，特此致谢（排名不分先后）：

- 活力网TV — Flux2 klein 洗图 / 一键渲染 / 风格转换
- 蓝色多脑盒 — klein 调色
- 初级AAA — 人物场景迁移；万物精修
- wuli大雄oO — 万物真实 LoRA；万物迁移 LoRA（光线/画风/装修）
- 每日提钢小助手5号 — 多功能工作流（电商）
- the-aSak — Kandinsky ImageSR 2.0 放大节点（ComfyUI-KSR-Unofficial）；模型来自 hmdlsk/Kandinsky-ImageSR-2.0-ComfyUI

以及原作 yanokusnir 与所有上游模型作者。

---

# 中文

一个把整套 FLUX.2 [klein] 工作流封装进**单个节点**的 ComfyUI 自定义节点。不用搭图、不用接线，一个节点搞定全部。界面已全面中文化，开箱即用。

**Fork 声明**：原作 [yanokusnir](https://github.com/yanokusnir-ai/one-node-flux-2-klein)；本分支由 LEUNGKUNG 维护（[GitHub](https://github.com/2026LEUNGKUNG) · [Bilibili](https://space.bilibili.com/339719204)）。

## 功能（7 种模式）

T2I 文生图、I2I 图生图、EDIT 图片编辑（最多 8 张参考图）、PAINT（草图 / 局部重绘 / 扩图）、FACESWAP 换脸、POSE 姿势迁移、UPSCALE 放大（SeedVR2，2/4/6/8 倍）。

## 安装

把本仓库克隆到 ComfyUI 的 `custom_nodes` 目录，重启即可：

```
git clone https://github.com/2026LEUNGKUNG/one-node-flux-2-klein.git
```

局部重绘 / 扩图需要 lquesada 的 [ComfyUI-Inpaint-CropAndStitch](https://github.com/lquesada/ComfyUI-Inpaint-CropAndStitch)；POSE 需要 Fannovel16 的 [comfyui_controlnet_aux](https://github.com/Fannovel16/comfyui_controlnet_aux)。

## 模型

兼容 BFL 官方任意 FLUX.2 [klein] 模型。需要扩散模型 + 配套文字编码器 + VAE；换脸 / 姿势需对应 LoRA；BiRefNet 可选（去背景）。国内可把下载链接里的 `huggingface.co` 换成 `hf-mirror.com`。

## 许可说明

- 4B 模型 Apache 2.0（可商用）；9B 模型受 **FLUX 非商用许可**，仅限个人与研究，不可商用。
- 本仓库代码采用自定义开源许可（见 [LICENSE](LICENSE)）：可自由使用 / 学习 / 修改，**须保留原作、维护者及工作流来源署名，禁止任何形式的倒卖与收费分发**，并附免责声明。

## 合规使用（必读）

本工具仅供合法用途。你一旦使用，即表示你独立承担全部合规责任，包括你如何使用它以及你用它生成的任何内容。

严禁将本工具用于：
- 诈骗、伪造，或制作虚假证件、票据、合同、财务凭证等；
- 制作色情、剥削性或暴力内容，尤其涉及真实人物的；
- 侵犯他人肖像权、隐私权或名誉。使用 FACESWAP 换脸及任何涉及真实人物的功能前，**必须取得被使用人的明确同意**；
- 冒充真实人物或公众人物，或传播虚假信息、把深度合成内容伪装成真实影像；
- 生成你所在地区法律禁止的内容。

在中国大陆，AI 生成内容受监管（如《互联网信息服务深度合成管理规定》《生成式人工智能服务管理暂行办法》）。你必须按规定**对 AI 生成内容进行显著标识**，并履行备案、标识等义务。

模型许可仍然有效：FLUX.2 [klein] 9B 为非商用许可。你是否可以商用（含一切使用场景），由你自行确保符合所有模型与依赖的许可。

任何人运行本软件所实施的违法或有害行为，作者与维护者均不承担任何责任。

---

## 免责声明

本作品按"现状"提供，不含任何担保；作者与维护者不对使用本作品及其生成内容造成的任何损害负责。使用者自行承担全部风险与合规责任。

## 更新日志

见 [CHANGELOG.md](CHANGELOG.md)。
