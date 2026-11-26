# Amadeus Zero (`cp0-amadeus`) User Manual

> Target Hardware: **M5Stack CardputerZero** (CM0 `arm64`, `512 MB RAM`, `320×170` RGB565 LCD, `cp0-keys` 46-key matrix, `ES8389` audio) & Windows/Linux desktop simulation.

---

## 1. Key Controls (`cp0-keys` 46-Key Layout)

| Key | Action |
| :--- | :--- |
| **`4` ~ `8`** | Bottom 5 action bar buttons: `4:CALL/TALK`, `5:CHAT/TYPE`, `6:MEM`, `7:BED/NIGHT`, `8:SYS` |
| **`F / Z / X / C`** or Arrows | **Up / Left / Down / Right** navigation, scroll history, cycle settings |
| **`SPACE`** | On `CALL` or `BED` screen: **Hold to Talk, Release to Send** (half-duplex mic capture) |
| **`T`** | On `CALL` screen: toggle Push-to-Talk mode between **Hold** and **Toggle** |
| **`ENTER`** | Open text input overlay (`CALL`/`CHAT`/`BED`), or edit/run selected setting (`SYS`) |
| **`TAB`** | Inside text box: switch between **Offline Pinyin IME** and **English** typing |
| **`L`** | Toggle UI language live between **English** and **简体中文** (saved automatically) |
| **`M`** | Immediately mute and interrupt current TTS playback |
| **`fn + H` (or `H`)** | Show / hide the shortcut quick-reference overlay |
| **`fn + J` (or `J` / `F12`)** | Save a crisp `320×170` PNG screenshot to `~/Pictures/Amadeus/` |
| **`BACKSPACE`** | On `MEM` screen: forget the selected long-term fact (tombstoned to avoid resurrection) |
| **`ESC`** | Cancel recording / close overlay → return to `CALL` → exit back to `APPLaunch` |

---

## 2. Five Screens Overview

1. **`4:CALL / TALK`**: `320×170` stage with mood-reactive cyber data rain, Kurisu 10-expression portrait with blink + lip-sync animation, streaming subtitle bubble, and live mic/playback level bars.
2. **`5:CHAT`**: Conversation history log. Press **`Z / C`** to toggle between translated subtitles and raw+subtitle view.
3. **`6:MEM`**: Inspect the non-borrowing 4-bucket budget (`Facts 1600 / Active 2600 / Recall 3600 / Continuity 700`), 12h half-life emotional continuity meters, and confirmed long-term facts.
4. **`7:BED / SLEEP`**: Nightstand digital clock displaying the latest message cleanly wrapped. Press **`7`** again on this screen to toggle **`Night Mode`** (instructs the model to keep replies calm and short in 1–2 sentences). `SPACE` and `ENTER` also work directly from here.
5. **`8:SYS`**: Configure Run Mode, **UI Language (`zh`/`en`)**, **Voice Mode (`Direct` / `JP Audio+Sub`)**, **Persona Lang (`zh`/`en`/`ja`)**, LLM/TTS/STT providers, mic mode, and run live 3-stage network diagnostics (`ENTER` or `R`).

- **Top-Right Status Badge (`QW|QWEN|48M`)**: Shows **`LLM Vendor | TTS Engine | Process RAM`**. Green means an LLM API key is configured; amber means no LLM key yet.

---

## 3. Pushing API Keys Over SSH (Recommended)

Typing long `sk-...` keys on the 46-key matrix is tedious. Use the included Windows SSH wizard instead (`scripts/push_config.ps1`) — zero plaintext keys are ever written to disk:

### Option A: Single Alibaba Cloud DashScope (Qwen) Key (All-in-One)
With **1 DashScope key** and three enabled models, Qwen covers LLM + STT + TTS:
- **LLM**: `qwen-plus`
- **STT**: `qwen3-asr-flash`
- **TTS**: `qwen3-tts-flash` (built-in preset voice `Cherry` works out of the box), or `qwen3-tts-vc-2026-01-22` for custom cloned character voices

Run from `cp0-amadeus/` on Windows:
```powershell
.\scripts\push_config.ps1
```
Select **`[1]`**, paste your DashScope key, and the script streams JSON securely over SSH stdin into `cp0-amadeus set-config --json-stdin` and verifies connectivity via `cp0-amadeus doctor`.

### Option B: DeepSeek + Qwen / Fish / Desktop Proxy
Select `[2]` in `push_config.ps1` to use `deepseek-chat` for reasoning/chat paired with Qwen TTS/STT, or configure `Fish Audio Live` WSS / OpenAI `/v1/audio/*` / upstream Amadeus Desktop Companion proxy in `SYS`.

### Custom Character Voice Cloning (5–60s Sample)
```bash
export QWEN_API_KEY="sk-your-dashscope-key"
cp0-amadeus qwen-clone-voice ./sample_5s.wav --name kurisu --apply
```

---

## 4. LAN Web Input & Custom Portrait Packs

- **Phone Web Helper**: While on the same Wi-Fi, open `http://<cardputerzero-ip>:18765` (URL shown on `SYS` / `BED` views) from your phone browser to send long text prompts comfortably.
- **Custom Multi-Expression Sprites**: Place transparent PNGs (`neutral.png`, `shy2.png`, `joy_mouth1.png`, `neutral_blink.png`, etc.) per [assets/README.md](../assets/README.md) and install with `python -m scripts.import_pack <dir> --name custom`.

---

## 5. 512 MB RAM Guardrails & CLI

- Keeps steady resident memory around **`36–60 MB RSS`** via SQLite WAL + FTS5 bigram search (replacing heavy on-device embeddings).
- Runs cleanly as non-`root` user `pi` using `PipeWire` (`pw-cat`) for playback and `arecord -D plughw:1,0` for `ES8389` capture.
- Helpful CLI subcommands: `cp0-amadeus status`, `cp0-amadeus doctor`, `cp0-amadeus set-config --preset qwen --speech-lang zh`, `cp0-amadeus fact-add`, `cp0-amadeus export-screenshots`.
