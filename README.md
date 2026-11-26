<div align="center">
  <img src="assets/icon_256.png" width="128" alt="Amadeus Zero Icon" />
  <h1>Amadeus Zero (<code>cp0-amadeus</code>)</h1>
  <p><strong>专为 M5Stack CardputerZero 打造的《命运石之门 0》Amadeus 掌上 AI 伙伴</strong></p>
  <p>简体中文 ｜ <a href="README_EN.md">English</a></p>
</div>

---

## 核心特性

1. **《命运石之门 0》320×170 通话舞台与自定义图标**
   - 原创融合 Amadeus `A` 徽章与红色双螺旋的桌面/商店图标（`assets/icon_256.png` & `icon_100.png`）。
   - 青黑科技配色（`#061116` / `#0A1D22` / `#D4F8EF` / `#248C7E`）、情绪色调数据雨背景、10 种表情差分与口型/眨眼动画。
   - **一键中英文界面切换**：随时按 **`L`** 键或在设置页切换 **简体中文 ↔ English**（完整手册见 [中文用户手册](docs/USER_MANUAL_ZH.md) ｜ [English User Manual](docs/USER_MANUAL_EN.md)）。
2. **四桶不互借记忆 + 12h 连续性（SQLite WAL + FTS5）**
   - 1:1 移植 `MemoryBudget`（`事实 1600 / 活跃 2600 / 召回 3600 / 连续性 700` 字符不互借）与 `BrainContinuity`（12 小时半衰期情绪/语气衰减、日步长限幅、墓碑表防复活、20 版人格快照回滚）。
   - 常驻物理内存仅约 **`36~50 MB RSS`**，稳守 CardputerZero 512 MB 内存防线。
3. **百炼千问单 Key 全包 + DeepSeek / Fish + SSH 一键传 Key**
   - 支持 **阿里云百炼单 Key 全包**（`qwen-plus` 对话 + `qwen3-asr-flash` 识别 + `qwen3-tts-flash` / `qwen3-tts-vc` 自定义音色复刻）、**DeepSeek SSE**、**Fish Audio Live WSS**、OpenAI `/v1/audio/*` 及桌面代理。
   - 提供电脑端 [`scripts/push_config.ps1`](scripts/push_config.ps1)，加密 SSH 直填长 API Key（零明文落盘）；并支持 **按住 `SPACE` 说话**、**内置离线拼音候选条** 与 **局域网手机 Web 输入助手**（`http://<掌机IP>:18765`）。

---

## 真机 `320×170` 界面截图

| 中文通话舞台 | English Call Stage | 对话记录与双语字幕 |
| :---: | :---: | :---: |
| ![Call ZH](screenshots/01_call.png) | ![Call EN](screenshots/01_call_en.png) | ![Chat](screenshots/02_chat.png) |

| 四桶记忆与连续性 | 床头睡前时钟 | English Settings |
| :---: | :---: | :---: |
| ![Memory](screenshots/03_mem.png) | ![Sleep](screenshots/04_sleep.png) | ![Settings EN](screenshots/05_sys_en.png) |

---

## 快速安装与使用

### CardputerZero 掌机端
1. 通过 **CardputerZero AppStore** 搜索 **`Amadeus Zero`** 或输入分享码 **`AMAD`** 安装，或在本仓打包 `.deb` 安装：
   ```bash
   bash packaging/build_deb.sh
   sudo dpkg -i dist/cp0-amadeus_0.2.0-1_arm64.deb
   ```
2. 电脑通过加密 SSH 一键推入 API Key（全程不落盘明文）：
   ```powershell
   .\scripts\push_config.ps1
   ```
3. 可选：5~60 秒干净干声一键复刻专属角色音色（写入 `~/.config/cp0-amadeus`）：
   ```bash
   cp0-amadeus qwen-clone-voice ./kurisu_5s.wav --name kurisu --apply
   ```

### PC 桌面仿真与命令行测试
```powershell
$env:QWEN_API_KEY = "sk-你的百炼千问Key"
.\scripts\run_desktop.ps1

python -m cp0_amadeus.cli status
python -m cp0_amadeus.cli doctor
python -m cp0_amadeus.cli export-screenshots --out screenshots
python -m unittest discover -s tests -v
```

## 许可证

遵循上游 [`kirina77/Amadeus-mobile`](https://github.com/kirina77/Amadeus-mobile) 协议，采用 **AGPL-3.0** 开源（见 [LICENSE](LICENSE)）。
