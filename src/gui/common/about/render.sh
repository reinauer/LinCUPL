#!/bin/sh
# SPDX-License-Identifier: BSD-2-Clause
# Regenerate the committed About artwork. Requires librsvg.
set -eu
cd "$(dirname "$0")"
rsvg-convert -w 1200 -h 800 background.svg -o background@2x.png
