"""Install or uninstall RPGM_TTS_SpeakerHook.js into any RPG Maker MV/MZ game folder."""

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
