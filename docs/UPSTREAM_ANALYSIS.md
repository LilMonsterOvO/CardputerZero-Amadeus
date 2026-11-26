# `kirina77/Amadeus-mobile` 源码拆解报告

> 调研基准：`kirina77/Amadeus-mobile` GitHub `main` 分支、`v9.0.407` tag、`Ver2.0` Release 公开源码包（`amadeus-mobile-source-Ver2.0.zip`，3,826,317 B，SHA-256 `3d87a4a845f4d7065b64ead1801d8900b1940822a59b98d9e372400e2130ff4c`）及仓库 `教程/` 文档。本地参考快照置于工程外 `D:\ALLproject\CardputerZero\_ref\amadeus-mobile`。

---

## 1. 上游仓库与版本实测现状

| 来源 | 实际包含内容 | 观察到的边界 / 缺失项 |
| :--- | :--- | :--- |
| **`v9.0.407` tag** | `git/trees/v9.0.407` 仅含 `README.md`（185 B） | GitHub Release 页仅挂自动生成的 Source code zip，无业务源码 |
| **`main` 分支** | `LICENSE`（AGPL-3.0）、`README.md`、`教程/Fish-无语音排查手册.pdf`（5 页）、`教程/手机版使用说明-v9.0.377.pptx`（15 页） | 无客户端源码与桌面端源码（桌面版明确“不在这里”） |
| **`Ver2.0` Release**（`versionCode 573`） | `amadeus-mobile-source-Ver2.0.zip`（3.65 MB）、`amadeus-update.json`、`SHA256SUMS.txt`、`amadeus-clean-Ver2.0.apk`（920 MB） | 源码 zip 含完整 Android Java/Kotlin（98 个 `.java` + 10 个 `.kt`）、WebView JS/HTML/CSS（`amadeus-app.js` 33,351 行、`live2d.js`、`stage.html`、`mood-background.js`、`speech-track.js`）、`persona/*.txt` 与 `memory-zero/*.json`；**不含** `交付手册/`（`README-安装与编译.md` 明确说明该目录在外部完整交付包中）及约 `900 MB` 权重/美术资源（`这份包里没有什么.md`） |

---

## 2. 总体架构与双运行模式

`Amadeus-mobile` 本质上是 **“Android 原生桥 + 本地 WebView 舞台（PIXI/Live2D）+ 嵌入式内存/存储引擎”** 的混合架构，演化出两条互补的工作路径：

1. **桌面配对模式（Desktop Companion / WebSocket + HTTP）**
   - 手机作为轻量终端通过局域网扫描/扫码配对桌面服务（默认端口示例 `17777`），调用 `/mobile/pair/request`、`/mobile/history`、`/mobile/tts`、`/mobile/asr`、`/mobile/screen`、`/mobile/frame`、`/mobile/brain/import`、`/mobile/memory/*`、`/mobile/health`。
   - 桌面端负责查看电脑屏幕（单向看一眼/WebRTC 连看）、远程文件操作、BGE-small-zh 语义索引构建、记忆事实精炼与代理语音合成。
2. **手机独立运行模式（Standalone M1–M3）**
   - 从 `v9.0.21` 起将“大脑权威”迁回本机（`BrainBridge` + `BrainStore` + `BrainPrompt` + `MoyuClient`），实现“拔掉电脑仍能对话”。
   - 如 `Fish-无语音排查手册.pdf` 第 0 节所述，独立模式必须同时解锁 **“三把锁”**：
     1. **人格文档**：加载 `persona/` 并写入 SQLite `identity_doc`。
     2. **大模型钥匙**：OpenAI 兼容接口三项（`base_url` 精确到 `/v1`、`model`、`api_key`），**不支持** Anthropic/Gemini 原生协议。
     3. **声音钥匙**：`Fish Audio` 直连（4 项：`wss://api.fish.audio/v1/tts/live`、`model` 如 `s2.1-pro-free`、32 位十六进制 `voice_id`、`api_key`）或阿里云百炼 `Qwen TTS`（3 项：`model`、`voice_id`、`api_key`）；**手机端无系统 `TextToSpeech` 兜底**。

---

## 3. 核心功能模块拆解

### 3.1 对话链路、Prompt 工程与推理门控
- **System Prompt 组装（`BrainPrompt.java`）**：
  1. 核心人设（`persona/zh.txt` / `ja.txt` / `en.txt` + `voice` + `prompt_version`）
  2. 长期事实块（`BrainFacts.java`：`【長期事実（確認済み）】`，仅渲染非 `candidate:true` 的事实）
  3. 跨天状态块（`BrainContinuity.java`）
  4. 本机时间账本召回（`BrainRecall.java`）+ 语义语料召回（`RecallBridge.java`）
  5. 宿主机实时上下文（`MobileClock.java` 本地时刻 + `nowLine` 电量/网络/勿扰/天气，限 240 字）
  6. 规则附加块（`REPLY_SHAPE` 句点断句换行规则、`STICKER_RULE` 32 个标签、`TIME_NOTE`、`TOOL_NOTE`/`WEB_NOTE`）
  7. 末尾强约束 **语言锁（`LANGUAGE_LOCK` + `USER_WRAP_HEAD`）**：要求模型逐句输出 `[EMO <tag>] 日语正文 [ZH] 对应简体中文 [/ZH]`。外侧日语送语音合成与口型驱动，内侧 `[ZH]...[/ZH]` 由前端 `displayHalfStream()` 实时提取并渲染为用户可读字幕气泡。
- **按轮思考门控（`ThinkingPolicy.java`）**：
  - 针对推理模型（如 `DeepSeek-V4.1-flash`），逐轮通过正则规则判断是否需要思考链（`CAUSAL`、`DEPTH_REQUEST`、`COMPUTATION`、`FENCE`/`CODE_LINE`、`SEQUENCE`、`LONG_TURN_CHARS > 120`、`MANY_SENTENCES >= 3`、涉及“她自身内在感受”的问题）。
  - 实测效果：日常问候关闭思考，首字耗时从 `5.7 s`（577 tokens）降至 `1.3 s`（8 tokens）。
- **联网搜索与 Agent 动作（`WebSearch.java`, `MobileAgentLoop.java`, `PhoneMcpServer.java`）**：
  - 对话内声明 `web_search` 工具（`MAX_SEARCHES = 2`），直接走上游 `/anthropic/v1/messages` 服务端搜索（`deepseek-v4-flash`）。
  - 另有一套基于 Android 无障碍服务（`AmadeusOpsService`）与内置 `proot` + DSH 运行时的手机屏幕自动化能力（`MobileTool` 9 动作），属于手机特定重型功能。

### 3.2 四桶记忆系统与时间连续性（Ver2.0 重构核心）
- **存储层（`BrainStore.java`）**：单文件 SQLite（`amadeus-brain.db`），含 `events`、`memories`、`identity_doc`、`identity_versions`（保留 20 版快照防改坏）、`forgotten`（墓碑表防同步复活）、`outbox`、`meta`；采用主密钥包裹软件 AES-GCM 对正文列加密。
- **四桶不互借预算（`MemoryBudget.java`）**：
  - `FACTS`（上限 **1600 字**）：长期确认事实（`always:true` 或关键词触发，最多 8 条）。
  - `ACTIVE`（上限 **2600 字**）：`BrainRecall` 按时间坐标扫描本地 `events`（最近 6h 窗口 6–24 条、点名日期均匀取 14 条、前 3 天每天 3 条、关键词捞 8 条，单行限 160 字；最近 `RECENT_TURNS = 6` 轮随消息附带）。
  - `RECALL`（上限 **3600 字**）：`RecallBridge` + `MemoryLattice` + `DrawerIndex` 从离线语料检索原对话片段（安卓端使用 `bge-small-zh-v1.5` 95 MB ONNX 模型；Ver2.0 引入 `MemoryCue` 冷库暗号门控与 `MemoryLedger` 有效提及冷却）。
  - `CONTINUITY`（上限 **700 字**）：`BrainContinuity` 维护 4 项跨天状态：`tone`（0~1）、`mood`（-1~+1）采用 **12 小时半衰期**向中性衰减，午夜不清零，单轮变动 `<= 0.03`、单日上限 `<= 0.08`；`unfinished`（<=40 字，6h TTL）；`anchors`（最多 3 条、各 <=40 字）；主动搭话上限 `INITIATIVE_PER_DAY = 2` 次/天。

### 3.3 语音链路：ASR、情绪感知、声纹与 TTS
- **本地重型推理链（CardputerZero 不可直接照搬）**：
  - `LocalAsr.java` + `AsrModel.java`：打包 **228 MiB** `SenseVoice` int8 ONNX 模型，16 kHz 采集经 **90 Hz 一阶高通滤波 + 自适应 RMS 软噪声门** 后整句离线识别（固定 `zh` token 防短句误判日/韩语）。
  - `VoiceEmotion.java`：**158–188 MiB** `emotion2vec_plus_large` int8 ONNX，取 utterance 最后 4 秒（64000 采样点 / 199 帧）输出 8 类有效情绪 softmax + `<unk>`，超时 `1500 ms` 放弃。
  - `VoiceId.java` + `Fbank.java` + `Vad.java`：80 维 Fbank + CAM++ ONNX 说话人声纹确认 + 双门限能量 VAD。
- **云端语音合成双引擎（`FishBridge.java`, `FishTts.java`, `QwenTts.java`, `FishPlayer.java`）**：
  - **Fish Audio Live（`fish-direct`）**：RFC6455 WebSocket + 自写极简 `FishMsgpack` 编码，直连 `wss://api.fish.audio/v1/tts/live`，输出 **44.1 kHz PCM16LE 单声道**流式音频；句间复用同一长连接（空闲 `> 5 s` 发 ping 保活），按情感插入提示标签（如 `tsundere -> [playfully defensive, slightly annoyed]`，首句末加 `[softly, smiling]`）；预读流水线深度 `4`，上一句尾巴与下一句握手并行。
  - **Qwen TTS（`qwen-tts`）**：HTTPS POST 请求合成整句（`cosyvoice-*` 走 `/services/audio/tts/SpeechSynthesizer`，`qwen3-tts-*` 走 `/services/aigc/multimodal-generation/generation`），拉取 **24 kHz WAV** 写入同一播放轨道。
  - **网络诊断（`RouteCheck.java`）**：针对境内网络直连 Fish Audio 常见问题，提供 `DNS -> TCP:443 -> TLS` 三段式毫秒级逐项测速定位。

### 3.4 Live2D 舞台、表情状态机、背景与外设模式
- **10 种标准表情差分（`live2d.js`）**：`neutral`、`shy`、`shy2`、`joy`、`smile1`、`smile2`、`anger`、`sadness`、`unhappy`、`surprise`，将 40+ 个 `[EMO ...]` 语义标签折合映射到最近表情，每句发声时同步切换，结束后保留 `2500 ms` 再回 `neutral`。
- **口型同步（`speech-track.js` + `live2d.js`）**：音频播放电平驱动下巴开合 `ParamMouthOpenY`（上限 `0.78`，60 ms 上升 / 140 ms 闭合），结合日语元音开度表 `VOWEL_OPEN` 与嘴形表 `VOWEL_SHAPE` 驱动 `ParamMouthForm`。
- **视觉主题与背景（`amadeus-theme.css`, `mood-background.js`）**：
  - 标准 Amadeus 青黑科技配色：`#061116`（背景）、`#0A1D22`（面板）、`#D4F8EF`（主字）、`#248C7E`（高亮青）、`#FF9AA8`（怒/危）、`#FFD69A`（警）、`#91F0C1`（成）。
  - 三色数据雨背景（绿常态 / 红负价高唤醒 / 蓝负价低唤醒）+ 时段滤镜（`dawn/day/evening/night`）。
- **其他移动端特有模式**：床头陪睡模式（`BedsideBridge.java`：屏幕调暗、转屏、闹钟与极简 `NIGHT_NOTE`）、悬浮桌宠（`PetOverlayService.java`）、前景摄像头视频通话（`CameraBridge.java` + `CameraUplink.java` JPEG 采样）、晃动检测（`PresenceSensor`）、小米手表互联（`WearBridge`）。
