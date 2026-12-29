# Third-party components

Triton's own code is distributed under GPL-3.0-only. The portable Windows archive includes separate dynamic libraries. Their notices and versions are in the licenses folder. Keep this folder and the runtime libraries together when redistributing the archive.

- The [Python runtime](https://www.python.org/downloads/source/) uses the Python Software Foundation License. See the bundled Python.txt for its terms and included libraries.
- [Qt](https://download.qt.io/archive/qt/6.10/6.10.2/submodules/) and [Qt for Python, including PySide6 and Shiboken](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.10.2-src/) are distributed under LGPL-3.0, with GPL-3.0 for GPL components. Copyright The Qt Company Ltd and other contributors. Qt libraries are dynamically loaded. You may replace them with compatible modified versions and debug those changes. See LGPL-3.0.txt and LICENSE. [Qt third-party notices](https://doc.qt.io/qt-6/licenses-used-in-qt.html) cover additional components.
- [Cython HIDAPI and HIDAPI](https://pypi.org/project/hidapi/0.15.0/#files) provide the Windows USB interface. See the included hidapi license files for authors and terms.
- [PyInstaller](https://github.com/pyinstaller/pyinstaller/tree/v6.19.0) provides the bootloader under its GPL license with a special distribution exception. See PyInstaller-COPYING.txt.

The Arch package uses system libraries.

## Trademarks and affiliation

Triton is an independent, open-source project. Valve Corporation does not sponsor, endorse, or support Triton and is not affiliated with the project.

Valve, Steam, and the Steam logo are trademarks or registered trademarks of Valve Corporation. Triton refers to the Steam Controller and Steam Controller Puck to identify compatible hardware. All other trademarks belong to their respective owners.

## Hardware disclaimer

Triton is an unofficial hardware monitoring utility. Sensor readings and diagnostic information are provided for informational purposes only. Use Triton at your own risk.


## Optional controller model

The [3D artwork](model/README.md) adapts Valve Corporation's 2026 controller CAD. It is separately licensed under [CC BY-NC-SA 4.0](model/LICENSE.txt) for noncommercial use. Keep its credits and license with the model. Triton's code remains GPL-3.0-only and runs in 2D without the artwork.

## Fonts

Triton ships renamed subsets of [Noto Sans Egyptian Hieroglyphs](https://github.com/google/fonts/tree/main/ofl/notosansegyptianhieroglyphs), [Noto Sans Symbols](https://github.com/google/fonts/tree/main/ofl/notosanssymbols), [Noto Sans Symbols 2](https://github.com/google/fonts/tree/main/ofl/notosanssymbols2), [Noto Emoji](https://github.com/google/fonts/tree/main/ofl/notoemoji) and [Noto Sans Tamil](https://github.com/google/fonts/tree/main/ofl/notosanstamil). The copyright notices and SIL Open Font License 1.1 are in [i18n/OFL.txt](i18n/OFL.txt). The subsets are generated with [fontTools](https://fonttools.readthedocs.io/) using tools/subset_fonts.py. The Wingdings option uses [Unicode equivalents](https://www.alanwood.net/demos/wingdings.html). No Microsoft font is distributed.
