#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Create a Finder drag-install disk image from the signed native app."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from macos_dmg_layout import verify_layout

ROOT = Path(__file__).resolve().parents[1]


def run(*args, **kwargs):
    return subprocess.run([str(arg) for arg in args], check=True, **kwargs)


def detach(mount):
    """Detach a mounted image; Spotlight or fseventsd may briefly hold it."""
    for attempt in range(6):
        if subprocess.run(["hdiutil", "detach", str(mount)]).returncode == 0:
            return
        time.sleep(2 * (attempt + 1))
    run("hdiutil", "detach", "-force", mount)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--identity", default=os.environ.get("LINCUPL_CODESIGN_IDENTITY", "-"))
    parser.add_argument("--notary-profile", default=os.environ.get("LINCUPL_NOTARY_PROFILE"))
    args = parser.parse_args()
    app, output = args.app.resolve(), args.output.resolve()
    if output.exists():
        parser.error(f"output already exists: {output}")
    if args.notary_profile and args.identity == "-":
        parser.error("notarization requires a Developer ID signing identity")
    run("python3", ROOT / "tools/macos-package.py", "--verify", app)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lincupl-dmg-") as temporary:
        work = Path(temporary)
        stage = work / "stage"
        stage.mkdir()
        run("ditto", app, stage / "LinCUPL.app")
        (stage / "Applications").symlink_to("/Applications")
        (stage / ".background").mkdir()
        shutil.copy2(ROOT / "packaging/macos/background.tiff", stage / ".background/background.tiff")
        shutil.copy2(app / "Contents/Resources/LinCUPL.icns", stage / ".VolumeIcon.icns")
        writable = work / "writable.dmg"
        # Finder resolves disk references by name even when given an alias.
        # Use a unique name until the layout is saved to avoid mounted copies.
        run("hdiutil", "create", "-srcfolder", stage, "-volname", work.name,
            "-fs", "HFS+", "-format", "UDRW", writable)
        mount = work / "mounted"
        run("hdiutil", "attach", "-readwrite", "-noautoopen", "-nobrowse", "-mountpoint", mount, writable)
        try:
            run("xcrun", "SetFile", "-a", "C", mount)
            # Establish the folder's view before saving the window layout.
            # A newly created window can save icon positions without saving
            # its size, icon settings or background in the folder's metadata.
            script = '''on run argv
                set targetFolder to POSIX file (item 1 of argv) as alias
                set backgroundFile to POSIX file ((item 1 of argv) & "/.background/background.tiff") as alias
                tell application "Finder"
                    open targetFolder
                    delay 2
                    set targetWindow to container window of targetFolder
                    set current view of targetWindow to icon view
                    set opts to icon view options of targetWindow
                    set arrangement of opts to not arranged
                    set icon size of opts to 96
                    set background picture of opts to backgroundFile
                    update targetFolder
                    delay 2
                    close targetWindow
                    open targetFolder
                    delay 2
                    set targetWindow to container window of targetFolder
                    set current view of targetWindow to icon view
                    set toolbar visible of targetWindow to false
                    set statusbar visible of targetWindow to false
                    set sidebar width of targetWindow to 0
                    set bounds of targetWindow to {100, 100, 820, 608}
                    set opts to icon view options of targetWindow
                    set arrangement of opts to not arranged
                    set icon size of opts to 96
                    set text size of opts to 13
                    set background picture of opts to backgroundFile
                    set position of item "LinCUPL.app" of targetFolder to {190, 232}
                    set position of item "Applications" of targetFolder to {530, 232}
                    update targetFolder
                    delay 2
                    close targetWindow
                    open targetFolder
                    delay 2
                    close container window of targetFolder
                end tell
            end run'''
            run("osascript", "-", mount, input=script, text=True)
            deadline = time.monotonic() + 10
            while True:
                try:
                    verify_layout(mount)
                    break
                except ValueError as error:
                    if time.monotonic() >= deadline:
                        raise RuntimeError(f"Finder did not save the disk image layout: {error}") from error
                    time.sleep(0.1)
            run("diskutil", "renameVolume", mount, "LinCUPL")
        finally:
            detach(mount)
        run("hdiutil", "convert", writable, "-format", "UDZO", "-imagekey", "zlib-level=9", "-o", output)
        run("hdiutil", "attach", "-readonly", "-noautoopen", "-nobrowse", "-mountpoint", mount, output)
        try:
            verify_layout(mount)
            if (mount / ".background/background.tiff").read_bytes() != (ROOT / "packaging/macos/background.tiff").read_bytes():
                raise RuntimeError("The disk image background differs from the packaged artwork")
        finally:
            detach(mount)
    if args.identity != "-":
        run("codesign", "--sign", args.identity, "--timestamp", output)
    run("hdiutil", "verify", output)
    if args.notary_profile:
        run("xcrun", "notarytool", "submit", output, "--keychain-profile", args.notary_profile, "--wait")
        run("xcrun", "stapler", "staple", output)
        run("xcrun", "stapler", "validate", output)
    print(output)


if __name__ == "__main__":
    main()
