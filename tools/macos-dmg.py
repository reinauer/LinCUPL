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
        run("hdiutil", "create", "-srcfolder", stage, "-volname", "LinCUPL",
            "-fs", "HFS+", "-format", "UDRW", writable)
        mount = work / "mounted"
        run("hdiutil", "attach", "-readwrite", "-noautoopen", "-nobrowse", "-mountpoint", mount, writable)
        try:
            run("xcrun", "SetFile", "-a", "C", mount)
            # Resolve the mounted folder by path; never select another disk
            # named LinCUPL that the user may already have open.
            script = '''on run argv
                set targetFolder to POSIX file (item 1 of argv) as alias
                tell application "Finder"
                    open targetFolder
                    set targetWindow to container window of targetFolder
                    set current view of targetWindow to icon view
                    set toolbar visible of targetWindow to false
                    set statusbar visible of targetWindow to false
                    set bounds of targetWindow to {100, 100, 820, 608}
                    set opts to icon view options of targetWindow
                    set arrangement of opts to not arranged
                    set icon size of opts to 96
                    set text size of opts to 13
                    set background picture of opts to file ".background:background.tiff" of targetFolder
                    set position of item "LinCUPL.app" of targetFolder to {190, 232}
                    set position of item "Applications" of targetFolder to {530, 232}
                    update targetFolder without registering applications
                    delay 2
                    close targetWindow
                end tell
            end run'''
            run("osascript", "-", mount, input=script, text=True)
            if not (mount / ".DS_Store").exists():
                raise RuntimeError("Finder did not save the disk image layout")
        finally:
            detach(mount)
        run("hdiutil", "convert", writable, "-format", "UDZO", "-imagekey", "zlib-level=9", "-o", output)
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
