# VOX Studio — Real-Time Multi-Character AI Voiceover (TTS) for RPG Maker MV / MZ & WOLF RPG Editor

**English** | **[Русская версия (README.ru.md)](README.ru.md)**

**VOX Studio** is a native Windows desktop application (built with [Arc UI](https://uiarc.dev) + `pywebview`) that adds **instant, multi-character neural voiceover (TTS)** to **any RPG Maker MV / MZ or WOLF RPG Editor (v3 / Pro) game** — plus universal clipboard TTS for visual novels & Textractor.

It works **completely standalone** (automatically translating Japanese or English game dialogue into Russian before speaking) and is also 100% compatible with **MTool**, **LunaTranslator**, and fan translations.

---

## Key Features

- **Near-Zero Latency (~5–15 ms in cutscenes):**
  - **Local Neural Silero TTS v5** by default (natural Russian stress, homographs, and question intonation; runs locally on CPU in ~0.25–0.35s with no GPU and zero cloud limits).
  - **1-Click Engine Switcher:** switch live in Settings between **Silero v5**, lighter **Silero v4** (~0.16s), and cloud **Microsoft Edge TTS** (`openai-edge-tts` with native `pitch` support and IPv4 stability fixes).
  - **30-Line Sliding-Window Lookahead Prefetch (0–50 configurable):** the in-game hook peeks ahead in `Game_Interpreter._list`, batch-translates upcoming lines in chunks of 8, and pre-synthesizes audio into a 600-line LRU cache. After the first line, dialogue playback starts in **5–15 ms**. Editing any character's voice, pitch, or volume automatically re-renders queued lines in the background.
  - **Instant 0 ms Speech Speed:** Silero playback speed is applied via pitch-preserving `audio.playbackRate`, so tweaking speed never invalidates the cache.
- **Automatic Character & Gender Detection:**
  - Reads the active speaker directly from the RPG Maker engine: MZ `speakerName()`, MV Yanfly/VisuStella `\n<Name>`, first-line speaker headers, `\n[id]`, `faceName`, `LL_StandingPicture` (`\F[...]`, `\F1[...]`, `\F2[...]`), and `PhoneChatMessage` smartphone chat bubbles.
  - Automatically strips RPG Maker & plugin control codes (`\F1[...]`, `\AA[...]`, `\FH[...]`, `\C[...]`, `\!`, etc.) and resolves `\n[id]` / `\V[id]`.
  - Infers character gender from names, portraits, and Japanese speech markers (`俺`/`僕`/`だぜ` vs `あたし`/`わよ`/`かしら`), assigning distinct voices from a least-used pool.
  - **1-Click Gender Flip (`F` / `M`):** fix any misclassified character right from the Live Banner or Live Feed with instant audio preview.
- **Resilient 4-Tier Auto-Translation Failover:**
  - Automatically translates Japanese and English dialogues to Russian with 4-tier failover (`clients5.google.com` → `translate.googleapis.com` → `dict-chrome-ex` → `MyMemory`) and automatic 10-minute cooldown on `429`/`403`.
- **Clean In-Game Audio Mixing:**
  - **Up to 300% Voice Boost** with peak normalization and soft `tanh` limiter (no clipping).
  - **Automatic BGM Ducking:** smoothly lowers game background music to 30% while a character speaks and restores it immediately afterward.
  - **Instant Interruption:** clicking to the next dialogue box immediately cancels the previous line so voices never overlap.
- **Zero-Config Auto-Watcher for RPG Maker MV / MZ & WOLF RPG Editor:**
  - **RPG Maker MV / MZ:** silently detects any running game and installs `RPGM_TTS_SpeakerHook.js` with an automatic `plugins.js.tts_backup`, displaying a restart notice in the Live tab.
  - **WOLF RPG Editor (v3 / Pro — `GamePro.exe` / `Game.exe`):** supports **both** standard message boxes (via `Game.ini` `MainText_to_ClipBoard=1` with `Game.ini.tts_backup`) **and** custom picture-based dialogue boxes via a zero-injection, read-only Win32 memory reader (`wolf_reader.py`) that decodes live `CPicture` text layers and pairs speaker name + dialogue body automatically — no DLL injection, no OCR!
  - **Universal Clipboard Mode:** optional Settings toggle to voice dialogues copied from any other game, visual novel, or Textractor directly through VOX Studio's local SSE audio player.

---

## Architecture

```text
[Any RPG Maker MV / MZ Game + RPGM_TTS_SpeakerHook.js]
   │  1. Dialogue opens -> POST /speak { speaker, raw_text }
   │  2. Peeks 30 lines ahead -> POST /prefetch { items[30] }
   ▼
[VOX Studio (desktop_app.py + router.py on 127.0.0.1:5055)]
   │  3. 4-tier failover batch translation (JP/EN -> RU, 600-line cache)
   │  4. Character voice + pitch + speed lookup from voices.json
   │  5. Local Silero v5/v4 WAV (~0.16–0.35s) or Edge TTS MP3 (:5050)
   │  6. Peak normalization + up to 300% gain + 600-item audio cache
   ▼
[In-Game HTML5 Audio + Web Audio GainNode]
   └─ Aborts previous line, ducks BGM to 30%, applies 0ms playbackRate & speaks!
```

---

## Quick Start (Windows 10 / 11)

### Requirements
- **Python 3.10+** (in `PATH`)
- **Node.js 18+** (to build the React UI)
- **Microsoft Edge WebView2** (pre-installed on Windows 10/11)

### 1-Click Install
1. Clone the repository:
   ```bash
   git clone https://github.com/DaudKadirov/vox-rpgm-tts.git
   cd vox-rpgm-tts
   ```
2. Run **`setup.bat`** — it automatically:
   - creates a `.venv` virtual environment;
   - installs Python dependencies (`flask`, `scipy`, CPU `torch`, `pywebview`, etc.);
   - downloads local Russian **Silero v5** (`models/v5_ru.pt`, ~139 MB) and **Silero v4** (`models/v4_ru.pt`, ~38 MB);
   - builds the monochrome React + Arc UI dashboard (`frontend/dist`);
   - compiles the console-less **`VOX Studio.exe`** launcher.
3. Launch **`VOX Studio.exe`**!

---

## Usage Guide

1. **Hook a Game:**
   - Open **`VOX Studio.exe`** → **Games (Игры)** tab → **Add Game (Добавить игру)** and select the folder containing `Game.exe`.
   - Toggle the switch on — `RPGM_TTS_SpeakerHook.js` is installed automatically with a backup at `plugins.js.tts_backup`.
   - *Or just launch any RPG Maker MV/MZ game while VOX Studio is running:* the background watcher hooks it automatically (restart the game once to load the plugin).
2. **Manage Voices Live:**
   - **Live (Эфир):** 0–300% volume boost slider, "Now Speaking" hero card with 1-click gender flip (`F`/`M`), quick pitch presets, preview, mute, and a Live Feed where you can fix any past speaker's voice in 1 click.
   - **Characters (Персонажи):** search, filter (`All` / `Auto` / `Female` / `Male` / `Muted`), pick Silero (`baya`, `kseniya`, `xenia`, `aidar`, `eugene`) or Edge voices, and fine-tune pitch (`-24..+24 Hz`) and speed (`0.7x–1.5x`).
   - **Settings (Настройки):** switch between `Silero v5` / `Silero v4` / `Edge TTS`, adjust lookahead prefetch (`0–50` lines), global speed, BGM ducking, auto-translate, and narrator mute.

### Optional: LunaTranslator / CLI Usage
VOX Studio plays audio directly inside the game and does **not** require LunaTranslator. If you also want to use it as an OpenAI-compatible TTS backend for **LunaTranslator**:
```powershell
.\.venv\Scripts\python.exe configure_luna.py "PATH\TO\LunaTranslator"
```

Manual plugin install/uninstall via CLI:
```powershell
.\.venv\Scripts\python.exe install_plugin.py install "D:\Games\MyRPG"
.\.venv\Scripts\python.exe install_plugin.py uninstall "D:\Games\MyRPG"
```

---

## FAQ

- **The game is hooked, but there is no audio:** restart the game once after the plugin is installed — RPG Maker only reads `js/plugins.js` at startup.
- **First line takes a few seconds after launch, then everything is instant:** Silero warms up its CPU JIT cache once on startup (~8–12s); after that, synthesis takes ~0.2–0.3s and prefetched lines play in **5–15 ms**.
- **My game is already in Russian:** disable **Auto-translate** in Settings to skip translation completely.
- **Where are character profiles saved?** In `voices.json` next to `VOX Studio.exe`.

---

## Credits & Licenses
- [Silero Models](https://github.com/snakers4/silero-models) — local neural Russian TTS models (v5 & v4).
- [travisvn/openai-edge-tts](https://github.com/travisvn/openai-edge-tts) (MIT) — OpenAI-compatible wrapper for Microsoft Edge TTS (extended with native `pitch`, IPv4 forcing, and timeouts).
- [Arc UI (uiarc.dev)](https://uiarc.dev) (MIT) — React UI component library.
