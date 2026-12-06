"""Thin console-less launcher compiled to 'VOX Studio.exe'."""

import subprocess
import sys
from pathlib import Path


def main() -> None:
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parent

    pythonw = base / ".venv" / "Scripts" / "pythonw.exe"
    app_py = base / "desktop_app.py"
    subprocess.Popen(
        [str(pythonw), str(app_py)],
        cwd=str(base),
        creationflags=0x08000000,
    )


if __name__ == "__main__":
    main()
