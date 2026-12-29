#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -eu
cd "$(dirname "$0")/../.."
mkdir -p dist
dest="$PWD/dist"
staging=$(mktemp -d)
trap 'rm -rf -- "$staging"' EXIT
cp themes/*.png i18n/*.json i18n/*.ttf i18n/OFL.txt i18n.py language_styles.py Triton.py controller_view.py model/{controller.glb,puck.png,puck-cable.png,puck-braid.png,LICENSE.txt} automation_ui.py blocks.py desktop_runtime.py hypr_actions.py triton_automation.py README.md THIRD_PARTY.md packaging/arch/{PKGBUILD,70-triton-monitor.rules,triton-monitor.desktop} packaging/triton-monitor.png "$staging/"
cp model/README.md "$staging/model-credits.md"
cd "$staging"
export PKGDEST="$dest"
export PACKAGER='MeownsterHunter <340164973+MeownsterHunter@users.noreply.github.com>'
makepkg --cleanbuild --force --noconfirm
