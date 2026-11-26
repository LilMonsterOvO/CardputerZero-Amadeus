# Amadeus Zero (`cp0-amadeus`) 用户使用手册

> 适用设备：M5Stack CardputerZero（CM0 `arm64` / `512 MB RAM` / `320×170` LCD / `cp0-keys` 46 键 / `ES8389` 音频）与 Windows / Linux 桌面仿真。

---

## 1. 46 键快捷键与操作指南（`cp0-keys`）

| 按键 | 功能说明 |
| :--- | :--- |
| **`4` ~ `8`** | 底部 5 键功能栏：`4:通话/说话`、`5:对话/输入`、`6:记忆`、`7:床头/睡前轻声`、`8:设置` |
| **`F / Z / X / C`** 或方向键 | **上 / 左 / 下 / 右** 导航列表、翻阅对话历史、切换开关/引擎枚举项 |
| **`SPACE`（空格）** | 通话页 / 床头页 **按住说话，松开发送**（半双工录音，录音前自动停止播音防回声） |
| **`T`** | 在通话页切换麦克风模式：**按住说话（Hold）** / **点按开关（Toggle）** |
| **`ENTER`（回车）** | 通话/对话/床头页唤起 **文字输入框**（支持拼音/英文）；设置页确认编辑/执行检测 |
| **`TAB`** | 在输入框内切换 **离线拼音候选条** 与 **英文直输**（按 `1~5` 选候选字） |
| **`L`** | 一键实时切换界面语言：**简体中文 ↔ English** 并自动保存 |
| **`M`** | 立即静音并打断当前语音播放 |
| **`fn + H`（或 `H`）** | 打开 / 关闭快捷键说明浮层 |
| **`fn + J`（或 `J` / `F12`）** | 保存当前 `320×170` PNG 截图至 `~/Pictures/Amadeus/` |
| **`BACKSPACE`** | 记忆页（`6:记忆`）删除当前选中的长期事实（并记入防复活墓碑表） |
| **`ESC`** | 取消录音/关闭浮层 → 返回通话主屏 → 退出应用回到 `APPLaunch` |

---

## 2. 五大界面功能说明

1. **`4:通话 (CALL)`**：320×170 主舞台，含实时数据雨情绪背景、牧濑红莉栖 10 态表情与口型同步、流式字幕气泡、底部音频波形与状态栏。
2. **`5:对话 (CHAT)`**：翻阅历史对话记录；按 **`Z / C`** 切换“仅显示译文”与“原文 + 译文”。
3. **`6:记忆 (MEM)`**：查看四桶不互借预算（`事实 1600 / 活跃 2600 / 召回 3600 / 连续性 700`）、12 小时半衰期连续性语气/情绪分值与长期确认事实。
4. **`7:床头 (SLEEP / BED)`**：大号数字时钟与最后一句台词夜聊屏；再按 **`7`** 可开关 **`睡前轻声`**（开启后大模型回复更轻更短，1~2 句且不连环追问）；支持直接按 `SPACE` 或 `ENTER` 互动。
5. **`8:设置 (SYS)`**：调整运行模式、界面语言（中文/English）、语音模式（中文直说 / 日语音+中字幕）、人设语言、LLM/TTS/STT 供应商及连通性一键体检（`R` 或 `ENTER`）。

- **右上角状态栏含义**：`大脑厂商 | 语音引擎 | 进程物理内存`，例如 `QW|QWEN|48M` 表示对话走千问、语音走千问、当前占用 `48 MB` 内存；绿色代表大模型 Key 已就绪，橙黄代表未配大模型 Key。

---

## 3. 配置 API（免掌机端手输长 Key）

掌机小键盘输入 `sk-...` 长密钥非常繁琐，强烈建议在电脑上通过加密 SSH 一键写入：

### 方式一：极简「阿里云百炼千问」单 Key 全包方案（推荐）
在 [阿里云百炼](https://bailian.console.aliyun.com/) 获取 **1 个 API Key** 并开通以下模型权限，即可同时跑通对话、语音识别与语音合成：
- **对话大脑 (LLM)**：`qwen-plus`
- **语音识别 (STT)**：`qwen3-asr-flash`
- **语音合成 (TTS)**：`qwen3-tts-flash`（内置 `Cherry` 音色开箱即用；如需自定义角色音色，选用 `qwen3-tts-vc-2026-01-22` + `qwen-voice-enrollment`）

在电脑仓库目录运行向导脚本，全程不落盘保存明文：
```powershell
.\scripts\push_config.ps1
```
按提示选择 `[1] 仅千问一个 Key 全包` 粘贴百炼 Key，脚本会经 SSH 自动写入掌机 `/home/pi/.config/cp0-amadeus/config.json` 并运行外网诊断。

### 方式二：DeepSeek 对话 + 千问语音/识别双 Key 方案
若习惯用 `deepseek-chat` 对话，运行 `.\scripts\push_config.ps1` 时选 `[2]` 分别输入 DeepSeek Key 与百炼千问 Key 即可。

### 方式三：复刻专属角色音色（5~60 秒干声）
准备一段 5~60 秒清晰单人声 `.wav` / `.mp3`：
```bash
export QWEN_API_KEY="sk-你的百炼Key"
cp0-amadeus qwen-clone-voice ./kurisu_5s.wav --name kurisu --apply
```
程序会调用 `qwen-voice-enrollment` 注册专属 `voice_id`，并自动绑定 `qwen3-tts-vc-2026-01-22` 写入配置。

---

## 4. 局域网手机辅助输入 & 自定义立绘包

- **手机浏览器打字**：掌机启动后若在设置里启用了 Web 输入，手机同 Wi-Fi 访问设置页底部显示的 `http://<掌机IP>:18765`，即可用手机大键盘直接向红莉栖发送长文本并查看最近 8 轮记录。
- **自定义差分立绘包**：参考 [assets/README.md](../assets/README.md) 准备透明背景 PNG（如 `neutral.png`、`shy2.png`、`joy_mouth1.png`、`joy_mouth2.png`、`neutral_blink.png`），用 `python -m scripts.import_pack <目录> --name custom` 导入并在设置里切换包名。

---

## 5. 512 MB 内存防线与常用 CLI

- 掌机实测 Linux 可用内存约 `352 MB`，`cp0-amadeus` 采用 SQLite FTS5 二元索引替代百兆级本地向量模型，常驻内存稳定控制在 **`36~60 MB RSS`**。
- 严格遵循 CardputerZero 非 `root` 规范，普通 `pi` 权限通过 `PipeWire (pw-cat)` 播音、`arecord -D plughw:1,0` 录麦。
- 常用终端命令：
  - `cp0-amadeus status`：查看就绪状态、记忆统计与内存 RSS
  - `cp0-amadeus doctor`：三段式检查 DNS / TCP / TLS 连通耗时
  - `cp0-amadeus set-config --preset qwen --speech-lang zh`：切换配置预设与语言模式
  - `cp0-amadeus fact-add <key> <value>` / `fact-list` / `fact-forget <key>`：管理长期记忆事实
