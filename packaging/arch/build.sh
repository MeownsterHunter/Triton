#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -eu
cd "$(dirname "$0")/../.."
mkdir -p dist
dest="$PWD/dist"
staging=$(mktemp -d)
trap 'rm -rf -- "$staging"' EXIT
cp themes/*.png Triton.py README.md THIRD_PARTY.md packaging/arch/{PKGBUILD,70-triton-monitor.rules,triton-monitor.desktop} packaging/triton-monitor.png "$staging/"
cd "$staging"
export PKGDEST="$dest"
export PACKAGER='MeownsterHunter <340164973+MeownsterHunter@users.noreply.github.com>'
makepkg --cleanbuild --force --noconfirm
