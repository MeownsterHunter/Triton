# SPDX-License-Identifier: GPL-3.0-only
"""Build the portable folder, smoke test it and create a Windows x64 archive."""

import importlib.metadata as metadata
from pathlib import Path
import shutil
import subprocess
import sys
import platform
import os

ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
from Triton import VERSION

if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64"):
    raise SystemExit("Use 64-bit Windows and CPython x64")

subprocess.run(
    [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",
        "--noconfirm",
        "--windowed",
        "--onedir",
        "--noupx",
        "--name",
        "Triton",
        "--add-data",
        "themes:themes",
        "--add-data",
        "i18n:i18n",
        "--add-data",
        "model:model",
        "--hidden-import",
        "controller_view",
        "--icon",
        "packaging/triton.ico",
        "--hidden-import",
        "hid",
        "--hidden-import",
        "winhid",
        "Triton.py",
    ],
    check=True,
)

folder = ROOT / "dist" / "Triton"
notices = folder / "licenses"
notices.mkdir(exist_ok=True)
for name in ["LICENSE", "README.md", "THIRD_PARTY.md"]:
    shutil.copy2(name, folder)
shutil.copy2("packaging/windows/LGPL-3.0.txt", notices)
shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", notices / "Python.txt")
versions = [f"Python {platform.python_version()}"]
for name in ("PySide6-Essentials", "shiboken6", "hidapi", "PyInstaller"):
    dist = metadata.distribution(name)
    versions.append(f"{name} {dist.version}")
    for file in dist.files or []:
        if "licenses" in file.parts and file.name.endswith(".txt"):
            shutil.copy2(dist.locate_file(file), notices / f"{name}-{file.name}")
(notices / "versions.txt").write_text("\n".join(versions) + "\n", encoding="utf-8")
subprocess.run([str(folder / "Triton.exe"), "--smoke-test"], cwd=folder, check=True, timeout=45)
archive = shutil.make_archive(
    str(ROOT / "dist" / f"Triton-{VERSION}-windows-x86_64"), "zip", folder.parent, folder.name
)
print(archive)

if "--portable-only" not in sys.argv:
    from installer import build
    build(VERSION)
