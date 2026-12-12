"""Read-only WOLF RPG Editor Pro (GamePro.exe / Game.exe) live dialogue reader.

Uses Win32 ReadProcessMemory (zero DLL injection, zero OCR) to inspect WOLF RPG Editor's
active picture layers (g_ActivePictures: std::vector<CPicture*>[7]), decode compiled
0x01-prefixed picture-text bytecode, pair speaker-name + dialogue-body pictures by screen
coordinates, and emit live dialogue updates to VOX Studio.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import re
import struct
import time
from pathlib import Path
from typing import Callable

from install_plugin import detect_game_engine, is_game_hooked

PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010


class _PROCESSENTRY32W(ctypes.Structure):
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


class _MODULEENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("th32ModuleID", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("GlblcntUsage", wt.DWORD),
        ("ProccntUsage", wt.DWORD),
        ("modBaseAddr", ctypes.c_void_p),
        ("modBaseSize", wt.DWORD),
        ("hModule", wt.HMODULE),
        ("szModule", wt.WCHAR * 256),
        ("szExePath", wt.WCHAR * 260),
    ]


_UI_NOISE_RE = re.compile(
    r"(Hold\)\s*Skip|Hide\s*Text\s*Window|Backlog|AUTO\b|スキップ|バックログ|ウィンドウ消去|オート|セーブ|ロード|コンフィグ)",
    re.I,
)
_MSG_WINDOW_FILE_RE = re.compile(
    r"(メッセージ|message|msg|serif|talk|window|textbox|ページ送り|ガイドウィンドウ|balloon|fukidashi)",
    re.I,
)
_STAT_ONLY_RE = re.compile(r"^[\s0-9:/.,+\-%xX×LvLVHPMPspSPgG円]+$")


def decode_wolf_picture_text(raw: bytes) -> str:
    """Decode WOLF RPG Editor Pro compiled CPicture text (+0x08).

    Control tokens follow the pattern: 0x01 <len> <opcode> <payload...>,
    where total token size is (1 + len) bytes. Opcode 0x17 embeds an inline
    icon path terminated by ']' (e.g. Icon/X.png]).
    """
    if not raw:
        return ""
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if b == 0x01 and i + 1 < n:
            tok_len = raw[i + 1]
            opcode = raw[i + 2] if i + 2 < n else 0
            if tok_len >= 2 and i + 1 + tok_len <= n:
                i += 1 + tok_len
                if opcode == 0x17:
                    end_br = raw.find(b"]", i)
                    if end_br != -1 and end_br - i < 160:
                        i = end_br + 1
                    if out and out[-1:] != b" ":
                        out.append(0x20)
                continue
        if b == 0x00:
            break
        if b >= 0x20 or b in (0x09, 0x0A, 0x0D):
            out.append(b)
        i += 1
    text = out.decode("utf-8", errors="ignore")
    # Clean trailing/leading spaces per line while preserving line breaks
    lines = [re.sub(r"[ \t]{2,}", " ", ln).strip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "\n".join(ln for ln in lines if ln).strip()


def _looks_like_speaker_name(text: str) -> bool:
    if not text or "\n" in text:
        return False
    s = text.strip()
    if not (1 <= len(s) <= 30):
        return False
    if len(s.split()) > 3:
        return False
    if re.search(r"[.!?。！？,，;:「」『』()（）\"«»]", s):
        return False
    low = re.sub(r"[^a-z]", "", s.split()[0].lower()) if s.split() else ""
    if low in ("the", "you", "it", "this", "that", "we", "i", "a", "an", "if", "when", "but", "and", "please", "press", "save", "load", "yes", "no"):
        return False
    return True


class WolfProcessReader:
    """Attaches read-only to a running 32-bit WOLF RPG Editor Pro process and polls active dialogue pictures."""

    def __init__(self, pid: int, game_dir: Path):
        self.pid = pid
        self.game_dir = game_dir
        self.game_title = game_dir.name
        self.handle = None
        self.exe_base = 0
        self.exe_size = 0
        self.layers_va = 0

        self._k32 = ctypes.windll.kernel32
        self._k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        self._k32.OpenProcess.restype = wt.HANDLE
        self._k32.CloseHandle.argtypes = [wt.HANDLE]
        self._k32.CloseHandle.restype = wt.BOOL
        self._k32.ReadProcessMemory.argtypes = [
            wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)
        ]
        self._k32.ReadProcessMemory.restype = wt.BOOL
        self._k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
        self._k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
        self._k32.Module32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(_MODULEENTRY32W)]
        self._k32.Module32FirstW.restype = wt.BOOL
        self._k32.Module32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(_MODULEENTRY32W)]
        self._k32.Module32NextW.restype = wt.BOOL
        self._k32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
        self._k32.GetExitCodeProcess.restype = wt.BOOL

    def attach(self) -> bool:
        self.handle = self._k32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, self.pid)
        if not self.handle:
            return False

        snap = self._k32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, self.pid)
        if snap == wt.HANDLE(-1).value:
            self.close()
            return False
        try:
            me = _MODULEENTRY32W()
            me.dwSize = ctypes.sizeof(me)
            if self._k32.Module32FirstW(snap, ctypes.byref(me)):
                while True:
                    if me.szModule.lower().endswith(".exe"):
                        self.exe_base = int(me.modBaseAddr or 0)
                        self.exe_size = int(me.modBaseSize or 0)
                        break
                    if not self._k32.Module32NextW(snap, ctypes.byref(me)):
                        break
        finally:
            self._k32.CloseHandle(snap)

        if not self.exe_base or not self.exe_size:
            self.close()
            return False

        self.layers_va = self._find_active_pictures_va()
        if not self.layers_va:
            self.close()
            return False
        return True

    def close(self) -> None:
        if self.handle:
            try:
                self._k32.CloseHandle(self.handle)
            except Exception:
                pass
            self.handle = None

    def is_alive(self) -> bool:
        if not self.handle:
            return False
        code = wt.DWORD(0)
        if not self._k32.GetExitCodeProcess(self.handle, ctypes.byref(code)):
            return False
        return code.value == 259  # STILL_ACTIVE

    def _rd(self, addr: int, size: int) -> bytes:
        if not self.handle or addr < 0x10000 or addr > 0x7FFF0000 or size <= 0:
            return b""
        buf = ctypes.create_string_buffer(size)
        read = ctypes.c_size_t(0)
        if self._k32.ReadProcessMemory(self.handle, ctypes.c_void_p(addr), buf, size, ctypes.byref(read)):
            return buf.raw[: read.value]
        return b""

    def _u32(self, addr: int) -> int:
        b = self._rd(addr, 4)
        return struct.unpack("<I", b)[0] if len(b) == 4 else 0

    def _read_msvc_str(self, addr: int) -> bytes | None:
        b = self._rd(addr, 24)
        if len(b) < 24:
            return None
        size, cap = struct.unpack_from("<II", b, 16)
        if size == 0 or size > 8000 or cap < size or cap > 100000:
            return None
        if cap < 16:
            return b[:size]
        ptr = struct.unpack_from("<I", b, 0)[0]
        if ptr < 0x10000 or ptr > 0x7FFF0000:
            return None
        return self._rd(ptr, size)

    def _looks_like_layers_array(self, va: int) -> bool:
        """Validate that va points to 7 std::vector<CPicture*> objects."""
        if not (self.exe_base <= va < self.exe_base + self.exe_size - 84):
            return False
        raw = self._rd(va, 84)
        if len(raw) < 84:
            return False
        valid_vecs = 0
        for layer in range(7):
            beg, end, cap = struct.unpack_from("<III", raw, layer * 12)
            if beg == 0 and end == 0 and cap == 0:
                valid_vecs += 1
                continue
            if 0x10000 < beg <= end <= cap < 0x7FFF0000 and ((end - beg) % 4 == 0) and ((cap - beg) % 4 == 0) and (cap - beg) <= 40000:
                valid_vecs += 1
        return valid_vecs == 7

    def _find_active_pictures_va(self) -> int:
        # Read .text section (usually first ~5MB of GamePro.exe)
        scan_len = min(0x600000, max(0, self.exe_size - 0x1000))
        text_mem = self._rd(self.exe_base + 0x1000, scan_len)
        if not text_mem:
            return 0

        # Primary exact signature: push 7; push 0x0c; push g_ActivePictures; mov dword ptr [ebp-4], 0
        for m in re.finditer(rb"\x6a\x07\x6a\x0c\x68(....)\xc7\x45\xfc\x00\x00\x00\x00", text_mem, re.S):
            va = struct.unpack("<I", m.group(1))[0]
            if self._looks_like_layers_array(va):
                return va

        # Fallback looser signature: push 7; push 0x0c; push <va>
        for m in re.finditer(rb"\x6a\x07\x6a\x0c\x68(....)", text_mem, re.S):
            va = struct.unpack("<I", m.group(1))[0]
            if self._looks_like_layers_array(va):
                return va

        return 0

    def read_dialogue_snapshot(self) -> tuple[str, str, bool]:
        """Read current active dialogue from WolfRPG's CPicture layers.
        Returns (speaker_name, dialogue_body, has_msg_window)."""
        if not self.layers_va:
            return "", "", False

        layers_raw = self._rd(self.layers_va, 84)
        if len(layers_raw) < 84:
            return "", "", False

        has_msg_window = False
        text_pics: list[dict] = []

        for layer in range(7):
            beg, end, _ = struct.unpack_from("<III", layers_raw, layer * 12)
            if not (0x10000 < beg < end < 0x7FFF0000):
                continue
            cnt = (end - beg) // 4
            if cnt <= 0 or cnt > 400:
                continue
            ptrs_raw = self._rd(beg, cnt * 4)
            if len(ptrs_raw) < cnt * 4:
                continue
            ptrs = struct.unpack(f"<{cnt}I", ptrs_raw)
            for idx, pic in enumerate(ptrs):
                if not (0x10000 < pic < 0x7FFF0000):
                    continue
                # Fast read of CPicture header + filename string header in two tiny reads
                s_raw = self._read_msvc_str(pic + 0x08)
                fn_raw = self._read_msvc_str(pic + 0x1A0)
                if fn_raw:
                    fn_str = fn_raw.decode("utf-8", errors="ignore")
                    if _MSG_WINDOW_FILE_RE.search(fn_str):
                        has_msg_window = True
                    continue  # Image picture, not text picture

                if not s_raw:
                    continue
                # Filter out inline-icon guide bars directly from raw bytecode (e.g. Icon/X.png] Skip)
                if b"Icon/" in s_raw and (_UI_NOISE_RE.search(s_raw.decode("utf-8", errors="ignore"))):
                    continue

                decoded = decode_wolf_picture_text(s_raw)
                if not decoded:
                    continue
                if _UI_NOISE_RE.search(decoded) or _STAT_ONLY_RE.match(decoded):
                    continue
                if not re.search(r"[A-Za-zА-Яа-яЁё\u3040-\u30ff\u4e00-\u9fff]", decoded):
                    continue

                pos_raw = self._rd(pic + 0x50, 8)
                x, y = struct.unpack("<ff", pos_raw) if len(pos_raw) == 8 else (0.0, 0.0)
                text_pics.append({
                    "layer": layer,
                    "idx": idx,
                    "x": x,
                    "y": y,
                    "text": decoded,
                })

        if not text_pics:
            return "", "", has_msg_window

        # If a backlog/menu/config screen has 5+ distinct text pictures simultaneously,
        # avoid reading random menu labels aloud unless a message window clearly narrows it down
        if len(text_pics) >= 5 and not has_msg_window:
            return "", "", False

        # Prefer dialogue-zone pictures (lower portion of canvas when multiple pictures exist)
        dialogue_pics = [p for p in text_pics if p["y"] >= 300.0] or text_pics
        if len(dialogue_pics) >= 5:
            # Too many text pictures even in bottom half (e.g., backlog/menu)
            return "", "", has_msg_window

        # Sort top-to-bottom by y
        dialogue_pics.sort(key=lambda p: (p["y"], p["x"]))

        # Case 1: Speaker name picture sitting right above dialogue body picture (same X column!)
        if len(dialogue_pics) >= 2:
            for i in range(len(dialogue_pics) - 1):
                top = dialogue_pics[i]
                bot = dialogue_pics[i + 1]
                dy = bot["y"] - top["y"]
                dx = abs(bot["x"] - top["x"])
                if 8.0 <= dy <= 110.0 and dx <= 120.0 and _looks_like_speaker_name(top["text"]):
                    return top["text"].strip(), bot["text"].strip(), has_msg_window

        # Case 2: Single dialogue picture (or longest picture in dialogue zone)
        best = max(dialogue_pics, key=lambda p: len(p["text"]))
        return "", best["text"].strip(), has_msg_window


def list_running_wolf_processes() -> list[tuple[int, Path]]:
    """Find running WOLF RPG Editor processes whose folder is hooked."""
    if os.name != "nt":
        return []
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
    k32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    k32.Process32FirstW.restype = wt.BOOL
    k32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    k32.Process32NextW.restype = wt.BOOL
    k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k32.OpenProcess.restype = wt.HANDLE
    k32.CloseHandle.argtypes = [wt.HANDLE]
    k32.CloseHandle.restype = wt.BOOL
    k32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    k32.QueryFullProcessImageNameW.restype = wt.BOOL

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == wt.HANDLE(-1).value:
        return []

    out: list[tuple[int, Path]] = []
    try:
        pe = _PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(pe)
        if k32.Process32FirstW(snap, ctypes.byref(pe)):
            while True:
                pid = int(pe.th32ProcessID)
                name = pe.szExeFile.lower()
                if pid > 4 and ("game" in name or "wolf" in name):
                    h = k32.OpenProcess(0x1000, False, pid)
                    if h:
                        try:
                            buf = ctypes.create_unicode_buffer(1024)
                            sz = wt.DWORD(len(buf))
                            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
                                game_dir = Path(buf.value).parent
                                if detect_game_engine(game_dir) == "WOLF" and is_game_hooked(game_dir, "WOLF"):
                                    out.append((pid, game_dir))
                        finally:
                            k32.CloseHandle(h)
                if not k32.Process32NextW(snap, ctypes.byref(pe)):
                    break
    finally:
        k32.CloseHandle(snap)
    return out


def wolf_memory_watcher_loop(on_dialogue: Callable[[str, str, str], None]) -> None:
    """Continuously attaches to running hooked WOLF RPG Editor Pro games and emits live dialogues.

    on_dialogue(speaker, body, game_title) is called once per stable new dialogue line.
    """
    if os.name != "nt":
        return

    reader: WolfProcessReader | None = None
    last_scan = 0.0
    last_spoken_sig = ""
    pending_sig = ""
    pending_payload: tuple[str, str] | None = None
    pending_since = 0.0

    while True:
        try:
            now = time.time()
            if reader is None or not reader.is_alive():
                if reader is not None:
                    reader.close()
                    reader = None
                    last_spoken_sig = ""
                    pending_sig = ""
                    pending_payload = None
                if now - last_scan >= 2.0:
                    last_scan = now
                    for pid, gdir in list_running_wolf_processes():
                        r = WolfProcessReader(pid, gdir)
                        if r.attach():
                            reader = r
                            print(f"[WOLF-MEM] Attached read-only to {gdir.name} (PID {pid}, layers={hex(r.layers_va)})")
                            break
                time.sleep(0.4)
                continue

            # Re-verify user hasn't toggled the game off in UI (checked every 4s)
            if now - last_scan >= 4.0:
                last_scan = now
                if not is_game_hooked(reader.game_dir, "WOLF"):
                    reader.close()
                    reader = None
                    time.sleep(0.5)
                    continue

            speaker, body, has_msg_win = reader.read_dialogue_snapshot()
            if not body:
                pending_sig = ""
                pending_payload = None
                # Reset last_spoken_sig if message window completely closed so repeated prompts can speak again
                if not has_msg_win:
                    last_spoken_sig = ""
                time.sleep(0.1)
                continue

            sig = f"{speaker}|{body}"
            if sig == last_spoken_sig:
                pending_sig = ""
                pending_payload = None
                time.sleep(0.1)
                continue

            # 90ms debounce guarantees atomic (speaker + body) update and handles incremental typewriter text
            if sig != pending_sig:
                pending_sig = sig
                pending_payload = (speaker, body)
                pending_since = now
            elif pending_payload and (now - pending_since) >= 0.09:
                sp_out, body_out = pending_payload
                last_spoken_sig = pending_sig
                pending_sig = ""
                pending_payload = None
                on_dialogue(sp_out, body_out, reader.game_title)

            time.sleep(0.08)
        except Exception:
            time.sleep(0.4)
