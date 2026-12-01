"""Create a Windows Desktop shortcut (Budgetly.lnk) with the custom Budgetly icon."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
ICON_PATH = ROOT_DIR / "assets" / "budgetly.ico"
LAUNCHER_PATH = ROOT_DIR / "launch_desktop.pyw"


def create_shortcut() -> Path:
    """Create Budgetly.lnk on the current user's Windows Desktop."""
    if sys.platform != "win32":
        raise RuntimeError("Desktop .lnk shortcut creation is supported on Windows only.")

    pythonw = Path(sys.executable).with_name("pythonw.exe")
    target = str(pythonw if pythonw.is_file() else Path(sys.executable))

    ps_script = f"""
$ErrorActionPreference = 'Stop'
$desktop = [Environment]::GetFolderPath('Desktop')
$shortcutPath = Join-Path $desktop 'Budgetly.lnk'
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($shortcutPath)
$sc.TargetPath = '{target.replace("'", "''")}'
$sc.Arguments = '"{str(LAUNCHER_PATH).replace("'", "''")}"'
$sc.WorkingDirectory = '{str(ROOT_DIR).replace("'", "''")}'
$sc.IconLocation = '{str(ICON_PATH).replace("'", "''")},0'
$sc.Description = 'Budgetly — Daily Wallet & Indian Stocks'
$sc.Save()
Write-Output $shortcutPath
"""
    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True,
        text=True,
        check=True,
    )
    return Path(res.stdout.strip())


if __name__ == "__main__":
    out = create_shortcut()
    print(f"Desktop shortcut created: {out}")
