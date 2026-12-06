"""Fast local Russian neural TTS powered by Silero v4 (CPU, ~0.15-0.35s per line, zero cloud limits)."""

from __future__ import annotations

import io
import re
import threading
import wave
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

BASE_DIR = Path(__file__).resolve().parent
MODEL_V5_PATH = BASE_DIR / "models" / "v5_ru.pt"
MODEL_V4_PATH = BASE_DIR / "models" / "v4_ru.pt"


def get_model_path_for(version: str = "v5") -> Path:
    if version == "v4" and MODEL_V4_PATH.exists() and MODEL_V4_PATH.stat().st_size > 10_000_000:
        return MODEL_V4_PATH
    if MODEL_V5_PATH.exists() and MODEL_V5_PATH.stat().st_size > 50_000_000:
        return MODEL_V5_PATH
    return MODEL_V4_PATH

SILERO_VOICES = [
    {"id": "silero:baya", "label": "Бая (Silero RU, ж — звонкий)", "gender": "F", "speaker": "baya"},
    {"id": "silero:kseniya", "label": "Ксения (Silero RU, ж — мягкий)", "gender": "F", "speaker": "kseniya"},
    {"id": "silero:xenia", "label": "Ксения 2 (Silero RU, ж — спокойный)", "gender": "F", "speaker": "xenia"},
    {"id": "silero:aidar", "label": "Айдар (Silero RU, м — молодой)", "gender": "M", "speaker": "aidar"},
    {"id": "silero:eugene", "label": "Евгений (Silero RU, м — глубокий)", "gender": "M", "speaker": "eugene"},
]

VALID_SPEAKERS = {"baya", "kseniya", "xenia", "aidar", "eugene"}

# ---------------- Russian number-to-words & Latin fallback ----------------

_UNITS = ["", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
_UNITS_F = ["", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
_TEENS = [
    "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать",
    "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать",
]
_TENS = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто"]
_HUNDREDS = ["", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот"]


def _triple_to_ru(n: int, feminine: bool = False) -> str:
    parts = []
    h = n // 100
    t = (n % 100) // 10
    u = n % 10
    if h:
        parts.append(_HUNDREDS[h])
    if t == 1:
        parts.append(_TEENS[u])
    else:
        if t:
            parts.append(_TENS[t])
        if u:
            parts.append((_UNITS_F if feminine else _UNITS)[u])
    return " ".join(parts)


def int_to_russian(n: int) -> str:
    if n == 0:
        return "ноль"
    if n < 0:
        return "минус " + int_to_russian(-n)
    if n >= 1_000_000:
        return " ".join(_UNITS[int(d)] if d != "0" else "ноль" for d in str(n))
    parts = []
    thousands = n // 1000
    rest = n % 1000
    if thousands:
        parts.append(_triple_to_ru(thousands, feminine=True))
        last2 = thousands % 100
        last1 = thousands % 10
        if 11 <= last2 <= 19:
            parts.append("тысяч")
        elif last1 == 1:
            parts.append("тысяча")
        elif 2 <= last1 <= 4:
            parts.append("тысячи")
        else:
            parts.append("тысяч")
    if rest:
        parts.append(_triple_to_ru(rest, feminine=False))
    return " ".join(p for p in parts if p)


_LATIN_DIGRAPHS = [
    ("shch", "щ"), ("sch", "щ"), ("sh", "ш"), ("ch", "ч"), ("zh", "ж"),
    ("th", "з"), ("ph", "ф"), ("kh", "х"), ("ck", "к"), ("qu", "кв"),
    ("oo", "у"), ("ee", "и"), ("ea", "и"), ("ya", "я"), ("yu", "ю"), ("yo", "ё"),
]
_LATIN_CHARS = {
    "a": "а", "b": "б", "c": "к", "d": "д", "e": "е", "f": "ф", "g": "г",
    "h": "х", "i": "и", "j": "дж", "k": "к", "l": "л", "m": "м", "n": "н",
    "o": "о", "p": "п", "q": "к", "r": "р", "s": "с", "t": "т", "u": "у",
    "v": "в", "w": "в", "x": "кс", "y": "и", "z": "з",
}
_COMMON_ACRONYMS = {
    "hp": "хэ пэ",
    "mp": "эм пэ",
    "xp": "опыта",
    "exp": "опыта",
    "rpg": "эр пэ гэ",
    "npc": "эн пи си",
    "ok": "окей",
    "cg": "си джи",
}


def transliterate_latin(word: str) -> str:
    low = word.lower()
    if low in _COMMON_ACRONYMS:
        return _COMMON_ACRONYMS[low]
    s = low
    for src, dst in _LATIN_DIGRAPHS:
        s = s.replace(src, dst)
    out = []
    for ch in s:
        out.append(_LATIN_CHARS.get(ch, ch))
    return "".join(out)


def prepare_russian_for_silero(text: str) -> str:
    if not text:
        return ""
    s = text.replace("…", "...").replace("—", " - ").replace("–", " - ")
    s = s.replace("%", " процентов")

    # Replace numbers (e.g. 10 -> десять)
    s = re.sub(r"\d+", lambda m: int_to_russian(int(m.group(0))), s)

    # Transliterate Latin tokens so Silero never crashes or skips them
    s = re.sub(r"[A-Za-z]+", lambda m: transliterate_latin(m.group(0)), s)

    # Keep only Cyrillic, whitespace, and Silero-safe punctuation
    s = re.sub(r"[^А-Яа-яЁё0-9\s.,!?;:\-]", " ", s)
    s = re.sub(r"\s{2,}", " ", s).strip()

    # Must contain at least one Russian letter
    if not re.search(r"[А-Яа-яЁё]", s):
        return ""
    return s


def map_voice_to_silero_speaker(voice: str, pitch_hz: int = 0) -> str:
    """Map either an explicit silero:* voice OR an Edge voice + pitch to one of Silero's 5 Russian speakers."""
    if voice.startswith("silero:"):
        sp = voice.split(":", 1)[1].strip().lower()
        if sp in VALID_SPEAKERS:
            return sp

    is_female = bool(re.search(r"Svetlana|Ava|Emma|Seraphina|Vivienne|baya|kseniya|xenia", voice, re.I))
    if is_female:
        if pitch_hz >= 8:
            return "baya"      # Bright / lively young female
        if pitch_hz <= -5:
            return "xenia"     # Calm / slightly lower female
        return "kseniya"       # Warm / natural female
    else:
        if pitch_hz >= 4:
            return "aidar"     # Younger / energetic male
        return "eugene"        # Deeper / grounded male


def _pitch_hz_to_ssml(pitch_hz: int) -> str:
    if pitch_hz <= -12:
        return "x-low"
    if pitch_hz <= -5:
        return "low"
    if pitch_hz >= 14:
        return "x-high"
    if pitch_hz >= 6:
        return "high"
    return "medium"


def _speed_to_ssml(speed: float) -> str:
    if speed <= 0.82:
        return "x-slow"
    if speed <= 0.93:
        return "slow"
    if speed >= 1.22:
        return "x-fast"
    if speed >= 1.08:
        return "fast"
    return "medium"


def _split_chunks(text: str, max_len: int = 420) -> list[str]:
    if len(text) <= max_len:
        return [text]
    sentences = re.split(r"(?<=[.!?])\s+", text)
    chunks: list[str] = []
    cur = ""
    for sent in sentences:
        if len(cur) + len(sent) + 1 <= max_len:
            cur = f"{cur} {sent}".strip()
        else:
            if cur:
                chunks.append(cur)
            cur = sent[:max_len]
    if cur:
        chunks.append(cur)
    return chunks or [text[:max_len]]


class SileroEngine:
    def __init__(self, sample_rate: int = 24000, version: str = "v5"):
        self.sample_rate = sample_rate
        self._desired_version = version if version in ("v5", "v4") else "v5"
        self._loaded_version: str | None = None
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._model = None
        self._torch = None
        self._np = None
        self._ready = False
        self._error: str | None = None

    def set_version(self, version: str) -> None:
        ver = "v4" if version == "v4" else "v5"
        with self._lock:
            if ver == self._desired_version and self._loaded_version == ver:
                return
            self._desired_version = ver
            if self._loaded_version != ver:
                self._ready = False
                self._model = None
                self._loaded_version = None

    @property
    def active_version(self) -> str:
        p = get_model_path_for(self._desired_version)
        return "v5" if p == MODEL_V5_PATH and p.exists() else "v4"

    @property
    def is_available(self) -> bool:
        p = get_model_path_for(self._desired_version)
        return p.exists() and p.stat().st_size > 10_000_000

    @property
    def status(self) -> dict:
        installed = []
        if MODEL_V5_PATH.exists() and MODEL_V5_PATH.stat().st_size > 50_000_000:
            installed.append("v5")
        if MODEL_V4_PATH.exists() and MODEL_V4_PATH.stat().st_size > 10_000_000:
            installed.append("v4")
        return {
            "installed": self.is_available,
            "loaded": self._ready,
            "version": self.active_version,
            "installed_versions": installed,
            "error": self._error,
        }

    def ensure_loaded(self) -> None:
        target_ver = self.active_version
        if self._ready and self._model is not None and self._loaded_version == target_ver:
            return
        with self._lock:
            target_ver = self.active_version
            if self._ready and self._model is not None and self._loaded_version == target_ver:
                return
            model_path = get_model_path_for(self._desired_version)
            if not self.is_available:
                self._error = f"Model not found: {model_path}"
                raise FileNotFoundError(self._error)
            try:
                import numpy as np
                import torch

                torch.set_num_threads(4)
                model = torch.package.PackageImporter(str(model_path)).load_pickle("tts_models", "model")
                model.to(torch.device("cpu"))
                self._torch = torch
                self._np = np
                self._model = model
                self._loaded_version = target_ver
                self._ready = True
                self._error = None
            except Exception as e:
                self._error = str(e)
                raise

    def warmup_async(self) -> None:
        def _bg():
            try:
                self.ensure_loaded()
                # Warm up both plain and SSML JIT paths so the very first game line fires in ~0.2s
                self.synthesize("Привет.", voice="silero:baya", speed=1.04, pitch_hz=8)
            except Exception:
                pass
        threading.Thread(target=_bg, daemon=True).start()

    def synthesize(
        self,
        text: str,
        voice: str = "silero:baya",
        speed: float = 1.0,
        pitch_hz: int = 0,
        gain: float = 1.6,
    ) -> bytes:
        self.ensure_loaded()
        clean = prepare_russian_for_silero(text)
        if not clean:
            return b""

        speaker = map_voice_to_silero_speaker(voice, pitch_hz)
        ssml_rate = _speed_to_ssml(speed)
        ssml_pitch = _pitch_hz_to_ssml(pitch_hz)
        use_ssml = (ssml_rate != "medium") or (ssml_pitch != "medium")

        chunks = _split_chunks(clean)
        audio_parts = []
        np = self._np

        with self._infer_lock:
            for chunk in chunks:
                if not re.search(r"[А-Яа-яЁё]", chunk):
                    continue
                if use_ssml:
                    ssml = f'<speak><prosody rate="{ssml_rate}" pitch="{ssml_pitch}">{xml_escape(chunk)}</prosody></speak>'
                    try:
                        tensor = self._model.apply_tts(
                            ssml_text=ssml,
                            speaker=speaker,
                            sample_rate=self.sample_rate,
                            put_accent=True,
                            put_yo=True,
                        )
                    except Exception:
                        tensor = self._model.apply_tts(
                            text=chunk,
                            speaker=speaker,
                            sample_rate=self.sample_rate,
                            put_accent=True,
                            put_yo=True,
                        )
                else:
                    tensor = self._model.apply_tts(
                        text=chunk,
                        speaker=speaker,
                        sample_rate=self.sample_rate,
                        put_accent=True,
                        put_yo=True,
                    )
                audio_parts.append(tensor.cpu().numpy())

        if not audio_parts:
            return b""

        full = np.concatenate(audio_parts) if len(audio_parts) > 1 else audio_parts[0]
        full = full.astype(np.float32)

        # Peak-normalize Silero output so voice sits loud & clear above game BGM, then apply user gain with soft limiter
        peak = float(np.max(np.abs(full))) if full.size else 0.0
        if peak > 1e-4:
            full = full * (0.92 / peak)

        gain = max(0.0, min(3.0, float(gain)))
        if gain != 1.0:
            full = full * gain
            # Smooth soft-clipper prevents harsh digital distortion at 150%-300% boost
            full = np.tanh(full * 1.15) / np.tanh(1.15)

        pcm16 = (np.clip(full, -1.0, 1.0) * 32767.0).astype(np.int16)

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(pcm16.tobytes())
        return buf.getvalue()


silero_engine = SileroEngine(sample_rate=24000)
