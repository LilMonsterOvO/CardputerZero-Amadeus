# Assets 目录与版权合规规范

本目录仅保留开源或程序化生成的占位资源与结构说明，**不内置任何受版权或第三方许可限制的美术、音频与模型权重文件**。

## 1. 上游 `Amadeus-mobile` 排除的非源码资产清单

根据上游 `这份包里没有什么.md`（Ver2.0 公开源码包），以下合计约 `900 MB` 的二进制资产不随源码分发，本工程亦不收录：
- `asr-model/`（~417 MB，SenseVoice / emotion2vec 第三方权重）
- `brain-model/`（~92 MB，BGE-small-zh 向量模型权重）
- `stickers/`（~46 MB，表情贴纸）
- `voiceid/`（~27 MB，声纹模型权重）
- `video/`（~14 MB，三色数据雨背景视频）
- `live2d/`（~3 MB，Live2D 模型与贴图）

## 2. 本工程立绘与资源策略（拟定）

1. **内置默认皮肤（零版权风险）**：
   - 使用代码生成的 Amadeus 风格青黑科幻通讯示波器/矩阵网格、动态电平频谱与极简矢量剪影头像（全部随 `.deb` 分发，体积 `< 500 KB`）。
2. **用户自备导入包（`$HOME/.config/cp0-amadeus/packs/<pack_name>/`）**：
   - 允许用户自行导入静态 PNG 差分图集（建议尺寸约 `110×140` px 或透明背景自动等比缩放，支持按 `neutral / happy / shy / angry / sad / surprise / thinking / sleepy` 等情绪命名 + `mouth_open` / `blink` 差分帧）。
   - 阶段 2/3 可提供可选桌面端 Python 脚本，辅助用户将个人已获授权的立绘/Live2D 截图批处理转换为适配 `320×170` RGB565 的轻量化 PNG 图集。
