# CardputerZero 版 Amadeus 架构与功能裁剪方案（阶段 1 评审稿）

> **目标平台**：M5Stack CardputerZero（Raspberry Pi CM0 RP3A0 `aarch64` 4核 A53 @ 1 GHz、`512 MB LPDDR2`（Linux 可用约 `352 MB`）、`1.9" 320×170 ST7789v3` SPI LCD、46 键 `TCA8418` 矩阵键盘、`ES8389` + MEMS 麦 + `AW8737A` 1W 扬声器 + 3.5mm TRRS、可选 `IMX219` 8MP 相机、非 `root` 运行）。  
> **参考工程**：[`cp0-ngspice`](https://github.com/LilMonsterOvO/CardputerZero-PocketSpice)（真机实测通过的 `/dev/fb_lcd` + `evdev` + `.deb` 架构）、[`CardputerZero-AppBuilder`](https://github.com/CardputerZero/CardputerZero-AppBuilder)（`czdev` 上架规范）、[`UPSTREAM_ANALYSIS.md`](UPSTREAM_ANALYSIS.md)。

---

## 1. 上游功能保留 / 裁剪 / 重构全景矩阵

| 模块 | `Amadeus-mobile` 原方案 | CardputerZero 约束评估 | 本工程裁剪与重构方案 |
| :--- | :--- | :--- | :--- |
| **本地 ASR / 情绪 / 声纹 / 嵌入 ONNX 模型** | SenseVoice (228 MiB) + emotion2vec (188 MiB) + BGE-small-zh (95 MiB) + CAM++ | **硬阻塞**：512 MB RAM（可用 ~352 MB）与 1 GHz A53 必触发 OOM 与严重卡顿 | **彻底裁剪本地重模型**；语音转文字改为可配置远端 API（Whisper 兼容端点 / 自建电脑端 `/mobile/asr`）；语义检索替换为 **SQLite FTS5 + 词元重排**（`< 2 MB` RAM） |
| **LLM 对话 + 语言锁 + 思考门控** | 直连 OpenAI 兼容 `/v1/chat/completions` SSE + `ThinkingPolicy` + `LANGUAGE_LOCK` | 完全可行，网络纯文本流量极小，CPU/内存开销 `< 5 MB` | **完整保留**：OpenAI 兼容流式 SSE、`ThinkingPolicy` 省延迟、`[EMO]`/`[ZH]` 双语流式解析、`web_search`（可选） |
| **四桶记忆 + 时间连续性** | SQLite + 四桶（1600/2600/3600/700）+ 12h 半衰期连续性 + 墓碑表 | SQLite 在 CM0 上轻量高效，移除 Android Keystore 硬件加解密瓶颈 | **完整保留架构**：`$HOME/.config/cp0-amadeus/brain.db`（SQLite WAL + FTS5），支持 4 桶预算控制与跨天连续性 |
| **TTS 语音合成** | Fish Audio Live WSS (44.1k PCM16) + 千问 Qwen TTS (24k WAV) + 桌面端代理 | CM0 内存可轻松缓冲单句 PCM（24k/44.1k 单句 1~3 MB） | **保留双引擎直连 + 扩展轻后端**：原生实现 Fish Audio Live WSS & Qwen TTS HTTP，并开放自定义 OpenAI `/v1/audio/speech` 或桌面代理；**内置可选降级音调提示音** |
| **Live2D + 14 MB 背景视频** | WebView + PIXI.js + Live2D Cubism SDK + 4 路 MP4 循环视频 | **不可行**：CM0 无 GPU（仅 Mesa swrast）、512 MB 禁不起 WebView/Chromium，且无官方 Live2D 版权 | **重构为原生轻舞台**：基于 `320×170` RGB565 的 **程序化数据雨网格背景 + 10 表情差分立绘槽 + 音频电平口型开合（3 帧）+ 眨眼动画**，默认内置无版权科幻终端风格 |
| **桌面配对模式** | 局域网扫描/配对电脑 `17777` | 可行且能进一步给掌机减负 | **保留为可选模式**：默认独立模式（连 Wi-Fi 直连 LLM/TTS/STT），设置页支持一键切换配对桌面端 |
| **手机专属重功能** | 无障碍自动操作 (`AmadeusOpsService`) + `proot`/DSH + 小米手表 + 系统日历/围栏 + 悬浮窗 + 屏幕共享 | 掌机非手机系统，无 Android 服务与触屏桌宠需求 | **一期全部裁剪**；仅保留“时间与本地状态感知”及可选的“床头时钟/低背光模式” |
| **视觉/相机识物** | `CameraUplink` 前置实时上传 | `CardputerZero-Lite` 无 `IMX219` 相机，连续抓帧耗电高热 | **二期可选扩展**：运行期探测 `/dev/video*` 或 `libcamera`，由快捷键触发单张拍照送 Vision LLM |

---

## 2. 核心技术决策点对比与推荐方案（待确认）

### 决策点 A：子工程命名与软件标识
- **建议目录**：`D:\ALLproject\CardputerZero\cp0-amadeus`
- **建议 `app-builder.json` 标识**：
  - `package_name`: `cp0-amadeus`
  - `bin_name`: `cp0-amadeus`
  - `app_name`: `Amadeus Zero`（中文商店标题：`Amadeus 掌上终端`）
  - `share_code`: `AMAD`（上架前核对官方商店是否占用）
- **待您确认**：是否采用 `cp0-amadeus` 目录与 `Amadeus Zero` 展示名？

---

### 决策点 B：UI 与应用技术栈选择（Python + Pygame/SDL2 vs C++ / LVGL）

| 评估维度 | 方案 1：Python 3 + Pygame/SDL2（推荐） | 方案 2：C++17 + LVGL v9.2.2 / SDL2 |
| :--- | :--- | :--- |
| **渲染与键码底座** | **直接复用 `cp0-ngspice` 真机验证代码**：`fb_backend.py`（`/dev/fb_lcd` RGB565 + `tca8418c` `evdev` + `select()` 阻塞空载 ~0% CPU）与 `fonts.py`（`NotoSansCJK` + LRU 字形缓存） | 需基于 `AppBuilder/examples/LVGL_HelloWorld` 重写：`tca8418c` 多键映射、中文 CJK 字体切片/FreeType 接入、PNG Alpha 混叠、以及绕开 ARM `.S` 汇编问题 |
| **内存占用（512 MB 防线）** | 参考 `cp0-ngspice` 真机实测（含 Pygame + NumPy + libngspice）：**RSS `33.7–42 MB`**（仅占可用内存 ~11%）；本应用无 libngspice，预计常态 **`28–45 MB`** | 裸原生进程极轻：**RSS `8–18 MB`**，但音频流缓冲与立绘缓存仍占 ~5–10 MB |
| **冷启动速度** | ~`1.2–1.8 s`（Python + Pygame + SQLite 初始化） | ~`0.2–0.5 s` |
| **音频采集与流式播放** | Python 调用 `pyalsaaudio` 或轻量 C helper / `aplay`/`arecord` 子进程管道 + `numpy` 算实时音量包络做口型，兼容 `ES8389` 与单双声道自适应 | 原生链接 `libasound2` (`alsa/asoundlib.h`)，控制粒度最细，但需手写环形缓冲区、WAV/PCM 解析与线程同步 |
| **AI/网络协议栈成本** | 标准库 `sqlite3` + `ssl`/`http.client` + 轻量化 WebSocket/MessagePack（或 `websockets` + `msgpack` Debian 包），SSE 流式、JSON、Prompt 组装与单元测试极快 | 需在 CMake 中引入并交叉编译 `libcurl` + `libwebsockets` + `nlohmann/json` + `msgpack-c` + `sqlite3`，调试周期增加 3~4 倍 |
| **PC 桌面仿真体验** | Windows / Linux 同套源码直接弹窗 `320×170`（可 3x 放大至 `960×510`）运行与自动化截图 | Windows 下需额外维护 SDL2/LVGL 模拟构建链或依赖 Docker `arm64` 编译 |

> **推荐结论**：选 **方案 1（Python 3 + Pygame/SDL2 + 原生 `/dev/fb_lcd`/`evdev`）**。它已在 `cp0-ngspice` 上真机验证过全部图形/键码/字体/打包路径，内存余量充裕（< 45 MB vs 352 MB 可用），能把精力集中在打磨《命运石之门 0》通话体验与语音稳定性上。若仅音频部分有极低延迟需求，可在 Stage 3 补充 `< 100` 行 `libasound2` C 小辅助库或 `pyalsaaudio`。

---

### 决策点 C：`320×170` 小屏布局与 46 键交互设计

严格遵循 `cp0-keys` 规范与 `amadeus-theme.css` 青黑科技调色板（`#061116` 底、`#0A1D22` 面板、`#D4F8EF` 字、`#248C7E` 青光高亮、`#FF9AA8` 警告红、`#91F0C1` 状态绿）：

#### 1. 屏幕分区设计（`320×170`，非输入态与通话态）
```text
+---------------------------------------------------------------+ Y=0
| [AMADEUS :: KURISU]         [● CLOUD] [♪ FISH] [BAT/NET]       | 状态顶栏 (16px)
+--------------------+------------------------------------------+ Y=16
|                    |  > 牧瀬紅莉栖                             |
|   立绘 / 通话窗     |  "别误会，我只是刚好在检查记忆日志         |
|   (96 × 126 px)    |   而已……所以你到底要说什么？"             | 主舞台区 (126px)
|  [数据雨网格底]     |                                          |
|  [10表情+3帧口型]   |  [录音波形条 / 打字输入框 / 流式打字机]   |
+--------------------+------------------------------------------+ Y=142
|  4:说话   |  5:打字   |  6:记忆   |  7:床头   |  8:设置          | 底栏快捷键 (28px)
|    |         |           |           |           |             | 短竖线对齐 X=49,105,161,217,273
+---------------------------------------------------------------+ Y=170
```

- **底栏 `4~8` 键视觉映射（对齐 `cp0-keys` 规范）**：图标/文字中心严格对齐 `X = 49, 105, 161, 217, 273`、`Y = 153`，底部绘制短竖线指向实体数字键 `4~8`。
- **5 个主视图页签**：
  - `4` **通话（CALL）**：核心《命运石之门 0》通话界面（立绘差分 + 数据雨网格 + 实时打字机字幕气泡 + 音频电平波形）。
  - `5` **对话流 / 输入（CHAT）**：多轮历史消息卷轴视图，支持 `F/X` 上下滚动与按 `ENTER` 弹出文字输入框；按 `Z/C` 可切换查看 `[ZH]` 与 `[JA]` 原文。
  - `6` **记忆（MEM）**：展示四桶实时字符占用进度条（`事实 / 活跃 / 召回 / 连续性`）、情绪/语气趋势值（`tone` / `mood`）、最近锚点与确认事实列表（支持按键删除单条记忆）。
  - `7` **床头 / 专注（SLEEP）**：低功耗高对比大时钟 + 当前情绪微光指示 + 一键切换 `NIGHT_NOTE` 短句模式，可联动 `M5IOE1`（如用户权限允许或背光策略）或纯软件压暗画面。
  - `8` **设置与诊断（SYS）**：LLM 地址/模型/Key 状态、TTS 引擎切换（`Fish / Qwen / 静音`）、STT 引擎切换（`Whisper API / 电脑端 / 纯键盘`）、`DNS->TCP->TLS` 三段连通性自检（复刻 `RouteCheck`）、语言及皮肤包切换。

#### 2. 46 键操作与文字输入设计
- **非文本输入态（直接操作，免按 `fn`）**：
  - `F / Z / X / C`：上 / 左 / 下 / 右（切换页签内容、滚动对话历史、调节菜单项）。
  - `SPACE`（或 `4` 键在通话页）：**Push-to-Talk（按住说话，松开自动发送）**，同时支持 `T` 键切为 **“点按开始 / 再按结束”** 锁存模式（避免单手长按不便，并兼容万一 `evdev` 某些组合键释放行为差异）。
  - `ENTER`：唤起底部单行文字输入框。
  - `M`：打断当前语音朗读（“别说了”）。
  - `ESC`：短按退回主通话舞台 / 取消当前录音或输入；长按退出应用回 APPLaunch HOME。
  - `fn + H`：呼出/关闭快捷键帮助浮层；`fn + J`：截屏保存 `320×170` PNG 至 `~/Pictures/Amadeus/`（兼容 `AppBuilder` 商店截图收集）；`fn + U/I` 调亮度，`fn + A/S/D` 调音量。
- **中文文本输入解法（关键体验点，待您确认偏好）**：
  - CardputerZero 46 键实体键盘原生无桌面 IBus/Fcitx 输入法框架，在输入态直接录入英文/数字无障碍，但中文交流需二选一或组合：
    1. **语音优先（STT）**：用 MEMS 麦按住说中文，远端 STT 转文字直接发送（最贴合 Amadeus 设定且最快）。
    2. **内置超轻全拼/双拼候选条（~500 KB 词库 JSON/SQLite）**：输入 `nihao` 在底栏上方弹出 `1:你好 2:拟好 ...` 候选条，按数字键选词；也可叠加 **局域网手机扫码 Web 输入框**（掌机起一个极简本地 HTTP 小页面，手机打长文直接推送到掌机输入框）。

---

### 决策点 D：语音 / AI 链路、立绘来源与开源协议边界

1. **AI 与语音配置模式（不内置密钥，全部存在 `$HOME/.config/cp0-amadeus/config.json`）**：
   - **选项 D1（推荐：独立云端直连 + 可选电脑端代理）**：
     - LLM：任意 OpenAI 兼容端点（DeepSeek / 通义 / SiliconFlow / 自建服务）。
     - STT：支持 OpenAI 兼容 `/v1/audio/transcriptions`（如 Groq Whisper、SiliconFlow SenseVoice、或自建局域网服务）+ 纯键盘回退。
     - TTS：原生直连 `Fish Audio Live WSS` 与 `Qwen TTS`，并兼容标准 OpenAI `/v1/audio/speech`（方便用户接自建 Edge-TTS / GPT-SoVITS / Fish 本地网关）。
   - **选项 D2（仅电脑伴侣终端）**：
     - 掌机只做轻量端，所有对话/记忆/STT/TTS 均转发至原版桌面端 `http://<PC_IP>:17777`（依赖电脑始终开机且同一局域网）。
   - **推荐**：以 **D1 为主、D2 为可配置模式**，拔掉电脑也能独立带出门对话。

2. **立绘与音效资源方式（严格遵守版权边界）**：
   - **方式 L1（默认内置，随 `.deb` 分发）**：开源原创《命运石之门 0》风格科幻通讯 UI（矢量/像素 Amadeus 徽章、动态语音波形圆环/频谱柱、情绪色调矩阵网格，零版权纠纷，包体积 `< 2 MB`）。
   - **方式 L2（用户自导入立绘差分包）**：支持用户自行将已获取授权的 PNG 差分图集放入 `$HOME/.config/cp0-amadeus/packs/<name>/`（附带 `pack.json` 映射 10 种表情与 3 帧口型），应用启动时自动缩放缓存至 `320×170` 适配窗口并自动生效。

3. **开源许可策略（AGPL-3.0 合规）**：
   - **协议路径 P1（Clean-Room 重写，推荐 MIT 或 Apache-2.0）**：仅参考 `Amadeus-mobile` 的架构设计文档与公开 API 协议（OpenAI/Fish/Qwen），**不复制任何上游 `.java`/`.js`/`persona/*.txt` 源码**，人设 Prompt 与代码完全独立编写（且允许用户导入自定义人设文件）。
   - **协议路径 P2（直接复用上游 Prompt/部分逻辑，整体采用 AGPL-3.0）**：若希望 1:1 保留上游 `persona/zh.txt` 及完全一致的 Prompt 模板/标签规则，则本仓库须明确采用 **AGPL-3.0** 协议开源并标注上游归属。

---

### 决策点 E：外设适配与 `app-builder.json` 权限声明

1. **音频硬件（`ES8389` + MEMS 麦 + `AW8737A` 1W 扬声器 / 3.5mm TRRS）**：
   - **半双工交互防自激（一期必选）**：CardputerZero 的 MEMS 麦与 `AW8737A` 扬声器距离极近，硬件无独立 DSP 回声消除芯片；若像手机那样在扬声器外放时持续全双工监听“插话”，极易形成自说自听死循环。因此**一期采用 Push-to-Talk（按键说话）+ 播放时自动静默麦克风，按 `M` 随时打断**；插 3.5mm 耳机（`HP_DET=G17`）时可后续开放手动免提模式。
   - **ALSA 采样率适配**：Stage 3 上机第一时间用 `arecord -l` / `aplay -l` 验证 `ES8389` 默认卡与支持采样率（`16 kHz` / `44.1 kHz` / `48 kHz`），在音频层内置轻量线性/NumPy 重采样，确保无论是 Fish `44.1 kHz` 还是 Qwen `24 kHz` 均不破音、不报 `Invalid sample rate`。

2. **`IMX219` 8MP 相机（拍照识物对话）**：
   - 由于 `CardputerZero-Lite (C155)` 无相机、标准版/`v1.0` 有 `IMX219`，**建议一期专注文本+语音+记忆闭环，将 `IMX219` “按快捷键拍一帧识物对话”列入二期扩展**。一期先在系统诊断中探测摄像头节点存在性。

3. **`app-builder.json` 权限与非 `root` 规范**：
   - `store.permissions`（7 项必填布尔值）：
     ```json
     {
       "camera": false,
       "microphone": true,
       "imu": false,
       "network": true,
       "additional_hardware": false,
       "background_service": false,
       "external_display": false
     }
     ```
   - 若用户要求真机自启后台或闹钟常驻，必须以普通用户级 `systemd --user` 或按需启动运行，**严禁 `root` 运行**。

---

## 3. 分期开发与真机验证路线

- **阶段 1（已完成，等待拍板）**：OPKS 建卡 + 上游源码拆解 + `cp0-amadeus` 目录规划 + 提交本裁剪方案。
- **阶段 2（核心实现与 PC 仿真）**：
  1. 搭建 `320×170` Amadeus UI（可复用于 PC 窗口 `3x` 仿真与无头截图测试）及 46 键/拼音输入条；
  2. 实现 SQLite 四桶记忆引擎（`1600/2600/3600/700` + `BrainContinuity` 12h 衰减 + FTS5 召回）与人设导入；
  3. 实现 LLM SSE 流式客户端（含 `ThinkingPolicy` 与 `[EMO]`/`[ZH]` 解析）、Fish Audio Live WSS / Qwen TTS 客户端、Whisper 兼容 STT 与桌面代理适配层；
  4. 编写核心单元测试（记忆分桶、连续性衰减、标签流式切分、RSS 内存上限守护）并在 PC 上跑通端到端对话模拟。
- **阶段 3（真机联调、音频实测与 `.deb` 上架）**：
  1. Wi-Fi SSH 部署至 CardputerZero 真机，实测 `/dev/fb_lcd` RGB565 刷新、`tca8418c` `evdev` 长按/松开键码（确认 PTT 可靠性）、`ES8389` 录音与 `AW8737A`/耳机播放音质及采样率；
  2. 真机压测全链路峰值 RSS（目标 `< 60 MB`）、网络断线超时恢复与 10+ 轮连续语音对话；
  3. 制作原创 `256×256` / `100×100` 图标与 `320×170` 截图，完成 `packaging/build_deb.sh`、`app-builder.json` 与 `czdev` 预检验证（并按 `cp0-submit` 要求准备真机演示视频）。

---

## 4. 请您拍板的 6 个关键问题

1. **子工程命名**：是否确认使用 `D:\ALLproject\CardputerZero\cp0-amadeus`（包名 `cp0-amadeus`、展示名 `Amadeus Zero`）？
2. **技术栈**：是否同意采用 **Python 3 + Pygame/SDL2（复用 `cp0-ngspice` 底座）**？还是坚持使用 C++/LVGL？
3. **文字输入辅助**：在 46 键语音（STT）+ 英文直接输入之外，是否需要在 Stage 2 内置 **轻量拼音候选条** 和/或 **局域网手机扫码 Web 输入助推**？
4. **AI 与语音后端**：一期以 **独立直连模式（OpenAI 兼容 LLM + Fish/Qwen TTS + Whisper 兼容 STT）为主、兼容桌面端代理**，是否符合您的预期？您手头目前倾向用哪几家接口（如 DeepSeek + Fish Audio / 千问）？
5. **立绘与协议选择**：同意 **不内置版权素材（内置原创科幻终端皮肤 + 支持用户自备差分图集包）** 吗？开源协议您希望采用 **Clean-Room MIT**，还是 **直接兼容上游 Prompt 逻辑并采用 AGPL-3.0**？
6. **相机功能排期**：同意将 **`IMX219` 拍照识物放二期扩展**（一期先打通语音、记忆与对话闭环）吗？
