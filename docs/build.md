# Build Triton from source

For the installer and portable downloads, see [Download and install](../README.md#download-and-install).

Run these commands from the repository root. Packages go in `dist/`.

<details>
<summary>Arch Linux</summary>

Install `base-devel`, `python`, `pyside6` and `systemd`. The build checks the local files against the hashes in [PKGBUILD](../packaging/arch/PKGBUILD).

```sh
python -m unittest discover -s tests -v
bash packaging/arch/build.sh
```

</details>

<details>
<summary>Windows x64</summary>

Use PowerShell with 64-bit Python 3.12 and NSIS 3. The build produces a portable ZIP and a per-user setup wizard. Pass `--portable-only` to skip NSIS.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r packaging/windows/requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe packaging/windows/build.py
```

</details>

To skip packaging, install the dependencies and run `python Triton.py`. Keep `controller_view.py`, `model/`, `themes/`, `i18n.py`, `i18n/`, `language_styles.py`, `automation_ui.py`, `blocks.py`, `desktop_runtime.py`, `hypr_actions.py`, `triton_automation.py` and `winhid.py` beside the script. Add `--smoke-test` to render one frame and exit.

## Update translations

Run `python tools/extract_i18n.py` to list the current messages. Keep field names and formatting such as `{value}` unchanged in the files under `i18n/`.
