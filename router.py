import base64
import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import re
import socket
import threading
import time
from collections import Counter, OrderedDict, deque
from pathlib import Path

try:
    import winsound
except ImportError:
    winsound = None

import requests
from requests.adapters import HTTPAdapter
import urllib3.util.connection as urllib3_cn
from flask import Flask, Response, jsonify, request, send_file, send_from_directory
from flask_cors import CORS

# Force IPv4 for outbound HTTP (prevents random IPv6 stall on Google Translate)
urllib3_cn.allowed_gai_family = lambda: socket.AF_INET

from install_plugin import (
    PLUGIN_NAME,
    detect_game_engine,
    find_js_dir,
    has_game_backup,
    install as install_game_plugin,
    is_game_hooked,
    uninstall as uninstall_game_plugin,
)
from silero_engine import SILERO_VOICES, silero_engine
from wolf_reader import wolf_memory_watcher_loop

BASE_DIR = Path(__file__).resolve().parent
VOICES_FILE = BASE_DIR / "voices.json"
UI_FILE = BASE_DIR / "ui.html"
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
ROUTER_PORT = int(os.getenv("ROUTER_PORT", "5055"))

# Minimal valid ~26ms silent MP3 frame so muted/empty lines never error in LunaTranslator
SILENT_MP3 = base64.b64decode(
    "//uQxAAAAAAAAAAAAAAAAAAAAAAAWGluZwAAAA8AAAACAAACcQCA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAA//uQxB8AAANIAAAAAFVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV"
    "VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV"
)

AVAILABLE_VOICES = [
    *[{"id": v["id"], "label": v["label"], "gender": v["gender"], "engine": "silero"} for v in SILERO_VOICES],
    {"id": "ru-RU-SvetlanaNeural", "label": "Светлана (Edge RU, женский)", "gender": "F", "engine": "edge"},
    {"id": "ru-RU-DmitryNeural", "label": "Дмитрий (Edge RU, мужской)", "gender": "M", "engine": "edge"},
    {"id": "en-US-AvaMultilingualNeural", "label": "Ava Multilingual (Edge, ж)", "gender": "F", "engine": "edge"},
    {"id": "en-US-EmmaMultilingualNeural", "label": "Emma Multilingual (Edge, ж)", "gender": "F", "engine": "edge"},
    {"id": "de-DE-SeraphinaMultilingualNeural", "label": "Seraphina Multilingual (Edge, ж)", "gender": "F", "engine": "edge"},
    {"id": "fr-FR-VivienneMultilingualNeural", "label": "Vivienne Multilingual (Edge, ж)", "gender": "F", "engine": "edge"},
    {"id": "en-US-AndrewMultilingualNeural", "label": "Andrew Multilingual (Edge, м)", "gender": "M", "engine": "edge"},
    {"id": "en-US-BrianMultilingualNeural", "label": "Brian Multilingual (Edge, м)", "gender": "M", "engine": "edge"},
    {"id": "de-DE-FlorianMultilingualNeural", "label": "Florian Multilingual (Edge, м)", "gender": "M", "engine": "edge"},
    {"id": "fr-FR-RemyMultilingualNeural", "label": "Remy Multilingual (Edge, м)", "gender": "M", "engine": "edge"},
]

SILERO_FEMALE_POOL = [
    {"voice": "silero:baya", "speed": 1.02, "pitch": "+8Hz"},
    {"voice": "silero:kseniya", "speed": 1.00, "pitch": "+0Hz"},
    {"voice": "silero:xenia", "speed": 0.98, "pitch": "-6Hz"},
    {"voice": "silero:baya", "speed": 1.05, "pitch": "+14Hz"},
    {"voice": "silero:kseniya", "speed": 0.96, "pitch": "-8Hz"},
]

SILERO_MALE_POOL = [
    {"voice": "silero:aidar", "speed": 1.02, "pitch": "+6Hz"},
    {"voice": "silero:eugene", "speed": 1.00, "pitch": "+0Hz"},
    {"voice": "silero:eugene", "speed": 0.96, "pitch": "-12Hz"},
    {"voice": "silero:aidar", "speed": 1.04, "pitch": "+12Hz"},
    {"voice": "silero:eugene", "speed": 1.02, "pitch": "-6Hz"},
]

# Native Russian Edge voices with varied pitch first, then multilingual for extra variety
FEMALE_PRESET_POOL = [
    {"voice": "ru-RU-SvetlanaNeural", "speed": 1.04, "pitch": "+10Hz"},
    {"voice": "ru-RU-SvetlanaNeural", "speed": 1.00, "pitch": "+2Hz"},
    {"voice": "ru-RU-SvetlanaNeural", "speed": 0.98, "pitch": "-7Hz"},
    {"voice": "ru-RU-SvetlanaNeural", "speed": 1.07, "pitch": "+16Hz"},
    {"voice": "ru-RU-SvetlanaNeural", "speed": 0.96, "pitch": "-13Hz"},
    {"voice": "en-US-AvaMultilingualNeural", "speed": 1.00, "pitch": "+0Hz"},
    {"voice": "en-US-EmmaMultilingualNeural", "speed": 1.02, "pitch": "+0Hz"},
]

MALE_PRESET_POOL = [
    {"voice": "ru-RU-DmitryNeural", "speed": 1.03, "pitch": "+8Hz"},
    {"voice": "ru-RU-DmitryNeural", "speed": 1.00, "pitch": "+0Hz"},
    {"voice": "ru-RU-DmitryNeural", "speed": 0.97, "pitch": "-9Hz"},
    {"voice": "ru-RU-DmitryNeural", "speed": 0.95, "pitch": "-16Hz"},
    {"voice": "ru-RU-DmitryNeural", "speed": 1.06, "pitch": "+14Hz"},
    {"voice": "en-US-AndrewMultilingualNeural", "speed": 1.00, "pitch": "+0Hz"},
    {"voice": "en-US-BrianMultilingualNeural", "speed": 1.00, "pitch": "+0Hz"},
]

FEMALE_NAME_HINTS = (
    "女", "娘", "母", "姉", "妹", "婆", "おばあ", "おば", "少女", "女性", "彼女",
    "メイド", "シスター", "王女", "姫", "魔女", "巫女", "ちゃん", "夫人", "奥さん",
    "聖女", "修道女", "女騎士", "エルフ", "ヒロイン", "お姉", "ママ",
    "девуш", "женщ", "мама", "сестр", "бабуш", "принцесс", "горнич", "ведьм", "леди", "святая", "монахин",
)

FEMALE_EN_HINTS = (
    "girl", "woman", "female", "heroine", "maid", "witch", "queen", "princess",
    "sister", "saint", "saintess", "lady", "mom", "mother", "wife", "daughter",
    "nurse", "aunt", "grandma", "chan",
)

MALE_NAME_HINTS = (
    "男", "父", "兄", "弟", "爺", "おじ", "主人", "店主", "村長", "商人", "兵",
    "騎士", "王", "魔王", "大男", "親父", "少年", "くん", "ハンター", "忍び", "ゴブリン", "オーク",
    "муж", "парен", "отец", "брат", "старик", "хозяин", "торгов", "страж", "рыцар", "гоблин", "орк", "бандит",
)

MALE_EN_HINTS = (
    "boy", "man", "male", "king", "oldman", "guard", "knight", "dad", "father",
    "husband", "son", "uncle", "grandpa", "goblin", "orc", "bandit", "kun",
)

RU_MALE_A_EXCEPTIONS = {
    "мужчина", "юноша", "папа", "дядя", "дедушка", "мальчишка", "староста", "воевода",
    "саша", "ваня", "петя", "коля", "миша", "дима", "никита", "илья", "лука", "фома",
}

JP_FEMALE_SPEECH = (
    "あたし", "あたい", "わよ", "わね", "かしら", "なのよ", "だわ", "きゃっ", "いやっ",
    "えへへ", "うふふ", "ちょうだい", "なの…", "なの！", "のよ！", "のよ。", "ですわ", "ますわ",
)

JP_MALE_SPEECH = (
    "俺", "オレ", "おれ", "僕", "ボク", "ワシ", "わし", "だぜ", "だぞ", "だろ",
    "てめえ", "貴様", "くそっ", "じゃねえ", "なんだよ", "おい、", "おう、", "すまねえ",
)

app = Flask(__name__)
CORS(app)

state_lock = threading.RLock()
audio_cache: OrderedDict[tuple, tuple[bytes, str]] = OrderedDict()
CACHE_MAX = 600

prefetch_queue: deque = deque(maxlen=96)
last_prefetched_items: deque = deque(maxlen=40)
prefetch_event = threading.Event()
live_requests_in_flight = 0
live_count_lock = threading.Lock()
config_version = 1

current_speaker_state = {
    "game_title": "",
    "speaker": "__NARRATOR__",
    "actor_id": None,
    "sprite": "",
    "face": "",
    "source": "init",
    "is_thought": False,
    "raw_text": "",
    "updated_at": 0.0,
}

history_log: deque = deque(maxlen=50)
auto_hooked_games: list[dict] = []
seen_game_dirs: set[str] = set()
# Shared persistent HTTP connection pool (keeps TLS connections hot: ~0.14s instead of ~1.2s!)
google_session = requests.Session()
google_session.headers["User-Agent"] = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
google_session.mount("https://", HTTPAdapter(pool_connections=6, pool_maxsize=12))

translator_cooldown_until: dict[str, float] = {}

local_session = requests.Session()
local_session.trust_env = False  # Never route 127.0.0.1 through system VPN/proxy
local_session.mount("http://", HTTPAdapter(pool_connections=4, pool_maxsize=8))


def get_local_session() -> requests.Session:
    return local_session


def load_config() -> dict:
    if not VOICES_FILE.exists():
        example_file = BASE_DIR / "voices.example.json"
        if example_file.exists():
            data = json.loads(example_file.read_text(encoding="utf-8"))
            save_config(data)
            return data
        return {
            "settings": {
                "tts_engine": "silero",
                "tts_backend_url": "http://127.0.0.1:5050/v1/audio/speech",
                "tts_api_key": "local-tts-key",
                "strip_speaker_name": True,
                "mute_narrator": False,
                "global_speed_mult": 1.0,
                "tts_volume": 1.8,
                "duck_bgm": True,
                "auto_translate": True,
                "speaker_timeout_sec": 300,
                "auto_hook_games": True,
            },
            "game_aliases": {},
            "characters": {
                "__NARRATOR__": {
                    "display_name": "Рассказчик / Системный текст",
                    "voice": "silero:eugene",
                    "speed": 1.05,
                    "pitch": "-4Hz",
                    "muted": False,
                }
            },
        }
    with VOICES_FILE.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_config(cfg: dict) -> None:
    tmp = VOICES_FILE.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    tmp.replace(VOICES_FILE)


config = load_config()
silero_engine.set_version(config.get("settings", {}).get("silero_version", "v5"))


def infer_gender(name: str, face: str = "", sprite: str = "", raw_text: str = "") -> tuple[str, bool]:
    """Returns (gender 'F'|'M', confident: bool)."""
    combined = f"{name} {face} {sprite}".lower()
    if any(h in combined for h in FEMALE_NAME_HINTS):
        return "F", True
    if any(re.search(rf"(?<![a-z]){re.escape(h)}(?![a-z])", combined) for h in FEMALE_EN_HINTS):
        return "F", True
    if any(h in combined for h in MALE_NAME_HINTS):
        return "M", True
    if any(re.search(rf"(?<![a-z]){re.escape(h)}(?![a-z])", combined) for h in MALE_EN_HINTS):
        return "M", True

    # Japanese speech-style clues from original game line
    if raw_text:
        f_score = sum(1 for m in JP_FEMALE_SPEECH if m in raw_text)
        m_score = sum(1 for m in JP_MALE_SPEECH if m in raw_text)
        if f_score > m_score:
            return "F", True
        if m_score > f_score:
            return "M", True

    # Russian name ending heuristic
    first_word = re.sub(r"[^a-zа-яё\-]", "", name.lower().split()[0]) if name.strip() else ""
    if first_word and re.search(r"[а-яё]", first_word):
        if first_word in RU_MALE_A_EXCEPTIONS:
            return "M", True
        if re.search(r"[ая]$", first_word) and len(first_word) >= 3:
            return "F", True
        return "M", False

    # Romanized Japanese / Western common female first-name endings (low confidence)
    if first_word and re.fullmatch(r"[a-z\-]+", first_word) and len(first_word) >= 3:
        if (
            (first_word.endswith("ko") and not first_word.endswith("hiko"))
            or (first_word.endswith("ka") and first_word not in ("taka", "tanaka", "osaka"))
            or re.search(r"(na|la|ia|ie|ina|ana|isa|esa|elle|ette|lily|aya)$", first_word)
        ):
            return "F", False

    # Katakana common female name endings (very rough fallback, non-confident so speech can refine it)
    if re.search(r"(ナ|ラ|リ|ル|ミ|コ|カ|サ|ア|ネ|エ|ィア|リア|リー|ナ)$", name.strip()):
        return "F", False

    return "M", False


def pick_least_used_preset(gender: str) -> dict:
    engine = config.get("settings", {}).get("tts_engine", "silero")
    if engine == "silero":
        pool = SILERO_FEMALE_POOL if gender == "F" else SILERO_MALE_POOL
    else:
        pool = FEMALE_PRESET_POOL if gender == "F" else MALE_PRESET_POOL
    usage = Counter()
    for key, ch in config.get("characters", {}).items():
        if key == "__NARRATOR__":
            continue
        sig = (ch.get("voice"), ch.get("pitch"))
        usage[sig] += 1
    best = min(pool, key=lambda p: usage[(p["voice"], p["pitch"])])
    return best


def resolve_canonical_speaker(cfg: dict, game_title: str, speaker: str, actor_id, sprite: str) -> str:
    chars = cfg.get("characters", {})
    if speaker and speaker in chars:
        return speaker

    # Check game-specific aliases (only for matching game)
    game_aliases = cfg.get("game_aliases", {})
    matched_alias_cfg = None
    if game_title:
        for gname, gcfg in game_aliases.items():
            if gname == game_title or gname in game_title or game_title in gname:
                matched_alias_cfg = gcfg
                break
    # Backwards-compat if top-level actor_aliases exist
    if matched_alias_cfg is None and not game_title and cfg.get("actor_aliases"):
        matched_alias_cfg = cfg

    if matched_alias_cfg:
        if actor_id is not None:
            alias = matched_alias_cfg.get("actor_aliases", {}).get(str(actor_id))
            if alias:
                return alias
        if sprite:
            prefixes = sorted(matched_alias_cfg.get("sprite_prefix_aliases", {}).items(), key=lambda kv: -len(kv[0]))
            for pref, target in prefixes:
                if sprite.startswith(pref):
                    return target

    return speaker or "__NARRATOR__"


def ensure_character_profile(speaker_key: str, face: str = "", sprite: str = "", raw_text: str = "") -> dict:
    with state_lock:
        chars = config.setdefault("characters", {})
        existing = chars.get(speaker_key)
        if existing:
            # If auto-added with low confidence, allow Japanese speech cues to auto-correct gender once
            if existing.get("auto_added") and not existing.get("gender_confident") and raw_text:
                gender, confident = infer_gender(speaker_key, face, sprite, raw_text)
                if confident:
                    v_low = existing.get("voice", "").lower()
                    cur_is_female = any(tok in v_low for tok in ("svetlana", "ava", "emma", "seraphina", "vivienne", "baya", "kseniya", "xenia"))
                    if (gender == "F") != cur_is_female:
                        preset = pick_least_used_preset(gender)
                        existing["voice"] = preset["voice"]
                        existing["speed"] = preset["speed"]
                        existing["pitch"] = preset["pitch"]
                    existing["gender_confident"] = True
                    save_config(config)
            return existing

        gender, confident = infer_gender(speaker_key, face, sprite, raw_text)
        preset = pick_least_used_preset(gender)
        profile = {
            "display_name": speaker_key if speaker_key != "__NARRATOR__" else "Рассказчик",
            "voice": preset["voice"],
            "speed": preset["speed"],
            "pitch": preset["pitch"],
            "muted": False,
            "auto_added": True,
            "gender_confident": confident,
        }
        chars[speaker_key] = profile
        save_config(config)
        return profile


def extract_speaker_from_translated_text(raw: str) -> str | None:
    """Zero-plugin fallback: extract speaker name directly from LunaTranslator text if game hook hasn't fired."""
    if not raw:
        return None
    text = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    if len(lines) >= 2:
        first, second = lines[0], lines[1]
        if (
            1 <= len(first) <= 28
            and not re.search(r"[.!?。！？«»「」『』]", first)
            and re.match(r"^[«\"'「『（(—\-]", second)
        ):
            return first
    m = re.match(r"^【([^】]{1,26})】\s*.+", text)
    if m:
        return m.group(1).strip()
    m2 = re.match(r"^([^:：«\"「『（(.!?。！？]{1,24})\s*[:：]\s*[«\"'「『（(]?(.+)", text)
    if m2 and len(m2.group(1).split()) <= 3:
        return m2.group(1).strip()
    return None


def strip_rpgm_control_codes(text: str) -> str:
    """Strip RPG Maker MV/MZ, WOLF RPG Editor & plugin escape codes (\\F1[k1], \\cself[1], \\r[kanji,ruby], \\!, \\@)."""
    if not text:
        return ""
    s = text.replace("\x1b", "\\")
    # 0. Preserve WOLF RPG Editor furigana/ruby base text: \r[漢字,かんじ] -> 漢字
    s = re.sub(r"\\r\[([^,\]]+),[^\]]*\]", r"\1", s, flags=re.I)
    # 1. Nested bracket codes (e.g. \F1[\V[5]])
    s = re.sub(r"\\[A-Za-z0-9_]+\[[^\]]*\[[^\]]*\][^\]]*\]", "", s)
    # 2. Standard & numbered bracket / angle codes (\F1[k1], \AA[2], \FH[ON], \C[2], \cself[0], \n<Name>)
    s = re.sub(r"\\[A-Za-z0-9_]+\[[^\]]*\]", "", s)
    s = re.sub(r"\\[A-Za-z0-9_]+<[^>]*>", "", s)
    # 3. Preserve word boundary if a pause code (\!, \., \|, \@) sits directly between two words
    s = re.sub(r"(?<=[A-Za-zА-Яа-яЁё0-9])\\[!|.@](?=[A-Za-zА-Яа-яЁё0-9])", " ", s)
    # 4. Remaining single-character escape codes (\!, \., \|, \{, \}, \^, \$, \<, \>, \@, \-)
    s = re.sub(r"\\[A-Za-z{}|!^$.<>@\-]", "", s)
    return s


def clean_tts_text(raw: str, has_known_speaker: bool, strip_speaker: bool) -> str:
    if not raw:
        return ""
    text = raw.replace("\r\n", "\n").replace("\r", "\n").strip()

    # Remove any leftover RPG Maker / plugin control codes
    text = strip_rpgm_control_codes(text)

    if strip_speaker:
        lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
        if len(lines) >= 2:
            first, rest_first = lines[0], lines[1]
            first_looks_like_name = (
                len(first) <= 34
                and not re.search(r"[.!?。！？«»「」『』]", first)
                and (
                    has_known_speaker
                    or re.match(r"^[«\"'「『（(—\-]", rest_first)
                )
            )
            if first_looks_like_name and re.match(r"^[«\"'「『（(—\-]", rest_first):
                text = " ".join(lines[1:])
            elif has_known_speaker and first_looks_like_name and len(first.split()) <= 3:
                text = " ".join(lines[1:])
            else:
                text = " ".join(lines)
        else:
            text = " ".join(lines)

        m = re.match(r"^【[^】]{1,28}】\s*(.+)$", text)
        if m:
            text = m.group(1)
        else:
            m2 = re.match(r"^([^:：«\"「『（(.!?。！？]{1,28})\s*[:：]\s*(.+)$", text)
            if m2 and (has_known_speaker or len(m2.group(1).split()) <= 3):
                text = m2.group(2)
            elif has_known_speaker:
                m3 = re.match(r"^([^«\"「『（(.!?。！？]{1,28})\s+([«\"「『（(].+)$", text)
                if m3 and len(m3.group(1).split()) <= 3:
                    text = m3.group(2)
    else:
        text = " ".join(ln.strip() for ln in text.split("\n") if ln.strip())

    # Strip Japanese/Russian outer speech quotes so TTS reads naturally
    text = re.sub(r"^[「『«\"(（]+", "", text).strip()
    text = re.sub(r"[」』»\")）]+$", "", text).strip()

    text = text.replace("～", "").replace("〜", "").replace("―", " - ")
    text = re.sub(r"[…・]{2,}", "...", text)
    text = re.sub(r"！+", "!", text)
    text = re.sub(r"？+", "?", text)
    text = re.sub(r"\s{2,}", " ", text).strip()

    if not re.search(r"[A-Za-zА-Яа-яЁё0-9\u3040-\u30ff\u4e00-\u9fff]", text):
        return ""
    return text


def _parse_pitch_hz(pitch: str) -> int:
    m = re.search(r"-?\d+", str(pitch or "0"))
    return int(m.group(0)) if m else 0


def _map_to_edge_voice(voice: str) -> str:
    if not voice.startswith("silero:"):
        return voice
    sp = voice.split(":", 1)[1].lower()
    if sp in ("baya", "kseniya", "xenia"):
        return "ru-RU-SvetlanaNeural"
    return "ru-RU-DmitryNeural"


def synthesize_audio(text: str, voice: str, speed: float, pitch: str, response_format: str = "mp3") -> tuple[bytes, str]:
    with state_lock:
        settings = dict(config.get("settings", {}))
    engine = settings.get("tts_engine", "silero")
    silero_ver = settings.get("silero_version", "v5")
    tts_volume = max(0.0, min(3.0, float(settings.get("tts_volume", 1.8))))
    use_silero = (engine == "silero" and silero_engine.is_available) or (voice.startswith("silero:") and silero_engine.is_available)
    if engine == "edge":
        use_silero = False

    vol_key = round(tts_volume, 2) if use_silero else 1.0
    ver_key = silero_ver if use_silero else "edge"
    # For Silero, playback speed is applied smoothly at 0ms in HTML5 Audio (preservesPitch=true),
    # so changing speed NEVER invalidates the cached WAV!
    spd_key = 1.0 if use_silero else round(speed, 2)
    cache_key = (engine, ver_key, text, voice, spd_key, pitch, response_format, vol_key)
    with state_lock:
        if cache_key in audio_cache:
            audio_cache.move_to_end(cache_key)
            return audio_cache[cache_key]

    if use_silero:
        silero_engine.set_version(silero_ver)
        wav_bytes = silero_engine.synthesize(
            text=text,
            voice=voice,
            speed=1.0,
            pitch_hz=_parse_pitch_hz(pitch),
            gain=tts_volume,
        )
        result = (wav_bytes, "audio/wav")
    else:
        backend_url = settings.get("tts_backend_url", "http://127.0.0.1:5050/v1/audio/speech")
        api_key = settings.get("tts_api_key", "local-tts-key")
        payload = {
            "model": "tts-1",
            "input": text,
            "voice": _map_to_edge_voice(voice),
            "response_format": response_format,
            "speed": max(0.5, min(2.0, float(speed))),
            "pitch": pitch or "+0Hz",
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "Connection": "close",
        }
        last_err = None
        for attempt in range(2):
            try:
                resp = get_local_session().post(backend_url, json=payload, headers=headers, timeout=(2.0, 15.0))
                resp.raise_for_status()
                audio_bytes = resp.content
                break
            except Exception as e:
                last_err = e
                if attempt == 0:
                    time.sleep(0.25)
        else:
            raise last_err
        mime = "audio/mpeg" if response_format == "mp3" else f"audio/{response_format}"
        result = (audio_bytes, mime)

    if result[0]:
        with state_lock:
            audio_cache[cache_key] = result
            while len(audio_cache) > CACHE_MAX:
                audio_cache.popitem(last=False)
    return result


# -------------------- Background Auto-Watcher for ANY RPG Maker MV/MZ Game --------------------

def list_running_exe_paths() -> list[Path]:
    """Fast, silent Windows process path enumeration via Win32 ctypes (no shell/console flicker)."""
    if os.name != "nt":
        return []
    TH32CS_SNAPPROCESS = 0x00000002
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wt.DWORD),
            ("cntUsage", wt.DWORD),
            ("th32ProcessID", wt.DWORD),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", wt.DWORD),
            ("cntThreads", wt.DWORD),
            ("th32ParentProcessID", wt.DWORD),
            ("pcPriClassBase", wt.LONG),
            ("dwFlags", wt.DWORD),
            ("szExeFile", wt.WCHAR * 260),
        ]

    kernel32 = ctypes.windll.kernel32
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == wt.HANDLE(-1).value:
        return []

    paths: list[Path] = []
    seen_dirs_this_pass: set[str] = set()
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if kernel32.Process32FirstW(snap, ctypes.byref(pe)):
            while True:
                pid = pe.th32ProcessID
                exe_name = pe.szExeFile.lower()
                # Fast pre-filter: skip obvious Windows system processes
                if pid > 4 and exe_name not in ("svchost.exe", "csrss.exe", "services.exe", "lsass.exe", "explorer.exe", "chrome.exe", "msedge.exe", "firefox.exe", "python.exe"):
                    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                    if hproc:
                        try:
                            buf = ctypes.create_unicode_buffer(1024)
                            size = wt.DWORD(len(buf))
                            if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
                                p = Path(buf.value)
                                parent_str = str(p.parent)
                                if parent_str not in seen_dirs_this_pass:
                                    seen_dirs_this_pass.add(parent_str)
                                    paths.append(p)
                        finally:
                            kernel32.CloseHandle(hproc)
                if not kernel32.Process32NextW(snap, ctypes.byref(pe)):
                    break
    finally:
        kernel32.CloseHandle(snap)
    return paths


def check_and_autohook_running_games() -> None:
    with state_lock:
        enabled = bool(config.get("settings", {}).get("auto_hook_games", True))
    if not enabled:
        return

    for exe_path in list_running_exe_paths():
        game_dir = exe_path.parent
        key = str(game_dir).lower()
        if key in seen_game_dirs:
            continue
        engine = detect_game_engine(game_dir)
        if not engine:
            seen_game_dirs.add(key)
            continue

        seen_game_dirs.add(key)
        try:
            already = is_game_hooked(game_dir, engine)
            if not already:
                install_game_plugin(game_dir)
                info = {
                    "game_dir": str(game_dir),
                    "engine": engine,
                    "time": time.strftime("%H:%M:%S"),
                    "status": "newly_hooked",
                }
                with state_lock:
                    auto_hooked_games.insert(0, info)
                print(f"[AUTO-HOOK] Hooked newly detected {engine} game: {game_dir}")
        except Exception as e:
            print(f"[AUTO-HOOK] Skipped {game_dir}: {e}")


def watcher_loop() -> None:
    while True:
        try:
            check_and_autohook_running_games()
        except Exception:
            pass
        time.sleep(3.0)


# -------------------- Local Audio Playback Bus (for WOLF RPG Editor / Clipboard / External Games) --------------------

playback_lock = threading.Lock()
playback_seq = 0
playback_store: OrderedDict[int, dict] = OrderedDict()
playback_subscribers: list[queue.Queue] = []

external_speak_lock = threading.Lock()
external_speak_seq = 0
last_external_body = ""
last_external_time = 0.0


def _play_winsound_wav(audio_bytes: bytes) -> None:
    if winsound is None or not audio_bytes:
        return
    try:
        winsound.PlaySound(None, winsound.SND_PURGE)
        winsound.PlaySound(audio_bytes, winsound.SND_MEMORY | winsound.SND_ASYNC)
    except Exception:
        pass


def emit_local_playback(audio_bytes: bytes, mime: str, gain: float, speed: float, speaker: str) -> int:
    global playback_seq
    with playback_lock:
        playback_seq += 1
        seq = playback_seq
        playback_store[seq] = {
            "bytes": audio_bytes,
            "mime": mime,
            "gain": gain,
            "speed": speed,
            "speaker": speaker,
        }
        while len(playback_store) > 8:
            playback_store.popitem(last=False)
        subs = list(playback_subscribers)

    if subs:
        ev = {"seq": seq, "gain": round(gain, 2), "speed": round(speed, 2), "speaker": speaker}
        for q in subs:
            try:
                q.put_nowait(ev)
            except queue.Full:
                pass
    elif mime == "audio/wav":
        _play_winsound_wav(audio_bytes)
    return seq


def stop_local_playback() -> None:
    if winsound is not None:
        try:
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass
    with playback_lock:
        subs = list(playback_subscribers)
    for q in subs:
        try:
            q.put_nowait({"stop": True})
        except queue.Full:
            pass


# -------------------- Win32 Smart Clipboard Watcher (WOLF RPG Editor & Universal VN/Textractor) --------------------

_NON_SPEAKER_FIRST_WORDS = {
    "the", "you", "it", "this", "that", "these", "those", "we", "i", "a", "an",
    "if", "when", "while", "but", "and", "or", "so", "in", "on", "at", "to", "for",
    "of", "from", "with", "my", "your", "our", "their", "his", "her", "there", "here",
    "please", "press", "save", "load", "item", "obtained", "found", "received",
}


def parse_external_dialogue(raw_text: str) -> tuple[str, str, str]:
    """Parse speaker + dialogue body from WOLF RPG Editor / clipboard text.
    Returns (speaker_key, dialogue_body, source)."""
    if not raw_text:
        return "__NARRATOR__", "", "clipboard"

    cleaned_raw = strip_rpgm_control_codes(raw_text.replace("\r\n", "\n").replace("\r", "\n"))
    lines = [ln.strip() for ln in cleaned_raw.split("\n") if ln.strip()]
    if not lines:
        return "__NARRATOR__", "", "clipboard"

    first = lines[0]

    # 1. Bracket prefix: 【Aika】... or [Aika] ...
    m_br = re.match(r"^[【\[]([^】\]]{1,26})[】\]]\s*(.*)$", first)
    if m_br:
        sp = m_br.group(1).strip()
        rest_lines = ([m_br.group(2).strip()] if m_br.group(2).strip() else []) + lines[1:]
        return sp or "__NARRATOR__", "\n".join(rest_lines), "clip_bracket"

    # 2. Colon prefix on line 1: Aika: ... or 愛華：...
    m_col = re.match(r"^([^:：«\"「『（(.!?。！？]{1,24})\s*[:：]\s*(.+)$", first)
    if m_col and len(m_col.group(1).split()) <= 3:
        sp = m_col.group(1).strip()
        rest_lines = [m_col.group(2).strip()] + lines[1:]
        return sp or "__NARRATOR__", "\n".join(rest_lines), "clip_colon"

    # 3. Multi-line speaker header (common in WOLF RPG Editor, e.g. "Aika\nYou and I, inheritors of Hinamiya...")
    if len(lines) >= 2:
        second = lines[1]
        words = first.split()
        first_word_low = re.sub(r"[^a-z]", "", words[0].lower()) if words else ""
        first_looks_like_name = (
            1 <= len(first) <= 26
            and len(words) <= 3
            and not re.search(r"[.!?。！？,，;:「」『』()（）\"«»]", first)
            and first_word_low not in _NON_SPEAKER_FIRST_WORDS
        )
        second_starts_quote = bool(re.match(r"^[「『（(\"«'—―]", second))
        second_starts_new_sentence = bool(
            re.match(r"^[A-ZА-ЯЁ\u3040-\u30ff\u4e00-\u9fff\.…]", second)
        )
        if first_looks_like_name and (second_starts_quote or second_starts_new_sentence):
            return first, "\n".join(lines[1:]), "clip_first_line"

    return "__NARRATOR__", "\n".join(lines), "clipboard"


def _setup_win32_clip_api():
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetClipboardSequenceNumber.restype = wt.DWORD
    user32.GetClipboardOwner.restype = wt.HWND
    user32.GetForegroundWindow.restype = wt.HWND
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowThreadProcessId.restype = wt.DWORD
    user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.OpenClipboard.argtypes = [wt.HWND]
    user32.OpenClipboard.restype = wt.BOOL
    user32.CloseClipboard.restype = wt.BOOL
    user32.IsClipboardFormatAvailable.argtypes = [wt.UINT]
    user32.IsClipboardFormatAvailable.restype = wt.BOOL
    user32.GetClipboardData.argtypes = [wt.UINT]
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = wt.BOOL
    kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel32.OpenProcess.restype = wt.HANDLE
    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    kernel32.CloseHandle.restype = wt.BOOL
    kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    kernel32.QueryFullProcessImageNameW.restype = wt.BOOL
    return user32, kernel32


def _get_hwnd_exe_and_title(user32, kernel32, hwnd) -> tuple[Path | None, str]:
    if not hwnd:
        return None, ""
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    title_buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, title_buf, len(title_buf))
    title = title_buf.value.strip()
    if not pid.value:
        return None, title
    hproc = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not hproc:
        return None, title
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
            return Path(buf.value), title
    finally:
        kernel32.CloseHandle(hproc)
    return None, title


def _read_clipboard_text(user32, kernel32) -> str | None:
    CF_UNICODETEXT = 13
    if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return None
    opened = False
    for _ in range(4):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.015)
    if not opened:
        return None
    try:
        hdata = user32.GetClipboardData(CF_UNICODETEXT)
        if not hdata:
            return None
        ptr = kernel32.GlobalLock(hdata)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(hdata)
    finally:
        user32.CloseClipboard()


def _is_ignored_clipboard_text(text: str) -> bool:
    s = text.strip()
    if not s or len(s) > 1200:
        return True
    if re.match(r"^(https?://|ftp://|file://|[A-Za-z]:\\|\\\\)", s, re.I):
        return True
    if s.startswith(("{", "[")) and s.endswith(("}", "]")) and '"' in s:
        return True
    if not re.search(r"[A-Za-zА-Яа-яЁё0-9\u3040-\u30ff\u4e00-\u9fff]", s):
        return True
    return False


def speak_external_dialogue(
    raw_text: str,
    game_title: str = "",
    source_tag: str = "clipboard",
    explicit_speaker: str = "",
) -> None:
    global external_speak_seq, live_requests_in_flight, last_external_body, last_external_time
    if explicit_speaker:
        raw_speaker = explicit_speaker.strip()
        body_text = raw_text.strip()
        parsed_source = source_tag
    else:
        raw_speaker, body_text, parsed_source = parse_external_dialogue(raw_text)
    if not body_text.strip():
        return

    norm_body = re.sub(r"\s+", " ", body_text).strip()
    now = time.time()
    with external_speak_lock:
        if norm_body == last_external_body and (now - last_external_time) < 1.5:
            return
        last_external_body = norm_body
        last_external_time = now
        external_speak_seq += 1
        my_seq = external_speak_seq

    with live_count_lock:
        live_requests_in_flight += 1
    try:
        with state_lock:
            settings = dict(config.get("settings", {}))
            canonical = resolve_canonical_speaker(config, game_title, raw_speaker, None, "")
            profile = dict(ensure_character_profile(canonical, raw_text=raw_text))
            current_speaker_state.update({
                "game_title": game_title,
                "speaker": canonical,
                "raw_speaker": raw_speaker,
                "actor_id": None,
                "sprite": "",
                "face": "",
                "source": parsed_source or source_tag,
                "is_thought": bool(re.match(r"^[（(]", body_text.strip())),
                "raw_text": raw_text,
                "updated_at": time.time(),
            })
            if auto_hooked_games:
                auto_hooked_games.clear()

        dialogue = extract_clean_game_dialogue(body_text, "external")
        has_known_speaker = canonical != "__NARRATOR__"
        cleaned_src = clean_tts_text(dialogue, has_known_speaker, bool(settings.get("strip_speaker_name", True)))

        is_muted = bool(profile.get("muted", False)) or (
            canonical == "__NARRATOR__" and bool(settings.get("mute_narrator", False))
        )
        if is_muted or not cleaned_src:
            with state_lock:
                history_log.appendleft({
                    "time": time.strftime("%H:%M:%S"),
                    "speaker": canonical,
                    "display_name": profile.get("display_name", canonical),
                    "sprite": "",
                    "raw_input": raw_text,
                    "spoken_text": "",
                    "voice": profile.get("voice", ""),
                    "speed": profile.get("speed", 1.0),
                    "pitch": profile.get("pitch", "+0Hz"),
                    "muted": True,
                })
            stop_local_playback()
            return

        if my_seq != external_speak_seq:
            return

        if bool(settings.get("auto_translate", True)):
            spoken_ru = translate_to_russian(cleaned_src)
            spoken_ru = clean_tts_text(spoken_ru, has_known_speaker, False)
        else:
            spoken_ru = cleaned_src

        if my_seq != external_speak_seq:
            return

        global_mult = float(settings.get("global_speed_mult", 1.0) or 1.0)
        tts_volume = max(0.0, min(3.0, float(settings.get("tts_volume", 1.8))))
        engine = settings.get("tts_engine", "silero")
        final_speed = max(0.5, min(2.0, float(profile.get("speed", 1.0)) * global_mult))
        final_voice = profile.get("voice", "silero:baya")
        final_pitch = profile.get("pitch", "+0Hz")

        with state_lock:
            history_log.appendleft({
                "time": time.strftime("%H:%M:%S"),
                "speaker": canonical,
                "display_name": profile.get("display_name", canonical),
                "sprite": "",
                "raw_input": cleaned_src,
                "spoken_text": spoken_ru,
                "voice": final_voice,
                "speed": round(final_speed, 2),
                "pitch": final_pitch,
                "muted": not spoken_ru,
            })

        if not spoken_ru:
            return

        audio_bytes, mime = synthesize_audio(spoken_ru, final_voice, final_speed, final_pitch, "mp3")
        if not audio_bytes or my_seq != external_speak_seq:
            return

        using_silero = (engine == "silero" and silero_engine.is_available)
        game_gain = 1.0 if using_silero else tts_volume
        game_speed = final_speed if using_silero else 1.0
        emit_local_playback(audio_bytes, mime, game_gain, game_speed, profile.get("display_name", canonical))
    except Exception as e:
        app.logger.error(f"External speak error: {e}")
    finally:
        with live_count_lock:
            live_requests_in_flight = max(0, live_requests_in_flight - 1)


def clipboard_watcher_loop() -> None:
    """Zero-CPU Win32 clipboard sequence watcher for WOLF RPG Editor (MainText_to_ClipBoard=1) & universal clipboard TTS."""
    if os.name != "nt":
        return
    try:
        user32, kernel32 = _setup_win32_clip_api()
    except Exception:
        return

    wolf_dir_cache: dict[str, tuple[bool, float]] = {}

    def _is_active_wolf_dir(exe_path: Path | None) -> bool:
        if not exe_path:
            return False
        d = exe_path.parent
        key = str(d).lower()
        now = time.time()
        cached = wolf_dir_cache.get(key)
        if cached and now - cached[1] < 10.0:
            return cached[0]
        ok = detect_game_engine(d) == "WOLF" and is_game_hooked(d, "WOLF")
        wolf_dir_cache[key] = (ok, now)
        return ok

    last_seq = user32.GetClipboardSequenceNumber()
    last_text = ""
    last_time = 0.0

    while True:
        try:
            seq = user32.GetClipboardSequenceNumber()
            if seq != last_seq:
                last_seq = seq
                with state_lock:
                    global_clip_on = bool(config.get("settings", {}).get("clipboard_tts", False))

                owner_exe, owner_title = _get_hwnd_exe_and_title(user32, kernel32, user32.GetClipboardOwner())
                fg_exe, fg_title = _get_hwnd_exe_and_title(user32, kernel32, user32.GetForegroundWindow())

                is_wolf = _is_active_wolf_dir(owner_exe) or _is_active_wolf_dir(fg_exe)
                if is_wolf or global_clip_on:
                    # Never voice our own VOX Studio clipboard operations
                    cur_exe = (fg_exe or owner_exe)
                    if cur_exe and cur_exe.name.lower() in ("vox studio.exe", "pythonw.exe"):
                        time.sleep(0.05)
                        continue
                    text = _read_clipboard_text(user32, kernel32)
                    now = time.time()
                    if text and not _is_ignored_clipboard_text(text):
                        norm = text.strip()
                        if norm != last_text or (now - last_time) > 1.5:
                            last_text = norm
                            last_time = now
                            src_exe = owner_exe if _is_active_wolf_dir(owner_exe) else fg_exe
                            game_title = (src_exe.parent.name if src_exe else "") or fg_title or owner_title or "Clipboard"
                            threading.Thread(
                                target=speak_external_dialogue,
                                args=(norm, game_title, "wolf_clipboard" if is_wolf else "clipboard"),
                                daemon=True,
                            ).start()
        except Exception:
            pass
        time.sleep(0.05)


translation_cache: OrderedDict[str, str] = OrderedDict()
TRANS_CACHE_MAX = 600


def needs_russian_translation(text: str) -> bool:
    """Return True if text has Japanese/Chinese or Latin characters and lacks Cyrillic."""
    if not text:
        return False
    cyr = len(re.findall(r"[А-Яа-яЁё]", text))
    jp = len(re.findall(r"[\u3040-\u30ff\u4e00-\u9fff]", text))
    lat = len(re.findall(r"[A-Za-z]", text))
    if jp > 0:
        return True
    if cyr == 0 and lat >= 1:
        return True
    return False


def _call_translator_raw(text: str, src_lang: str, allow_mymemory: bool = True) -> str | None:
    """Resilient 4-tier translator failover with automatic 10-min cooldown on HTTP 429/403."""
    now = time.time()

    def _is_cooled(name: str) -> bool:
        return now < translator_cooldown_until.get(name, 0.0)

    def _cooldown(name: str, sec: float = 600.0) -> None:
        translator_cooldown_until[name] = time.time() + sec

    # Tier 1: clients5.google.com (fast Chrome dictionary API, rarely rate-limited)
    if not _is_cooled("clients5"):
        try:
            r = google_session.get(
                "https://clients5.google.com/translate_a/t",
                params={"client": "dict-chrome-ex", "sl": src_lang, "tl": "ru", "q": text},
                timeout=(2.0, 4.0),
            )
            if r.status_code in (429, 403):
                _cooldown("clients5")
            elif r.status_code == 200:
                data = r.json()
                if isinstance(data, list) and data:
                    first = data[0]
                    out = first[0] if isinstance(first, list) and first else (first if isinstance(first, str) else "")
                    if out and out.strip():
                        return out.strip()
        except Exception:
            pass

    # Tier 2: translate.googleapis.com (client=gtx)
    if not _is_cooled("gtx"):
        try:
            r = google_session.get(
                "https://translate.googleapis.com/translate_a/single",
                params={"client": "gtx", "sl": src_lang, "tl": "ru", "dt": "t", "q": text},
                timeout=(2.0, 4.0),
            )
            if r.status_code in (429, 403):
                _cooldown("gtx")
            elif r.status_code == 200:
                data = r.json()
                out = "".join(part[0] for part in (data[0] or []) if part and part[0]).strip()
                if out:
                    return out
        except Exception:
            pass

    # Tier 3: translate.google.com (client=dict-chrome-ex)
    if not _is_cooled("gdict"):
        try:
            r = google_session.get(
                "https://translate.google.com/translate_a/single",
                params={"client": "dict-chrome-ex", "sl": src_lang, "tl": "ru", "dt": "t", "q": text},
                timeout=(2.0, 4.0),
            )
            if r.status_code in (429, 403):
                _cooldown("gdict")
            elif r.status_code == 200:
                data = r.json()
                out = "".join(part[0] for part in (data[0] or []) if part and part[0]).strip()
                if out:
                    return out
        except Exception:
            pass

    # Tier 4: MyMemory independent free API (single lines <= 480 chars)
    if allow_mymemory and len(text) <= 480 and not _is_cooled("mymemory"):
        try:
            pair = f"{'ja' if src_lang == 'ja' else 'en'}|ru"
            r = google_session.get(
                "https://api.mymemory.translated.net/get",
                params={"q": text, "langpair": pair},
                timeout=(2.0, 4.5),
            )
            if r.status_code in (429, 403):
                _cooldown("mymemory")
            elif r.status_code == 200:
                out = ((r.json().get("responseData") or {}).get("translatedText") or "").strip()
                if out and "MYMEMORY WARNING" not in out.upper():
                    return out
        except Exception:
            pass

    return None


def translate_to_russian(text: str) -> str:
    if not text or not needs_russian_translation(text):
        return text
    with state_lock:
        if text in translation_cache:
            translation_cache.move_to_end(text)
            return translation_cache[text]
    src_lang = "ja" if re.search(r"[\u3040-\u30ff]", text) else "auto"
    translated = _call_translator_raw(text, src_lang, allow_mymemory=True)
    if translated:
        with state_lock:
            translation_cache[text] = translated
            while len(translation_cache) > TRANS_CACHE_MAX:
                translation_cache.popitem(last=False)
        return translated
    return text


def translate_batch_to_russian(texts: list[str]) -> None:
    """Translate upcoming dialogue lines in safe chunks of up to 8 lines (~1200 chars)
    so Line #2-#9 are ready in ~0.15s and Google never hits 414 URI Too Long."""
    pending = []
    seen = set()
    with state_lock:
        for t in texts:
            if t and t not in seen and t not in translation_cache and needs_russian_translation(t):
                seen.add(t)
                pending.append(t)
    if not pending:
        return

    # Group into small chunks (max 8 lines or ~1100 chars per request)
    chunks: list[list[str]] = []
    cur: list[str] = []
    cur_len = 0
    for t in pending:
        if cur and (len(cur) >= 8 or cur_len + len(t) > 1100):
            chunks.append(cur)
            cur = []
            cur_len = 0
        cur.append(t)
        cur_len += len(t) + 6
    if cur:
        chunks.append(cur)

    sep = "\n§§§\n"
    for grp in chunks:
        if len(grp) == 1:
            translate_to_russian(grp[0])
            continue
        joined = sep.join(grp)
        src_lang = "ja" if re.search(r"[\u3040-\u30ff]", joined) else "auto"
        full_ru = _call_translator_raw(joined, src_lang, allow_mymemory=False)
        if full_ru:
            parts = [p.strip() for p in re.split(r"\s*§§§\s*", full_ru)]
            if len(parts) == len(grp):
                with state_lock:
                    for src, dst in zip(grp, parts):
                        if dst:
                            translation_cache[src] = dst
                    while len(translation_cache) > TRANS_CACHE_MAX:
                        translation_cache.popitem(last=False)
                continue
        for t in grp:
            translate_to_russian(t)


def requeue_recent_prefetch() -> None:
    """Bump config_version and immediately re-render recent upcoming lines when user edits a character/setting."""
    global config_version
    with state_lock:
        config_version += 1
        if last_prefetched_items:
            for it in list(last_prefetched_items):
                prefetch_queue.append(it)
            prefetch_event.set()


def prefetch_worker_loop() -> None:
    """Low-priority background worker that pre-translates & pre-synthesizes upcoming game dialogue lines
    in waves of 8 so the nearest lines are ready within ~0.3s while the full 30-line window fills behind them."""
    while True:
        prefetch_event.wait(timeout=1.0)
        prefetch_event.clear()

        while True:
            while live_requests_in_flight > 0:
                time.sleep(0.05)

            batch: list[dict] = []
            with state_lock:
                while prefetch_queue and len(batch) < 8:
                    batch.append(prefetch_queue.popleft())
            if not batch:
                break

            with state_lock:
                settings = dict(config.get("settings", {}))
            do_translate = bool(settings.get("auto_translate", True))
            strip_name = bool(settings.get("strip_speaker_name", True))
            mute_narrator = bool(settings.get("mute_narrator", False))
            global_mult = float(settings.get("global_speed_mult", 1.0) or 1.0)

            prepared = []
            to_translate = []
            for item in batch:
                game_title = (item.get("game_title") or "").strip()
                raw_speaker = (item.get("speaker") or "__NARRATOR__").strip()
                actor_id = item.get("actor_id")
                sprite = (item.get("sprite") or "").strip()
                face = (item.get("face") or "").strip()
                source = (item.get("source") or "game").strip()
                raw_text = item.get("raw_text") or ""

                with state_lock:
                    canonical = resolve_canonical_speaker(config, game_title, raw_speaker, actor_id, sprite)
                    profile = dict(ensure_character_profile(canonical, face=face, sprite=sprite, raw_text=raw_text))

                is_muted = bool(profile.get("muted", False)) or (canonical == "__NARRATOR__" and mute_narrator)
                if is_muted:
                    continue

                dialogue = extract_clean_game_dialogue(raw_text, source)
                has_known_speaker = canonical != "__NARRATOR__"
                cleaned_src = clean_tts_text(dialogue, has_known_speaker, strip_name)
                if not cleaned_src:
                    continue

                if do_translate:
                    to_translate.append(cleaned_src)
                prepared.append((cleaned_src, has_known_speaker, profile))

            if not prepared:
                continue

            if do_translate and to_translate:
                translate_batch_to_russian(to_translate)

            for cleaned_src, has_known_speaker, profile in prepared:
                while live_requests_in_flight > 0:
                    time.sleep(0.05)
                try:
                    spoken_ru = translate_to_russian(cleaned_src) if do_translate else cleaned_src
                    spoken_ru = clean_tts_text(spoken_ru, has_known_speaker, False)
                    if not spoken_ru:
                        continue
                    final_speed = max(0.5, min(2.0, float(profile.get("speed", 1.0)) * global_mult))
                    final_voice = profile.get("voice", "silero:baya")
                    final_pitch = profile.get("pitch", "+0Hz")
                    synthesize_audio(spoken_ru, final_voice, final_speed, final_pitch, "mp3")
                except Exception:
                    pass


def extract_clean_game_dialogue(raw_text: str, source: str) -> str:
    """Prepare clean game dialogue text (strip speaker header line and RPG Maker / plugin control codes)."""
    if not raw_text:
        return ""
    lines = raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if source == "first_line" and len(lines) >= 2:
        lines = lines[1:]
    # Strip control codes per line first, then join CJK lines tightly and Latin/Cyrillic lines with a space
    cleaned_lines = [strip_rpgm_control_codes(ln).replace("\u3000", " ").strip() for ln in lines]
    cleaned_lines = [ln for ln in cleaned_lines if ln]
    joined = ""
    for ln in cleaned_lines:
        if not joined:
            joined = ln
        elif re.search(r"[\u3000-\u9fff\uff00-\uffef]$", joined) and re.search(r"^[\u3000-\u9fff\uff00-\uffef]", ln):
            joined += ln
        else:
            joined += " " + ln
    return re.sub(r"\s{2,}", " ", joined).strip()


# -------------------- Game Hook Endpoints --------------------

@app.route("/speaker", methods=["POST"])
def receive_speaker():
    data = request.get_json(silent=True) or {}
    game_title = (data.get("game_title") or "").strip()
    raw_speaker = (data.get("speaker") or "__NARRATOR__").strip()
    actor_id = data.get("actor_id")
    sprite = (data.get("sprite") or "").strip()
    face = (data.get("face") or "").strip()
    source = (data.get("source") or "game").strip()
    is_thought = bool(data.get("is_thought", False))
    raw_text = data.get("raw_text") or ""

    with state_lock:
        canonical = resolve_canonical_speaker(config, game_title, raw_speaker, actor_id, sprite)
        profile = ensure_character_profile(canonical, face=face, sprite=sprite, raw_text=raw_text)
        current_speaker_state.update({
            "game_title": game_title,
            "speaker": canonical,
            "raw_speaker": raw_speaker,
            "actor_id": actor_id,
            "sprite": sprite,
            "face": face,
            "source": source,
            "is_thought": is_thought,
            "raw_text": raw_text,
            "updated_at": time.time(),
        })
        # Once a game is actively sending dialogues, clear any "needs restart" auto-hook notices
        if auto_hooked_games:
            auto_hooked_games.clear()

    return jsonify({"ok": True, "speaker": canonical, "profile": profile})


@app.route("/prefetch", methods=["POST"])
def prefetch_upcoming():
    """Accept upcoming dialogue boxes peeked from Game_Interpreter._list and pre-warm cache in background."""
    data = request.get_json(silent=True) or {}
    items = data.get("items") or []
    if not isinstance(items, list) or not items:
        return jsonify({"ok": True, "queued": 0})
    queued = 0
    with state_lock:
        for it in items[:55]:
            if isinstance(it, dict) and it.get("raw_text"):
                prefetch_queue.append(it)
                last_prefetched_items.append(it)
                queued += 1
    if queued:
        prefetch_event.set()
    return jsonify({"ok": True, "queued": queued})


@app.route("/speak", methods=["POST"])
def direct_game_speak():
    """All-in-one endpoint called directly by RPGM_TTS_SpeakerHook.js:
    detects speaker -> translates to Russian if needed -> synthesizes WAV/MP3 -> returns audio directly to game!"""
    global live_requests_in_flight
    with live_count_lock:
        live_requests_in_flight += 1
    try:
        return _handle_direct_game_speak()
    finally:
        with live_count_lock:
            live_requests_in_flight = max(0, live_requests_in_flight - 1)


def _handle_direct_game_speak():
    data = request.get_json(silent=True) or {}
    game_title = (data.get("game_title") or "").strip()
    raw_speaker = (data.get("speaker") or "__NARRATOR__").strip()
    actor_id = data.get("actor_id")
    sprite = (data.get("sprite") or "").strip()
    face = (data.get("face") or "").strip()
    source = (data.get("source") or "game").strip()
    is_thought = bool(data.get("is_thought", False))
    raw_text = data.get("raw_text") or ""

    with state_lock:
        settings = dict(config.get("settings", {}))
        canonical = resolve_canonical_speaker(config, game_title, raw_speaker, actor_id, sprite)
        profile = dict(ensure_character_profile(canonical, face=face, sprite=sprite, raw_text=raw_text))
        current_speaker_state.update({
            "game_title": game_title,
            "speaker": canonical,
            "raw_speaker": raw_speaker,
            "actor_id": actor_id,
            "sprite": sprite,
            "face": face,
            "source": source,
            "is_thought": is_thought,
            "raw_text": raw_text,
            "updated_at": time.time(),
        })
        # Once a game is actively sending dialogues, clear any "needs restart" auto-hook notices
        if auto_hooked_games:
            auto_hooked_games.clear()

    dialogue = extract_clean_game_dialogue(raw_text, source)
    has_known_speaker = canonical != "__NARRATOR__"
    cleaned_src = clean_tts_text(dialogue, has_known_speaker, bool(settings.get("strip_speaker_name", True)))

    is_muted = bool(profile.get("muted", False)) or (
        canonical == "__NARRATOR__" and bool(settings.get("mute_narrator", False))
    )

    if is_muted or not cleaned_src:
        with state_lock:
            history_log.appendleft({
                "time": time.strftime("%H:%M:%S"),
                "speaker": canonical,
                "display_name": profile.get("display_name", canonical),
                "sprite": sprite,
                "raw_input": raw_text,
                "spoken_text": "",
                "voice": profile.get("voice", ""),
                "speed": profile.get("speed", 1.0),
                "pitch": profile.get("pitch", "+0Hz"),
                "muted": True,
            })
        return Response(b"", status=204)

    if bool(settings.get("auto_translate", True)):
        spoken_ru = translate_to_russian(cleaned_src)
        spoken_ru = clean_tts_text(spoken_ru, has_known_speaker, False)
    else:
        spoken_ru = cleaned_src

    global_mult = float(settings.get("global_speed_mult", 1.0) or 1.0)
    tts_volume = max(0.0, min(3.0, float(settings.get("tts_volume", 1.8))))
    duck_bgm = bool(settings.get("duck_bgm", True))
    engine = settings.get("tts_engine", "silero")
    final_speed = max(0.5, min(2.0, float(profile.get("speed", 1.0)) * global_mult))
    final_voice = profile.get("voice", "silero:baya")
    final_pitch = profile.get("pitch", "+0Hz")

    with state_lock:
        history_log.appendleft({
            "time": time.strftime("%H:%M:%S"),
            "speaker": canonical,
            "display_name": profile.get("display_name", canonical),
            "sprite": sprite,
            "raw_input": cleaned_src,
            "spoken_text": spoken_ru,
            "voice": final_voice,
            "speed": round(final_speed, 2),
            "pitch": final_pitch,
            "muted": not spoken_ru,
        })

    if not spoken_ru:
        return Response(b"", status=204)

    try:
        audio_bytes, mime = synthesize_audio(spoken_ru, final_voice, final_speed, final_pitch, "mp3")
        if not audio_bytes:
            return Response(b"", status=204)
        using_silero = (engine == "silero" and silero_engine.is_available)
        # For Silero: gain is baked into WAV PCM, speed runs via Chromium playbackRate (preservesPitch=true)
        game_gain = 1.0 if using_silero else tts_volume
        game_speed = final_speed if using_silero else 1.0
        prefetch_cnt = max(0, min(50, int(settings.get("prefetch_count", 30))))
        return Response(
            audio_bytes,
            mimetype=mime,
            headers={
                "Content-Length": str(len(audio_bytes)),
                "Access-Control-Expose-Headers": "X-TTS-Speaker, X-TTS-Volume, X-TTS-Duck, X-TTS-Speed, X-TTS-Prefetch, X-TTS-Config-Version",
                "X-TTS-Speaker": base64.b64encode(profile.get("display_name", canonical).encode("utf-8")).decode("ascii"),
                "X-TTS-Volume": f"{game_gain:.2f}",
                "X-TTS-Duck": "0.30" if duck_bgm else "1.00",
                "X-TTS-Speed": f"{game_speed:.2f}",
                "X-TTS-Prefetch": str(prefetch_cnt),
                "X-TTS-Config-Version": str(config_version),
            },
        )
    except Exception as e:
        app.logger.error(f"Direct speak error: {e}")
        return jsonify({"error": str(e)}), 502


# -------------------- OpenAI-Compatible TTS Endpoints (for LunaTranslator) --------------------

@app.route("/v1/audio/speech", methods=["POST"])
@app.route("/audio/speech", methods=["POST"])
def openai_speech_proxy():
    data = request.get_json(silent=True) or {}
    raw_input = data.get("input", "")
    response_format = data.get("response_format", "mp3") or "mp3"
    req_speed = float(data.get("speed", 1.0) or 1.0)

    with state_lock:
        settings = dict(config.get("settings", {}))
        timeout_sec = float(settings.get("speaker_timeout_sec", 300))
        sp_state = dict(current_speaker_state)
        age = time.time() - sp_state["updated_at"] if sp_state["updated_at"] else 999999
        hook_active = age <= timeout_sec
        speaker_key = sp_state["speaker"] if hook_active else "__NARRATOR__"

    # Zero-plugin fallback: if game hook didn't send a recent speaker, parse speaker directly from Luna's text
    if not hook_active or (speaker_key == "__NARRATOR__" and age > 10):
        fallback_name = extract_speaker_from_translated_text(raw_input)
        if fallback_name:
            speaker_key = fallback_name

    with state_lock:
        profile = dict(ensure_character_profile(
            speaker_key,
            face=sp_state.get("face", "") if hook_active else "",
            sprite=sp_state.get("sprite", "") if hook_active else "",
            raw_text=sp_state.get("raw_text", "") if hook_active else "",
        ))

    has_known_speaker = speaker_key != "__NARRATOR__"
    cleaned = clean_tts_text(raw_input, has_known_speaker, bool(settings.get("strip_speaker_name", True)))

    is_muted = bool(profile.get("muted", False)) or (
        speaker_key == "__NARRATOR__" and bool(settings.get("mute_narrator", False))
    )

    global_mult = float(settings.get("global_speed_mult", 1.0) or 1.0)
    final_speed = max(0.5, min(2.0, float(profile.get("speed", 1.0)) * req_speed * global_mult))
    final_voice = profile.get("voice", "ru-RU-SvetlanaNeural")
    final_pitch = profile.get("pitch", "+0Hz")

    log_entry = {
        "time": time.strftime("%H:%M:%S"),
        "speaker": speaker_key,
        "display_name": profile.get("display_name", speaker_key),
        "sprite": sp_state.get("sprite", "") if hook_active else "",
        "raw_input": raw_input,
        "spoken_text": cleaned,
        "voice": final_voice,
        "speed": round(final_speed, 2),
        "pitch": final_pitch,
        "muted": is_muted or not cleaned,
    }
    with state_lock:
        history_log.appendleft(log_entry)

    if is_muted or not cleaned:
        return Response(SILENT_MP3, mimetype="audio/mpeg")

    try:
        audio_bytes, mime = synthesize_audio(cleaned, final_voice, final_speed, final_pitch, response_format)
        if not audio_bytes:
            return Response(SILENT_MP3, mimetype="audio/mpeg")
        return Response(
            audio_bytes,
            mimetype=mime,
            headers={"Content-Length": str(len(audio_bytes))},
        )
    except Exception as e:
        app.logger.error(f"TTS backend error: {e}")
        return jsonify({"error": f"TTS backend error: {e}"}), 502


@app.route("/v1/models", methods=["GET"])
@app.route("/models", methods=["GET"])
def list_models():
    return jsonify({"object": "list", "data": [{"id": "tts-1", "object": "model"}, {"id": "tts-1-hd", "object": "model"}]})


@app.route("/v1/audio/voices", methods=["GET"])
def list_openai_voices():
    return jsonify({"voices": [{"id": v["id"], "name": v["label"]} for v in AVAILABLE_VOICES]})


# -------------------- Web Dashboard API --------------------

@app.route("/", methods=["GET"])
def index():
    dist_index = FRONTEND_DIST / "index.html"
    if dist_index.exists():
        return send_file(dist_index)
    return send_file(UI_FILE)


@app.route("/assets/<path:filename>", methods=["GET"])
def serve_assets(filename):
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        return send_from_directory(assets_dir, filename)
    return jsonify({"error": "Not found"}), 404


def scan_rpgm_games() -> list[dict]:
    roots = [Path(r"D:\\")]
    found = []
    seen = set()
    for root in roots:
        if not root.exists():
            continue
        for dirpath, dirnames, _ in os.walk(root):
            p = Path(dirpath)
            rel = len(p.relative_to(root).parts)
            engine = detect_game_engine(p)
            if engine:
                key = str(p).lower()
                if key not in seen:
                    seen.add(key)
                    found.append({
                        "path": str(p),
                        "name": p.name,
                        "engine": engine,
                        "hooked": is_game_hooked(p, engine),
                        "has_backup": has_game_backup(p, engine),
                    })
                dirnames[:] = []
                continue
            if rel >= 2:
                dirnames[:] = []
            else:
                dirnames[:] = [d for d in dirnames if d not in ("$Recycle.Bin", "System Volume Information", "node_modules", ".git")]
    # Include any extra games added manually or auto-hooked outside D:\
    for g in config.get("known_games", []):
        p = Path(g)
        key = str(p).lower()
        if p.exists() and key not in seen:
            engine = detect_game_engine(p)
            if engine:
                found.append({
                    "path": str(p),
                    "name": p.name,
                    "engine": engine,
                    "hooked": is_game_hooked(p, engine),
                    "has_backup": has_game_backup(p, engine),
                })
                seen.add(key)
    found.sort(key=lambda x: x["name"].lower())
    return found


@app.route("/api/playback/stream", methods=["GET"])
def api_playback_stream():
    """Server-Sent Events stream pushing locally synthesized audio (WOLF RPG / Clipboard) straight to VOX Studio UI."""
    q: queue.Queue = queue.Queue(maxsize=16)
    with playback_lock:
        playback_subscribers.append(q)

    def _gen():
        try:
            yield ": connected\n\n"
            while True:
                try:
                    ev = q.get(timeout=15.0)
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                except queue.Empty:
                    yield ": keepalive\n\n"
        finally:
            with playback_lock:
                if q in playback_subscribers:
                    playback_subscribers.remove(q)

    return Response(
        _gen(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/api/playback/audio/<int:seq>", methods=["GET"])
def api_playback_audio(seq: int):
    with playback_lock:
        item = playback_store.get(seq)
    if not item:
        return Response(b"", status=404)
    return Response(
        item["bytes"],
        mimetype=item["mime"],
        headers={"Content-Length": str(len(item["bytes"])), "Cache-Control": "no-store"},
    )


@app.route("/api/playback/fallback/<int:seq>", methods=["POST"])
def api_playback_fallback(seq: int):
    """Native Windows winsound fallback if WebView2 autoplay ever rejects."""
    with playback_lock:
        item = playback_store.get(seq)
    if item and item["mime"] == "audio/wav":
        _play_winsound_wav(item["bytes"])
        return jsonify({"ok": True})
    return jsonify({"ok": False}), 404


@app.route("/api/playback/stop", methods=["POST"])
def api_playback_stop():
    stop_local_playback()
    return jsonify({"ok": True})


@app.route("/api/games", methods=["GET"])
def api_list_games():
    return jsonify({"games": scan_rpgm_games()})


@app.route("/api/games/hook", methods=["POST"])
def api_hook_game():
    data = request.get_json(silent=True) or {}
    game_path = (data.get("path") or "").strip()
    action = data.get("action", "install")
    if not game_path:
        return jsonify({"error": "Missing path"}), 400
    p = Path(game_path)
    try:
        if action == "uninstall":
            uninstall_game_plugin(p)
        else:
            install_game_plugin(p)
            with state_lock:
                kg = config.setdefault("known_games", [])
                if str(p) not in kg:
                    kg.append(str(p))
                    save_config(config)
        return jsonify({"ok": True, "games": scan_rpgm_games()})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/character/quick_gender", methods=["POST"])
def api_quick_gender():
    """1-click gender flip (e.g. algorithm gave a girl a male voice -> instant switch to a distinct female voice)."""
    data = request.get_json(silent=True) or {}
    key = (data.get("key") or "").strip()
    gender = (data.get("gender") or "F").upper()
    if not key or gender not in ("F", "M"):
        return jsonify({"error": "Invalid key or gender"}), 400
    with state_lock:
        chars = config.setdefault("characters", {})
        entry = chars.get(key, {"display_name": key, "muted": False})
        preset = pick_least_used_preset(gender)
        entry["voice"] = preset["voice"]
        entry["speed"] = preset["speed"]
        entry["pitch"] = preset["pitch"]
        entry["gender_confident"] = True
        entry.pop("auto_added", None)
        chars[key] = entry
        save_config(config)
    requeue_recent_prefetch()
    return jsonify({"ok": True, "character": entry})


@app.route("/api/state", methods=["GET"])
def api_state():
    with state_lock:
        backend_url = config.get("settings", {}).get("tts_backend_url", "http://127.0.0.1:5050/v1/audio/speech")
        backend_base = backend_url.rsplit("/v1/", 1)[0]
        payload = {
            "current_speaker": dict(current_speaker_state),
            "settings": dict(config.get("settings", {})),
            "characters": dict(config.get("characters", {})),
            "history": list(history_log),
            "auto_hooked_games": list(auto_hooked_games[:10]),
            "available_voices": AVAILABLE_VOICES,
        }
    edge_ok = False
    try:
        r = get_local_session().get(f"{backend_base}/v1/models", timeout=1.2)
        edge_ok = r.status_code == 200
    except Exception:
        edge_ok = False
    engine = payload["settings"].get("tts_engine", "silero")
    payload["edge_ok"] = edge_ok
    payload["silero_status"] = silero_engine.status
    payload["backend_ok"] = silero_engine.is_available if engine == "silero" else edge_ok
    return jsonify(payload)


@app.route("/api/character", methods=["POST"])
def api_save_character():
    data = request.get_json(silent=True) or {}
    key = (data.get("key") or "").strip()
    if not key:
        return jsonify({"error": "Missing key"}), 400
    with state_lock:
        chars = config.setdefault("characters", {})
        entry = chars.get(key, {})
        entry["display_name"] = (data.get("display_name") or key).strip()
        entry["voice"] = data.get("voice") or "ru-RU-SvetlanaNeural"
        entry["speed"] = round(max(0.5, min(2.0, float(data.get("speed", 1.0)))), 2)
        pitch = str(data.get("pitch", "+0Hz")).strip()
        if not pitch.endswith("Hz"):
            try:
                pitch = f"{int(round(float(pitch))):+d}Hz"
            except Exception:
                pitch = "+0Hz"
        elif not pitch.startswith(("+", "-")):
            pitch = "+" + pitch
        entry["pitch"] = pitch
        entry["muted"] = bool(data.get("muted", False))
        entry.pop("auto_added", None)
        entry["gender_confident"] = True
        chars[key] = entry
        save_config(config)
    requeue_recent_prefetch()
    return jsonify({"ok": True, "character": entry})


@app.route("/api/character", methods=["DELETE"])
def api_delete_character():
    data = request.get_json(silent=True) or {}
    key = (data.get("key") or "").strip()
    if not key or key == "__NARRATOR__":
        return jsonify({"error": "Cannot delete"}), 400
    with state_lock:
        config.get("characters", {}).pop(key, None)
        save_config(config)
    return jsonify({"ok": True})


@app.route("/api/settings", methods=["POST"])
def api_save_settings():
    data = request.get_json(silent=True) or {}
    with state_lock:
        st = config.setdefault("settings", {})
        if "strip_speaker_name" in data:
            st["strip_speaker_name"] = bool(data["strip_speaker_name"])
        if "mute_narrator" in data:
            st["mute_narrator"] = bool(data["mute_narrator"])
        if "tts_engine" in data and data["tts_engine"] in ("silero", "edge"):
            st["tts_engine"] = data["tts_engine"]
        if "silero_version" in data and data["silero_version"] in ("v5", "v4"):
            st["silero_version"] = data["silero_version"]
            silero_engine.set_version(data["silero_version"])
        if st.get("tts_engine", "silero") == "silero" and ("tts_engine" in data or "silero_version" in data):
            silero_engine.warmup_async()
        if "auto_hook_games" in data:
            st["auto_hook_games"] = bool(data["auto_hook_games"])
        if "clipboard_tts" in data:
            st["clipboard_tts"] = bool(data["clipboard_tts"])
        if "auto_translate" in data:
            st["auto_translate"] = bool(data["auto_translate"])
        if "tts_volume" in data:
            st["tts_volume"] = round(max(0.0, min(3.0, float(data["tts_volume"]))), 2)
        if "duck_bgm" in data:
            st["duck_bgm"] = bool(data["duck_bgm"])
        if "prefetch_count" in data:
            st["prefetch_count"] = max(0, min(50, int(data["prefetch_count"])))
        if "global_speed_mult" in data:
            st["global_speed_mult"] = round(max(0.5, min(2.0, float(data["global_speed_mult"]))), 2)
        save_config(config)
    if any(k in data for k in ("tts_engine", "silero_version", "tts_volume", "auto_translate", "mute_narrator")):
        requeue_recent_prefetch()
    return jsonify({"ok": True, "settings": st})


@app.route("/api/test", methods=["POST"])
def api_test_voice():
    data = request.get_json(silent=True) or {}
    voice = data.get("voice", "ru-RU-SvetlanaNeural")
    speed = float(data.get("speed", 1.0))
    pitch = data.get("pitch", "+0Hz")
    text = (data.get("text") or "Привет! Вот так звучит мой голос в игре.").strip()
    try:
        audio_bytes, mime = synthesize_audio(text, voice, speed, pitch, "mp3")
        return Response(audio_bytes, mimetype=mime)
    except Exception as e:
        return jsonify({"error": str(e)}), 502


def start_wolf_memory_watcher() -> None:
    def _on_wolf_dialogue(speaker: str, body: str, game_title: str) -> None:
        threading.Thread(
            target=speak_external_dialogue,
            args=(body, game_title, "wolf_memory", speaker),
            daemon=True,
        ).start()

    threading.Thread(target=wolf_memory_watcher_loop, args=(_on_wolf_dialogue,), daemon=True).start()


if __name__ == "__main__":
    if config.get("settings", {}).get("tts_engine", "silero") == "silero":
        silero_engine.warmup_async()
    # Start background game auto-watcher, clipboard watcher, WolfRPG memory watcher, and prefetcher
    threading.Thread(target=watcher_loop, daemon=True).start()
    threading.Thread(target=clipboard_watcher_loop, daemon=True).start()
    start_wolf_memory_watcher()
    threading.Thread(target=prefetch_worker_loop, daemon=True).start()

    print("=" * 64)
    print(f" VOX Studio Universal TTS Router running on http://127.0.0.1:{ROUTER_PORT}")
    print(f" Web Dashboard:        http://127.0.0.1:{ROUTER_PORT}/")
    print(f" Direct Game Endpoint: http://127.0.0.1:{ROUTER_PORT}/speak")
    print(f" LunaTranslator URL:   http://127.0.0.1:{ROUTER_PORT}/v1/audio/speech")
    print(f" Game Auto-Watcher:    ACTIVE (RPG Maker MV/MZ + WOLF RPG Editor)")
    print("=" * 64)
    app.run(host="127.0.0.1", port=ROUTER_PORT, threaded=True, use_reloader=False)
