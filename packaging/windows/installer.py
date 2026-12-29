# SPDX-License-Identifier: GPL-3.0-only
"""Compile the per-user installer from the tested PyInstaller folder."""
from pathlib import Path
import os
import shutil
import subprocess
import sys


def build(version):
    root = Path(__file__).resolve().parents[2]
    dist = root / "dist"
    folder = dist / "Triton"
    if not (folder/"Triton.exe").is_file():
        raise FileNotFoundError("Build the Windows folder before packaging.")
    paths = sorted(folder.rglob("*"), key=lambda p: len(p.parts), reverse=True)
    with (dist/"uninstall-files.nsh").open("w", encoding="utf-8-sig") as output:
        for path in paths:
            relative = str(path.relative_to(folder)).replace("/", "\\").replace("$", "$$")
            command = "RMDir" if path.is_dir() else "Delete"
            print(f'{command} "$INSTDIR\\{relative}"', file=output)
    compiler = shutil.which("makensis")
    if not compiler:
        for variable in ("ProgramFiles(x86)", "ProgramFiles"):
            exe = Path(os.environ.get(variable, ""))/"NSIS"/"makensis.exe"
            if exe.is_file():
                compiler = str(exe)
                break
    if not compiler:
        raise SystemExit("Install NSIS 3 to build the setup wizard. The portable ZIP is ready.")
    flag = "/" if os.name == "nt" else "-"
    subprocess.run([compiler, f"{flag}DVERSION={version}", "setup.nsi"],
                   cwd=Path(__file__).parent, check=True)


if __name__ == "__main__":
    build(sys.argv[1])
