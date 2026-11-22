# 更新日志 Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [1.0.0] - 2026-11-22

作为面向开源的首个正式版本（fork 自 yanokusnir 的 one-node-flux-2-klein）。

### 新增 Added
- 界面全面中文化（模式、设置、提示、悬停说明）。
- 出图前提示词"体检"：检查并可选自动修改提示词。
- 豆包式独立"引用条"：发送时把引用内容拼入上下文。
- AI 助手球体：渐变弥散配色、高光与眼睛跟随光标、浮动旋转动画。
- 一键导入 / 导出全部提示词预设。
- EDIT 模式支持最多 8 张参考图。

### 变更 Changed
- 默认主题改为浅色（无浏览器记录时）。
- 默认布局固定为左侧提示词（取消底部宽提示词布局）。
- 预设默认模型与常用 LoRA，开箱即用。
- 帮助页署名更新：维护者 LEUNGKUNG、原作 yanokusnir，新增 GitHub 与 B 站链接。

### 移除 Removed
- 删除从未挂载进界面的 layoutBtn 死代码。
- 启动横幅日志改为简洁版本行 [FK] one-node-flux-2-klein v1.0.0。

### 安全与安全加固 Security
- 打包发布前清除历史生成图、对话/工作流数据库、日志与缓存等隐私信息。

## [早期历史]
原作 yanokusnir 的功能演进（T2I/I2I/EDIT/PAINT/FACESWAP/POSE/UPSCALE 等）
见原作仓库与其 README 的 Changelog。
