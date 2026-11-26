<div align="center">
  <img src="assets/icon_256.png" width="128" alt="Amadeus Zero Icon" />
  <h1>Amadeus Zero (<code>cp0-amadeus</code>)</h1>
  <p><strong>Handheld <em>Steins;Gate 0</em> Amadeus AI Companion for M5Stack CardputerZero</strong></p>
  <p><a href="README.md">简体中文</a> ｜ English</p>
</div>

---

## Overview

**Amadeus Zero (`cp0-amadeus`)** ports the core interaction loop, 4-bucket non-borrowing memory, and voice pipeline of [`kirina77/Amadeus-mobile`](https://github.com/kirina77/Amadeus-mobile) (`Ver2.0` / **AGPL-3.0**) to **M5Stack CardputerZero** (`arm64` CM0 RP3A0 / `512 MB RAM` / `320×170` RGB565 LCD / 46-key matrix / `ES8389` audio codec + MEMS mic).

- **Authentic `320×170` Amadeus Stage**: Dark abyssal teal-cyan HUD, mood-reactive digital rain, 10-expression state machine, natural eye blinks, and audio RMS lip-sync (`45–60 MB` live RSS, `< 12%` of available system RAM).
- **4-Bucket Non-Borrowing Memory (`SQLite WAL + FTS5`)**: Preserves the upstream `Facts (1600) / Active (2600) / Recall (3600) / Continuity (700)` budgets, 12-hour half-life tone/mood continuity, fact tombstones, 20-revision persona rollback, and `ThinkingPolicy` gating.
- **Full Bilingual UI Switching (`ZH` / `EN`)**: Press **`L`** anytime (or select `UI Language` in `SYS`) to toggle the entire interface between English and Simplified Chinese, with matching `zh.txt` / `en.txt` / `ja.txt` persona bundles.
- **One-Key Cloud AI Pipeline + SSH Provisioning**: Supports **single-key Alibaba Cloud DashScope** (`qwen-plus` LLM + `qwen3-asr-flash` STT + `qwen3-tts-flash` / custom voice-cloned `qwen3-tts-vc`), **DeepSeek SSE**, **Fish Audio Live WSS + MessagePack**, OpenAI `/v1/audio/*`, and Desktop Companion mode — plus [`scripts/push_config.ps1`](scripts/push_config.ps1) to push API keys from PC over encrypted SSH stdin without typing on the handheld.

---

## `320×170` Hardware Screenshots

| Call Stage (ZH) | Call Stage (EN) | Chat & Bilingual Subs |
| :---: | :---: | :---: |
| ![Call ZH](screenshots/01_call.png) | ![Call EN](screenshots/01_call_en.png) | ![Chat](screenshots/02_chat.png) |

| 4-Bucket Memory | Bedside Night Clock | Settings (EN) |
| :---: | :---: | :---: |
| ![Memory](screenshots/03_mem.png) | ![Sleep](screenshots/04_sleep.png) | ![Settings EN](screenshots/05_sys_en.png) |

---

## Quick Controls (`cp0-keys` 46-Key Layout)

| Keys | Function |
| :--- | :--- |
| **`4 ~ 8`** | Bottom bar: `4:CALL/TALK`, `5:CHAT/TYPE`, `6:MEM`, `7:BED/NIGHT`, `8:SYS` |
| **`F / Z / X / C`** or Arrows | Up / Left / Down / Right navigation |
| **`SPACE`** | Hold to Talk (`PTT`), release to transcribe & reply (`T` toggles Hold/Tap mode) |
| **`ENTER`** | Open text input overlay (`TAB` switches offline Pinyin / English) or confirm setting |
| **`L`** | Switch UI language live (**简体中文 ↔ English**) |
| **`M`** | Stop / mute current voice playback |
| **`fn + H` / `fn + J`** | Help overlay / Save `320×170` PNG screenshot to `~/Pictures/Amadeus/` |
| **`ESC`** | Cancel capture / Back to Call stage / Exit to `APPLaunch` |

Full guides: [English User Manual](docs/USER_MANUAL_EN.md) ｜ [中文用户手册](docs/USER_MANUAL_ZH.md)

---

## Installation & Quick Start

### On CardputerZero
1. Install from **CardputerZero AppStore** (`Amadeus Zero` / share code **`AMAD`**), or build locally on `arm64` Debian:
   ```bash
   bash packaging/build_deb.sh
   sudo dpkg -i dist/cp0-amadeus_0.2.0-1_arm64.deb
   ```
2. Push your API Key from Windows PC over SSH (zero plaintext stored on disk):
   ```powershell
   .\scripts\push_config.ps1
   ```
3. Optional 5–60s custom character voice cloning on DashScope:
   ```bash
   cp0-amadeus qwen-clone-voice ./sample_5s.wav --name kurisu --apply
   ```

### PC Desktop Simulation & Tests
```powershell
$env:QWEN_API_KEY = "sk-your-dashscope-key"
.\scripts\run_desktop.ps1

# Headless checks & full 14+ unit test suite
python -m cp0_amadeus.cli status
python -m cp0_amadeus.cli doctor
python -m unittest discover -s tests -v
```

---

## License

Licensed under **AGPL-3.0** following upstream [`kirina77/Amadeus-mobile`](https://github.com/kirina77/Amadeus-mobile) — see [LICENSE](LICENSE).
