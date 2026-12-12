"""Install or uninstall VOX Studio hooks into any RPG Maker MV/MZ or WOLF RPG Editor game folder."""

import json
import re
import shutil
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PLUGIN_SRC = BASE_DIR / "plugin" / "RPGM_TTS_SpeakerHook.js"
PLUGIN_NAME = "RPGM_TTS_SpeakerHook"


def find_js_dir(game_dir: Path) -> Path:
    # MZ puts js/ directly under game root; MV sometimes uses www/js/
    if (game_dir / "js" / "plugins.js").exists():
        return game_dir / "js"
    if (game_dir / "www" / "js" / "plugins.js").exists():
        return game_dir / "www" / "js"
    raise FileNotFoundError(f"Could not find js/plugins.js inside {game_dir}")


def is_wolf_rpg_dir(game_dir: Path) -> bool:
    """Detect WOLF RPG Editor (v2/v3/Pro) game directory."""
    data_dir = game_dir / "Data"
    has_ini = (game_dir / "Game.ini").exists()
    has_pro = (game_dir / "GamePro.exe").exists()
    if has_pro and (has_ini or data_dir.is_dir()):
        return True
    if has_ini and data_dir.is_dir():
        if (data_dir / "BasicData").is_dir():
            return True
        try:
            if any(data_dir.glob("*.wolf")):
                return True
        except Exception:
            pass
    return False


def detect_game_engine(game_dir: Path) -> str | None:
    """Return 'MZ', 'MV', 'WOLF', or None."""
    if (game_dir / "js" / "plugins.js").exists():
        return "MZ"
    if (game_dir / "www" / "js" / "plugins.js").exists():
        return "MV"
    if is_wolf_rpg_dir(game_dir):
        return "WOLF"
    return None


def _read_ini_text(ini_path: Path) -> tuple[str, str]:
    raw = ini_path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig"
    for enc in ("utf-8", "cp932"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("cp932", errors="replace"), "cp932"


def is_game_hooked(game_dir: Path, engine: str | None = None) -> bool:
    eng = engine or detect_game_engine(game_dir)
    if eng in ("MZ", "MV"):
        js_dir = (game_dir / "js") if eng == "MZ" else (game_dir / "www" / "js")
        pjs = js_dir / "plugins.js"
        pfile = js_dir / "plugins" / f"{PLUGIN_NAME}.js"
        return pfile.exists() and PLUGIN_NAME in pjs.read_text(encoding="utf-8", errors="ignore")
    if eng == "WOLF":
        ini_path = game_dir / "Game.ini"
        if not ini_path.exists():
            return False
        txt, _ = _read_ini_text(ini_path)
        return bool(re.search(r"^\s*MainText_to_ClipBoard\s*=\s*1\b", txt, re.M | re.I))
    return False


def has_game_backup(game_dir: Path, engine: str | None = None) -> bool:
    eng = engine or detect_game_engine(game_dir)
    if eng in ("MZ", "MV"):
        js_dir = (game_dir / "js") if eng == "MZ" else (game_dir / "www" / "js")
        return (js_dir / "plugins.js.tts_backup").exists()
    if eng == "WOLF":
        return (game_dir / "Game.ini.tts_backup").exists()
    return False


def _set_ini_keys(content: str, updates: dict[str, str]) -> str:
    eol = "\r\n" if "\r\n" in content else "\n"
    lines = content.splitlines()
    found: set[str] = set()
    out: list[str] = []
    for ln in lines:
        replaced = False
        for key, val in updates.items():
            m = re.match(rf"^(\s*{re.escape(key)}\s*=\s*)([^\s#;]*)(.*)$", ln, re.I)
            if m:
                out.append(f"{m.group(1)}{val}{m.group(3)}")
                found.add(key.lower())
                replaced = True
                break
        if not replaced:
            out.append(ln)

    missing = [(k, v) for k, v in updates.items() if k.lower() not in found]
    if missing:
        if not any(re.match(r"^\s*\[DEFAULT\]\s*$", ln, re.I) for ln in out):
            out.insert(0, "[DEFAULT]")
        for k, v in missing:
            out.append(f"{k}={v}")

    return eol.join(out) + eol


def _install_wolf(game_dir: Path) -> None:
    ini_path = game_dir / "Game.ini"
    backup_ini = game_dir / "Game.ini.tts_backup"
    if ini_path.exists():
        if not backup_ini.exists():
            shutil.copy2(ini_path, backup_ini)
            print(f"Created backup: {backup_ini}")
        txt, enc = _read_ini_text(ini_path)
    else:
        txt, enc = "[DEFAULT]\r\n", "utf-8"

    updated = _set_ini_keys(
        txt,
        {
            "ClipBoard_Use": "1",
            "MainText_to_ClipBoard": "1",
            "SelectedText_to_ClipBoard_F2": "1",
        },
    )
    ini_path.write_bytes(updated.encode(enc, errors="replace"))
    print(f"Enabled WOLF RPG Editor clipboard TTS hook in {ini_path}")


def _uninstall_wolf(game_dir: Path) -> None:
    ini_path = game_dir / "Game.ini"
    if not ini_path.exists():
        return
    txt, enc = _read_ini_text(ini_path)
    updated = _set_ini_keys(
        txt,
        {
            "MainText_to_ClipBoard": "0",
            "SelectedText_to_ClipBoard_F2": "0",
        },
    )
    ini_path.write_bytes(updated.encode(enc, errors="replace"))
    print(f"Disabled WOLF RPG Editor clipboard TTS hook in {ini_path}")


def parse_plugins_js(content: str):
    m = re.search(r"(\[\s*.*?\s*\])\s*;?\s*$", content, re.S)
    if not m:
        raise ValueError("Unexpected format in plugins.js")
    prefix = content[: m.start(1)]
    suffix = content[m.end(1) :]
    items = json.loads(m.group(1))
    return prefix, items, suffix


def format_plugins_js(prefix: str, items: list, suffix: str) -> str:
    lines = [json.dumps(item, ensure_ascii=False, separators=(",", ":")) for item in items]
    body = "[\n" + ",\n".join(lines) + "\n]"
    return prefix + body + suffix


def install(game_dir: Path) -> None:
    eng = detect_game_engine(game_dir)
    if eng == "WOLF":
        _install_wolf(game_dir)
        return
    if eng not in ("MZ", "MV"):
        raise FileNotFoundError(
            f"Unsupported game folder (expected RPG Maker MV/MZ plugins.js or WOLF RPG Editor Game.ini + Data/): {game_dir}"
        )

    js_dir = find_js_dir(game_dir)
    plugins_dir = js_dir / "plugins"
    plugins_js = js_dir / "plugins.js"
    backup_js = js_dir / "plugins.js.tts_backup"

    plugins_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(PLUGIN_SRC, plugins_dir / f"{PLUGIN_NAME}.js")

    if not backup_js.exists():
        shutil.copy2(plugins_js, backup_js)
        print(f"Created backup: {backup_js}")

    content = plugins_js.read_text(encoding="utf-8")
    entry = {
        "name": PLUGIN_NAME,
        "status": True,
        "description": "Sends current dialogue speaker info to local TTS router (localhost:5055)",
        "parameters": {
            "ServerUrl": "http://127.0.0.1:5055/speak",
            "Enabled": "true",
        },
    }
    try:
        prefix, items, suffix = parse_plugins_js(content)
        items = [p for p in items if p.get("name") != PLUGIN_NAME]
        items.append(entry)
        plugins_js.write_text(format_plugins_js(prefix, items, suffix), encoding="utf-8")
    except Exception:
        # Fallback for JS-style plugins.js (with comments or trailing commas)
        cleaned = re.sub(r"\n?\$plugins\.push\(\{[^\n]*RPGM_TTS_SpeakerHook[^\n]*\}\);\s*", "", content)
        push_line = f"\n$plugins.push({json.dumps(entry, ensure_ascii=False, separators=(',', ':'))});\n"
        plugins_js.write_text(cleaned.rstrip() + push_line, encoding="utf-8")
    print(f"Installed {PLUGIN_NAME}.js into {game_dir}")


def uninstall(game_dir: Path) -> None:
    eng = detect_game_engine(game_dir)
    if eng == "WOLF":
        _uninstall_wolf(game_dir)
        return

    js_dir = find_js_dir(game_dir)
    plugins_js = js_dir / "plugins.js"
    plugin_file = js_dir / "plugins" / f"{PLUGIN_NAME}.js"

    if plugin_file.exists():
        plugin_file.unlink()
        print(f"Removed {plugin_file}")

    content = plugins_js.read_text(encoding="utf-8")
    try:
        prefix, items, suffix = parse_plugins_js(content)
        items = [p for p in items if p.get("name") != PLUGIN_NAME]
        plugins_js.write_text(format_plugins_js(prefix, items, suffix), encoding="utf-8")
    except Exception:
        cleaned = re.sub(r"\n?\$plugins\.push\(\{[^\n]*RPGM_TTS_SpeakerHook[^\n]*\}\);\s*", "", content)
        plugins_js.write_text(cleaned, encoding="utf-8")
    print(f"Removed {PLUGIN_NAME} from {plugins_js}")


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("install", "uninstall"):
        print("Usage: python install_plugin.py <install|uninstall> <game_folder>")
        sys.exit(1)
    action = sys.argv[1]
    target = Path(sys.argv[2])
    if action == "install":
        install(target)
    else:
        uninstall(target)
