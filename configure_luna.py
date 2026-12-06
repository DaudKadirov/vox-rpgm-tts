"""Auto-configure LunaTranslator to use our local RPG Maker TTS Voice Router."""

import json
import shutil
import sys
from pathlib import Path

ROUTER_SPEECH_URL = "http://127.0.0.1:5055/v1/audio/speech"


def configure_luna(luna_dir: Path) -> None:
    cfg_path = luna_dir / "userconfig" / "config.json"
    if not cfg_path.exists():
        raise FileNotFoundError(f"LunaTranslator config not found at {cfg_path}")

    backup_path = luna_dir / "userconfig" / "config.json.tts_backup"
    if not backup_path.exists():
        shutil.copy2(cfg_path, backup_path)
        print(f"Created backup: {backup_path}")

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))

    # Switch active TTS engine to chatgpttts (OpenAI-compatible TTS)
    reader = cfg.setdefault("reader", {})
    for engine_name, engine_cfg in reader.items():
        if isinstance(engine_cfg, dict) and "use" in engine_cfg:
            engine_cfg["use"] = (engine_name == "chatgpttts")

    chatgpt = reader.setdefault("chatgpttts", {})
    chatgpt["use"] = True
    chatgpt["useproxy"] = False  # Never route 127.0.0.1 through VPN/HTTP proxy
    args = chatgpt.setdefault("args", {})
    args["API接口地址"] = ROUTER_SPEECH_URL
    args["SECRET_KEY"] = "local-tts-key"
    args["model"] = "tts-1"
    if not args.get("voice_list"):
        args["voice_list"] = ["alloy"]

    # Enable built-in local HTTP API (port 2333) so our router pushes game dialogues directly into Luna
    cfg["networktcpenable"] = True
    cfg["networktcpport"] = 2333

    # Enable Google free translator -> Russian so Luna immediately translates and triggers read_trans TTS
    fanyi = cfg.setdefault("fanyi", {})
    has_online_translator = any(
        isinstance(v, dict) and v.get("use") and k not in ("rengong", "premt")
        for k, v in fanyi.items()
    )
    if not has_online_translator:
        google_cfg = fanyi.setdefault("google", {})
        google_cfg["use"] = True
    cfg["showfanyi"] = True
    cfg["srclang4"] = "auto"
    cfg["tgtlang4"] = "ru"

    # Auto-read translated Russian text (not raw Japanese) and interrupt on next click
    cfg["autoread"] = True
    cfg["read_raw"] = False
    cfg["read_trans"] = True
    cfg["ttsnointerrupt"] = False

    # Keep Luna's own speed/pitch neutral (0) so our per-character speed/pitch rules
    ttscommon = cfg.setdefault("ttscommon", {})
    ttscommon["rate"] = 0
    ttscommon["pitch"] = 0
    if not ttscommon.get("volume"):
        ttscommon["volume"] = 100.0

    tmp = cfg_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=4), encoding="utf-8")
    tmp.replace(cfg_path)
    print(f"Configured LunaTranslator at: {cfg_path}")
    print(f"  TTS engine:    chatgpttts -> {ROUTER_SPEECH_URL}")
    print(f"  HTTP API:      127.0.0.1:2333 (networktcpenable=True)")
    print(f"  Translator:    google -> ru, showfanyi=True")
    print(f"  Auto-TTS:      autoread=True, read_trans=True, read_raw=False, ttsnointerrupt=False")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python configure_luna.py <path_to_LunaTranslator_folder>")
        sys.exit(1)
    configure_luna(Path(sys.argv[1]))
