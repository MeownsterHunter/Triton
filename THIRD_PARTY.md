# Third-party components

Triton's own code is distributed under GPL-3.0-only. The portable Windows archive includes separate dynamic libraries. Their notices and versions are in the licenses folder. Keep this folder and the runtime libraries together when redistributing the archive.

- The [Python runtime](https://www.python.org/downloads/source/) uses the Python Software Foundation License. See the bundled Python.txt for its terms and included libraries.
- [Qt](https://download.qt.io/archive/qt/6.10/6.10.2/submodules/) and [Qt for Python, including PySide6 and Shiboken](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.10.2-src/) are distributed under LGPL-3.0, with GPL-3.0 for GPL components. Copyright The Qt Company Ltd and other contributors. Qt libraries are dynamically loaded. You may replace them with compatible modified versions and debug those changes. See LGPL-3.0.txt and LICENSE. [Qt third-party notices](https://doc.qt.io/qt-6/licenses-used-in-qt.html) cover additional components.
- [Cython HIDAPI and HIDAPI](https://pypi.org/project/hidapi/0.15.0/#files) provide the Windows USB interface. See the included hidapi license files for authors and terms.
- [PyInstaller](https://github.com/pyinstaller/pyinstaller/tree/v6.19.0) provides the bootloader under its GPL license with a special distribution exception. See PyInstaller-COPYING.txt.

The Arch package uses system libraries. Steam, Steam Controller and Valve are trademarks of their respective owners. This is an independent project.
